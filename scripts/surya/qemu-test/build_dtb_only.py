#!/usr/bin/env python3
"""Rebuild sm7150-xiaomi-surya.dtb without a kernel build (fallback).

The normal path is scripts/surya/build.sh (dtc from the kernel build).
This script exists for sandboxes that have gcc+python3 but no
flex/bison (so neither kernel kconfig/dtc host tools nor a standalone
dtc can be built): it mirrors the kernel's own dtc pipeline
(scripts/Makefile.lib cmd_dtc):

  1. preprocess with gcc exactly like the kernel does:
       gcc -E -nostdinc -I scripts/dtc/include-prefixes -undef -D__DTS__
           -x assembler-with-cpp <board>.dts
  2. parse the preprocessed DTS with dtlib (Zephyr's pure-python
     devicetree parser -- the same parser Zephyr uses on cpp output)
  3. emit the FDT blob with the emitter from make_hybrid_dtb.py

Differences vs a dtc-built blob (both harmless for the kernel):
  * no __symbols__ node (dtc -@); the kernel does not need it
  * phandle numbering may differ (blob-internal; all references are
    consistent within the blob)

Validation is built in: --compare OLD.dtb tree-diffs the result
against a dtc-built blob ignoring phandle numbering/__symbols__ and
resolving phandle references to paths, so only semantic differences
show. Additionally re-run the QEMU hybrid tests (run-qemu-test.sh)
after repacking -- they must still pass with the new dtb.

Requires dtlib: set DTSLIB_SRC to a checkout of Zephyr's
python-devicetree src dir (default /tmp/zephyr/scripts/dts/
python-devicetree/src), e.g.:
  git clone --depth 1 --filter=blob:none --sparse \
    https://github.com/zephyrproject-rtos/zephyr /tmp/zephyr
  cd /tmp/zephyr && git sparse-checkout set scripts/dts/python-devicetree
"""
import argparse
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_hybrid_dtb import Node, emit, parse, phandle_of  # noqa: E402


def dtlib_convert(dtnode, parent=None):
    node = Node(dtnode.name)
    node.parent = parent
    for pname, prop in dtnode.props.items():
        value = prop.value
        if value is None:
            value = b""
        elif isinstance(value, str):  # defensive; dtlib stores bytes
            value = value.encode("utf-8") + b"\x00"
        node.props.append([pname, value])
    for child in dtnode.nodes.values():
        node.children.append(dtlib_convert(child, node))
    return node


def preprocess(root, dts_rel, out_path):
    cmd = ["gcc", "-E", "-nostdinc",
           "-I", os.path.join(root, "scripts/dtc/include-prefixes"),
           "-undef", "-D__DTS__", "-x", "assembler-with-cpp",
           "-o", out_path, os.path.join(root, dts_rel)]
    subprocess.run(cmd, check=True, cwd=root)


def index_tree(root):
    """path -> Node, plus phandle -> path map. Skips __symbols__."""
    by_path = {}
    ph2path = {}

    def rec(node, path):
        if node.name == "__symbols__":
            return
        by_path[path] = node
        ph = phandle_of(node)
        if ph:
            ph2path[ph] = path
        for child in node.children:
            rec(child, path.rstrip("/") + "/" + child.name)

    rec(root, "/")
    return by_path, ph2path


def norm_prop(value, ph2path):
    """Resolve phandle cells to target paths for semantic comparison."""
    if value is None:
        return None
    if len(value) % 4 == 0 and value:
        import struct
        words = struct.unpack(">%dI" % (len(value) // 4), value)
        if all(w in ph2path for w in words if ph2path.get(w)):
            return tuple(ph2path.get(w, w) for w in words)
    return value


def compare(old_blob_path, new_root):
    """Print semantic differences between a dtc-built dtb and new tree."""
    old_root, _ = parse(open(old_blob_path, "rb").read())
    old_paths, old_ph = index_tree(old_root)
    new_paths, new_ph = index_tree(new_root)
    diffs = []
    for path in sorted(set(old_paths) | set(new_paths)):
        if path not in old_paths:
            diffs.append("ADDED   %s" % path)
            continue
        if path not in new_paths:
            diffs.append("REMOVED %s" % path)
            continue
        o, n = old_paths[path], new_paths[path]
        oprops = {k: v for k, v in o.props
                  if k not in ("phandle", "linux,phandle")}
        nprops = {k: v for k, v in n.props
                  if k not in ("phandle", "linux,phandle")}
        for key in sorted(set(oprops) | set(nprops)):
            ov, nv = oprops.get(key), nprops.get(key)
            if ov == nv:
                continue  # identical bytes: never a diff, whatever the
                # phandle-resolution heuristic would make of the words
            if norm_prop(ov, old_ph) != norm_prop(nv, new_ph):
                diffs.append("CHANGED %s prop %s: %r -> %r"
                             % (path, key, ov, nv))
    return diffs


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    here = os.path.dirname(os.path.abspath(__file__))
    default_root = os.path.abspath(os.path.join(here, "..", "..", ".."))
    ap.add_argument("--root", default=default_root,
                    help="kernel tree root (default: repo root)")
    ap.add_argument("--dts", default="arch/arm64/boot/dts/qcom/sm7150-xiaomi-surya.dts")
    ap.add_argument("--out", required=True, help="output .dtb path")
    ap.add_argument("--dtlib-src",
                    default=os.environ.get(
                        "DTSLIB_SRC",
                        "/tmp/zephyr/scripts/dts/python-devicetree/src"))
    ap.add_argument("--compare", metavar="OLD.dtb",
                    help="also semantic-compare against this dtb")
    args = ap.parse_args()

    sys.path.insert(0, args.dtlib_src)
    from devicetree import dtlib  # noqa: E402

    with tempfile.TemporaryDirectory() as td:
        pre = os.path.join(td, "surya.dts.pre")
        preprocess(args.root, args.dts, pre)
        dt = dtlib.DT(pre)
    root = dtlib_convert(dt.root)
    blob = emit(root, [])
    # round-trip self-check with the independent FDT parser
    reparsed, _ = parse(blob)
    npaths, _ = index_tree(reparsed)
    assert "/soc/interrupt-controller@17a00000" in npaths, "round-trip failed"

    open(args.out, "wb").write(blob)
    print("wrote %s (%d bytes, %d nodes)" % (args.out, len(blob), len(npaths)))
    if args.compare:
        diffs = compare(args.compare, root)
        print("semantic diff vs %s (%d):" % (args.compare, len(diffs)))
        for d in diffs:
            print("  " + d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
