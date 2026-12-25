#!/usr/bin/env python3
"""Audit synchronisation between the surya stage-1 DTS sources, the drivers
actually present in this 6.1 tree, and the resolved surya config.

For every node in sm7150.dtsi / sm7150-xiaomi-surya.dts (plus local
#include'd files such as pm6150.dtsi) it checks:
  * every compatible string: does a .c file under drivers/ mention it?
  * if yes: which CONFIG_* builds that object (Makefile obj-$(CONFIG_..)),
    and is that CONFIG enabled in surya_defconfig?
  * if no driver: does the binding exist (Documentation/devicetree/bindings)?
  * status="disabled" in DTS (intentional) is reported separately.
Structural checks (always reported, exit 1 on ERROR):
  * /psci node present (CPUs use enable-method="psci")
  * /timer arm,armv8-timer present
  * /memory present; warns if reg is all-zero (bootloader-filled)
  * GIC node present with expected #interrupt-cells for its version
  * aliases serial0 resolves, and to a node whose driver+config are OK
  * chosen/stdout-path present
  * every &label reference resolves to a defined label

Heuristic limits (read this before trusting the table):
  * driver presence = the compatible string appears in some drivers/**/*.c
    (of_device_id tables, of_match_ptr, MODULE_DEVICE_TABLE...). Drivers
    matched only via platform data / ACPI / generic fallback compatible
    lists in a *different* spelling can be missed.
  * CONFIG mapping follows the Makefile in the same directory as the .c
    file; composite objects and cross-directory obj rules are approximated.
  * This audit says nothing about whether a probed driver works on the
    real SM7150 hardware (clock ids, interconnect ids, register maps).
    Those need the hardware/CAF DTS values, which stage-1 already took
    from the booting 5.4 reference tree.

Stdlib only. Exit code: 1 if any structural ERROR, else 0.
"""
import argparse
import os
import re
import subprocess
import sys

NODE_RE = re.compile(
    r'^\s*(?:([A-Za-z][\w-]*)\s*:\s*)?([A-Za-z][\w.,+\-]*)(?:@([0-9a-fA-F]+))?\s*(/\*.*?\*/)?\s*\{')
REFNODE_RE = re.compile(r'^\s*&([A-Za-z][\w-]*)\s*\{')
INCLUDE_RE = re.compile(r'#include\s+"([^"]+)"')
LABEL_RE = re.compile(r'&([A-Za-z][\w-]*)')
COMPAT_RE = re.compile(r'compatible\s*=\s*([^;]+);', re.S)
STRING_RE = re.compile(r'"([^"]*)"')
STATUS_RE = re.compile(r'status\s*=\s*"([^"]*)"')
ENABLE_RE = re.compile(r'enable-method\s*=\s*"([^"]*)"')


def strip_comments(text):
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    text = re.sub(r'(?m)^\s*//.*$', '', text)
    return text


def collect_sources(dts_dir, entry_files):
    """Follow local #include "..." recursively; return list of (path, text)."""
    seen = []
    queue = list(entry_files)
    seen_paths = set()
    while queue:
        path = queue.pop(0)
        if path in seen_paths:
            continue
        seen_paths.add(path)
        try:
            raw = open(path, encoding="utf-8", errors="replace").read()
        except OSError as e:
            print("WARN: cannot read %s: %s" % (path, e), file=sys.stderr)
            continue
        for inc in INCLUDE_RE.findall(raw):
            queue.append(os.path.join(dts_dir, inc))
        seen.append((path, raw))
    return seen


class NodeRec:
    def __init__(self, label, name, addr, path, parent_rec=None):
        self.label = label
        self.name = name + ("@" + addr if addr else "")
        self.path = path
        self.parent_rec = parent_rec
        self.compatibles = []
        self.status = None
        self.enable_method = None
        self.block = ""


def parse_dts_files(sources):
    nodes = []
    labels = {}
    all_text = ""
    for path, raw in sources:
        # join line continuations (bootargs string in the board DTS)
        text = raw.replace("\\\n", " ")
        text = strip_comments(text)
        all_text += "\n" + text
        lines = text.splitlines()
        # Stack entries: [node_or_ref_or_None, buf, node_depth]. buf collects
        # only DIRECT property lines (lines seen while brace depth equals
        # the node's own depth), so a child's status/compatible can never
        # be mistaken for the parent's.
        stack = []
        depth = 0

        def finalize(entry):
            ent, buf, _nd = entry
            if isinstance(ent, NodeRec):
                ent.block = "\n".join(buf)
            elif isinstance(ent, tuple) and ent[0] == "ref":
                tgt = labels.get(ent[1])
                if tgt is not None:
                    tgt.block += "\n" + "\n".join(buf)

        for line in lines:
            depth_before = depth
            opens = line.count("{")
            closes = line.count("}")
            delta = opens - closes
            m = NODE_RE.match(line)
            rm = REFNODE_RE.match(line)
            if m and delta > 0:
                label, name, addr = m.group(1), m.group(2), m.group(3)
                parent_full = ""
                parent_rec = None
                for ent, _buf, _nd in reversed(stack):
                    if isinstance(ent, NodeRec):
                        parent_full = ent.path
                        parent_rec = ent
                        break
                    if isinstance(ent, tuple) and ent[0] == "ref":
                        # children of &label { } belong under label's node
                        # (e.g. pmic@0 under &spmi_bus in pm6150.dtsi)
                        tgt = labels.get(ent[1])
                        if tgt is not None:
                            parent_full = tgt.path
                            parent_rec = tgt
                            break
                own = name + ("@" + addr if addr else "")
                rec = NodeRec(label, name, addr, parent_full + "/" + own,
                              parent_rec)
                nodes.append(rec)
                if label:
                    labels[label] = rec
                # header line is a direct line of the parent, not of rec
                for ent, buf, nd in stack:
                    if depth_before == nd:
                        buf.append(line)
                stack.append([rec, [], depth_before + 1])
            elif rm and delta > 0:
                for ent, buf, nd in stack:
                    if depth_before == nd:
                        buf.append(line)
                stack.append([("ref", rm.group(1)), [], depth_before + 1])
            else:
                for ent, buf, nd in stack:
                    if depth_before == nd:
                        buf.append(line)
                if delta > 0:
                    # bare brace block (root, fragments, ...)
                    stack.append([None, [], depth_before + 1])
                elif delta < 0:
                    for _ in range(-delta):
                        if stack:
                            finalize(stack.pop())
            depth += delta
        while stack:
            finalize(stack.pop())
    for node in nodes:
        # &label { ... } overrides are appended after the original block,
        # so the LAST compatible/status wins (e.g. status="disabled" in
        # the .dtsi overridden by status="okay" in the board DTS)
        cms = list(COMPAT_RE.finditer(node.block))
        if cms:
            node.compatibles = STRING_RE.findall(cms[-1].group(1))
        sms = list(STATUS_RE.finditer(node.block))
        if sms:
            node.status = sms[-1].group(1)
        em = ENABLE_RE.search(node.block)
        if em:
            node.enable_method = em.group(1)
    refs = sorted(set(LABEL_RE.findall(all_text)))
    return nodes, labels, refs


def parse_defconfig(path):
    cfg = {}
    for line in open(path, encoding="utf-8", errors="replace"):
        m = re.match(r'(CONFIG_[A-Z0-9_]+)=(y|m)', line)
        if m:
            cfg[m.group(1)] = m.group(2)
        m = re.match(r'#\s*(CONFIG_[A-Z0-9_]+)\s+is not set', line)
        if m:
            cfg[m.group(1)] = "n"
    return cfg


def grep_compatibles(kernel_root, drivers_dir, compatibles):
    """One grep pass: map compatible -> [files] for files under drivers/."""
    result = {c: [] for c in compatibles}
    if not compatibles:
        return result
    pats = "\n".join('"%s"' % c for c in compatibles)
    proc = subprocess.run(
        ["grep", "-rnF", "--include=*.c", "--include=*.h", "-f", "/dev/stdin",
         drivers_dir],
        input=pats.encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        cwd=kernel_root)
    hits = {}
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        # file:line:<source text containing "compat">
        m = re.match(r'([^:]+):\d+:', line)
        if not m:
            continue
        for quoted in STRING_RE.findall(line):
            if quoted in result:
                hits.setdefault(quoted, set()).add(m.group(1))
    for compat, files in hits.items():
        result[compat] = sorted(files)
    return result


def grep_bindings(kernel_root, compatibles):
    have = set()
    if not compatibles:
        return have
    pats = "\n".join(compatibles)
    bdir = os.path.join(kernel_root, "Documentation/devicetree/bindings")
    proc = subprocess.run(
        ["grep", "-rlF", "--include=*.yaml", "-f", "/dev/stdin", bdir],
        input=pats.encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    # crude: re-check per-string only for files found (rare path)
    files = proc.stdout.decode("utf-8", "replace").splitlines()
    for f in files:
        try:
            txt = open(f, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for c in compatibles:
            if c in txt:
                have.add(c)
    return have


OBJ_RE = re.compile(
    r'obj-(?:\$\((CONFIG_[A-Z0-9_]+)\)|(y))\s*\+=\s*([^\s\\]+)')


def makefile_configs_for(c_file, kernel_root):
    """Configs that build c_file, from the Makefile next to it."""
    c_file = os.path.normpath(c_file)
    if not os.path.isabs(c_file):
        c_file = os.path.join(kernel_root, c_file)
    d = os.path.dirname(c_file)
    mf = os.path.join(d, "Makefile")
    base = os.path.splitext(os.path.basename(c_file))[0] + ".o"
    configs = []
    try:
        txt = open(mf, encoding="utf-8", errors="replace").read()
    except OSError:
        return configs
    # join backslash continuations
    txt = txt.replace("\\\n", " ")
    # composite objects: foo-objs := a.o / foo-y += a.o  (foo.o from parts;
    # both spellings occur, e.g. qcom_rpmh-y += rpmh-rsc.o)
    comp = {}
    for m in re.finditer(r'(\w[\w-]*)-(?:objs?|y)\s*[:+]?=\s*([^\n]+)', txt):
        # multiple "+=" lines accumulate (qcom_rpmh-y += a.o / += b.o)
        comp.setdefault(m.group(1) + ".o", []).extend(m.group(2).split())
    for m in OBJ_RE.finditer(txt):
        cfg, _y, objs = m.group(1), m.group(2), m.group(3)
        for one in [objs] + comp.get(objs, []):
            one = os.path.basename(one)
            if one == base:
                configs.append(cfg if cfg else "obj-y")
    # foo-$(CONFIG_X) += bar.o style
    for m in re.finditer(r'(\w[\w-]*)-\$\((CONFIG_[A-Z0-9_]+)\)\s*\+=\s*([^\n]+)', txt):
        if base in [os.path.basename(x) for x in m.group(3).split()]:
            configs.append(m.group(2))
        if base in [os.path.basename(x) for x in comp.get(m.group(1) + ".o", [])]:
            configs.append(m.group(2))
    return sorted(set(configs))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".",
                    help="kernel tree root (default: cwd)")
    ap.add_argument("--dts-dir", default="arch/arm64/boot/dts/qcom")
    ap.add_argument("--dts", nargs="+",
                    default=["sm7150.dtsi", "sm7150-xiaomi-surya.dts"])
    ap.add_argument("--defconfig", default="arch/arm64/configs/surya_defconfig")
    ap.add_argument("--out", help="also write the markdown report here")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    dts_dir = os.path.join(root, args.dts_dir)
    entry = [os.path.join(dts_dir, f) for f in args.dts]
    sources = collect_sources(dts_dir, entry)
    nodes, labels, refs = parse_dts_files(sources)
    cfg = parse_defconfig(os.path.join(root, args.defconfig))
    drivers_dir = os.path.join(root, "drivers")

    compat_nodes = {}
    for n in nodes:
        for c in n.compatibles:
            compat_nodes.setdefault(c, []).append(n)
    hits = grep_compatibles(root, drivers_dir, sorted(compat_nodes))
    no_driver = [c for c, fs in hits.items() if not fs]
    bindings = grep_bindings(root, no_driver)

    # per-compatible verdict
    compat_info = {}
    for compat, files in hits.items():
        if compat.startswith("arm,cortex-") or compat == "arm,arch-cache":
            # handled by arch/arm64 code (cpu topology/cacheinfo), never by
            # an of_platform driver
            compat_info[compat] = ("ARCH", [])
            continue
        if not files:
            compat_info[compat] = ("BINDING-ONLY" if compat in bindings
                                   else "NO-DRIVER", [])
            continue
        cfgs = set()
        for f in files:
            if f.endswith(".c"):
                cfgs.update(makefile_configs_for(
                    os.path.join(root, f) if not os.path.isabs(f) else f, root))
        if not cfgs:
            compat_info[compat] = ("DRIVER-NOCFG?", files)
            continue
        enabled = [c for c in cfgs if c == "obj-y" or cfg.get(c) in ("y", "m")]
        if enabled:
            compat_info[compat] = ("OK", sorted(enabled))
        else:
            compat_info[compat] = ("DRIVER-DISABLED", sorted(cfgs))

    def node_verdict(n):
        if n.status == "disabled":
            return "DISABLED-IN-DTS"
        if not n.compatibles:
            return "NO-COMPATIBLE"
        stats = [compat_info[c][0] for c in n.compatibles]
        if "OK" in stats:
            return "OK"
        if all(s == "ARCH" for s in stats):
            return "ARCH"
        for bad in ("DRIVER-DISABLED", "NO-DRIVER", "BINDING-ONLY",
                    "DRIVER-NOCFG?"):
            if bad in stats:
                return bad
        return "OK"

    errors = []
    warns = []

    def node_named(suffix):
        return [n for n in nodes if n.name.split("@")[0] == suffix]

    def is_root_child(n):
        return n.path == ""

    # --- structural checks
    psci_nodes = [n for n in nodes
                  if any(c.startswith("arm,psci") for c in n.compatibles)]
    cpu_nodes = [n for n in nodes if n.name.startswith("cpu@")]
    if cpu_nodes and not psci_nodes:
        errors.append("CPUs use enable-method from DT but no /psci node "
                      "exists in the surya DTS (psci probe will fail; "
                      "secondary CPUs cannot be brought up via PSCI)")
    elif cpu_nodes and not any(n.path == "/psci" for n in psci_nodes):
        # kernel finds arm,psci* anywhere (of_find_matching_node), but
        # upstream convention/dt-schema expect it at /psci
        errors.append("psci node exists at %s, not at root /psci"
                      % psci_nodes[0].path)
    timer_nodes = [n for n in nodes
                   if "arm,armv8-timer" in n.compatibles]
    if not timer_nodes:
        errors.append("no arm,armv8-timer node found")
    else:
        ints = timer_nodes[0].block
        m = re.search(r'interrupts\s*=\s*([^;]+);', ints, re.S)
        ppi = re.findall(r'GIC_PPI\s+(\d+)', m.group(1)) if m else []
        if ppi:
            warns.append("timer PPI order in DTS: %s (mainline Qualcomm "
                         "pattern is 1,2,3,0; QEMU virt uses 13,14,11,10)"
                         % ",".join(ppi))
    mem_nodes = [n for n in nodes if n.name == "memory" or
                 n.name.startswith("memory@")]
    if not mem_nodes:
        errors.append("no /memory node found")
    else:
        m = re.search(r'reg\s*=\s*<([^>]+)>', mem_nodes[0].block)
        vals = [v for v in re.findall(r'\S+', m.group(1))] if m else []
        if vals and all(re.fullmatch(r'0[xX][0-9a-fA-F]+|[0-9a-fA-F]+', v)
                        and int(v, 0) == 0 for v in vals):
            warns.append("/memory reg is all-zero: RAM map relies on the "
                         "bootloader (ABL) filling it; raw boot without "
                         "bootloader patch would see no memory")
    gic_nodes = [n for n in nodes if any("gic" in c for c in n.compatibles)]
    if not gic_nodes:
        errors.append("no GIC interrupt-controller node found")
    else:
        g = gic_nodes[0]
        cells_m = re.search(r'#interrupt-cells\s*=\s*<\s*(\d+)\s*>', g.block)
        want = 3 if any("gic-v3" in c for c in g.compatibles) else 2
        if cells_m and int(cells_m.group(1)) != want:
            errors.append("GIC #interrupt-cells=%s but expected %d for %s"
                          % (cells_m.group(1), want, g.compatibles))
    # --- reg cell-format check: each <...> group of a reg property must
    #     have exactly parent(#address-cells + #size-cells) words, else the
    #     kernel decodes addresses/sizes shifted together (e.g. 2-word
    #     groups under a (2,2) soc bus silently become one bogus range).
    def eff_cells(rec, prop, default):
        while rec is not None:
            ms = re.findall(re.escape(prop) + r'\s*=\s*<\s*(\d+)\s*>',
                            rec.block)
            if ms:
                return int(ms[-1])
            rec = rec.parent_rec
        return default

    for n in nodes:
        rms = list(re.finditer(r'reg\s*=\s*([^;]+);', n.block))
        if not rms:
            continue
        groups = re.findall(r'<([^>]*)>', rms[-1].group(1))
        if not groups:
            continue
        want = eff_cells(n.parent_rec, '#address-cells', 2) + \
            eff_cells(n.parent_rec, '#size-cells', 2)
        bad = [len(g.split()) for g in groups if len(g.split()) != want]
        if bad:
            errors.append("%s: reg group sizes %s != parent-bus cells %d "
                          "(#address-cells+#size-cells); MMIO ranges will "
                          "decode incorrectly" % (n.path, bad, want))
    # undefined label refs
    undefined = [r for r in refs if r not in labels]
    if undefined:
        errors.append("undefined &label references: %s"
                      % ", ".join("&" + u for u in undefined))
    # aliases / stdout-path
    class _Fake:  # tiny wrapper to reuse node_named for alias search
        pass
    alias_text = "\n".join(src for _, src in sources)
    am = re.search(r'^\s*serial0\s*=\s*([^;]+);', strip_comments(alias_text),
                   re.M)
    if not am:
        errors.append("no serial0 alias defined")
    else:
        aval = am.group(1).strip()
        target = None
        lm = re.match(r'&([A-Za-z][\w-]*)', aval)
        pm = re.match(r'"([^"]*)"', aval)
        if lm:
            target = labels.get(lm.group(1))
        elif pm:
            pth = pm.group(1).strip("/")
            for n in nodes:
                if n.path.strip("/") == pth:
                    target = n
                    break
        if target is None:
            errors.append("serial0 alias target not found: %s" % aval)
        else:
            v = node_verdict(target)
            if v != "OK":
                errors.append("serial0 alias -> %s verdict=%s (console "
                              "will not work)" % (target.path, v))
            else:
                warns.append("INFO: serial0 alias -> %s (%s) OK"
                             % (target.path,
                                ", ".join(target.compatibles)))
    if "stdout-path" not in alias_text:
        warns.append("no stdout-path in chosen (kernel falls back to "
                     "first console=/alias)")

    # --- report
    out = []
    out.append("# surya DTS <-> driver <-> config sync audit")
    out.append("")
    out.append("DTS files scanned: %s"
               % ", ".join(os.path.relpath(p, root) for p, _ in sources))
    out.append("Nodes parsed: %d; distinct compatibles: %d; nodes with "
               "compatible: %d"
               % (len(nodes), len(compat_nodes),
                  sum(1 for n in nodes if n.compatibles)))
    out.append("")
    out.append("## Structural checks")
    out.append("")
    for e in errors:
        out.append("- ERROR: %s" % e)
    for w in warns:
        out.append("- WARN: %s" % w)
    if not errors and not warns:
        out.append("- all structural checks passed")
    out.append("")
    out.append("## Node verdicts (only nodes with a compatible)")
    out.append("")
    out.append("| node | compatible(s) | status | verdict |")
    out.append("|---|---|---|---|")
    counts = {}
    for n in nodes:
        if not n.compatibles:
            continue
        v = node_verdict(n)
        counts[v] = counts.get(v, 0) + 1
        out.append("| %s | %s | %s | %s |"
                   % (n.path,
                      "<br>".join(n.compatibles),
                      n.status or "okay(default)", v))
    out.append("")
    out.append("## Compatibles with no enabled driver (detail)")
    out.append("")
    any_detail = False
    for compat, (verdict, extra) in sorted(compat_info.items()):
        if verdict in ("OK",):
            continue
        any_detail = True
        out.append("- `%s` -> %s (%s)"
                   % (compat, verdict,
                      ", ".join(extra) if extra else "no drivers/ hit"))
    if not any_detail:
        out.append("- none")
    out.append("")
    out.append("Verdict counts: %s"
               % ", ".join("%s=%d" % kv for kv in sorted(counts.items())))
    out.append("Structural errors: %d; warnings: %d" % (len(errors), len(warns)))

    report = "\n".join(out) + "\n"
    sys.stdout.write(report)
    if args.out:
        open(args.out, "w").write(report)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
