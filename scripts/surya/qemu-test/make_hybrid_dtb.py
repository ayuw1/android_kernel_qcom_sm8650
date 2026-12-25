#!/usr/bin/env python3
"""Build a hybrid DTB: the real surya (SM7150) tree patched with just the
platform devices that QEMU's generic `virt` machine actually provides
(GICv3, PL011 console, PSCI-over-HVC, arch timer interrupts, DRAM window).

Purpose: boot the surya kernel Image on QEMU `virt` with as much of the
surya DTB intact as possible, to see how far it gets and where it diverges.
This is NOT a SM7150 machine model: QEMU has none. Every patch applied is
listed on stdout and recorded in SURYA-QEMU-SYNC-REPORT.md.

Variant B (--disable-qcom-soc) additionally sets status="disabled" on every
qcom-compatible node under /soc, so no Qualcomm driver touches MMIO that
does not exist on virt. That isolates "surya SoC topology in DT" from
"Qualcomm peripheral drivers probing fake MMIO".

Only stdlib is used (own minimal FDT parser/emitter below).
"""
import argparse
import copy
import struct
import sys

FDT_MAGIC = 0xD00DFEED
FDT_BEGIN_NODE = 1
FDT_END_NODE = 2
FDT_PROP = 3
FDT_NOP = 4
FDT_END = 9


class Node:
    def __init__(self, name):
        self.name = name
        self.props = []          # list of [name, bytes] (ordered)
        self.children = []       # list[Node]
        self.parent = None

    def get(self, pname, default=None):
        for n, v in self.props:
            if n == pname:
                return v
        return default

    def set(self, pname, value):
        for pair in self.props:
            if pair[0] == pname:
                pair[1] = value
                return
        self.props.append([pname, value])

    def delete(self, pname):
        self.props = [p for p in self.props if p[0] != pname]

    def strings(self, pname):
        v = self.get(pname)
        if v is None:
            return []
        return [s.decode("utf-8", "replace") for s in v.split(b"\x00") if s]

    def words(self, pname):
        v = self.get(pname)
        if v is None or len(v) % 4:
            return []
        return list(struct.unpack(">%dI" % (len(v) // 4), v))

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def compatibles(self):
        return self.strings("compatible")


def parse(data):
    if len(data) < 40 or struct.unpack(">I", data[:4])[0] != FDT_MAGIC:
        raise ValueError("not an FDT blob")
    (_magic, totalsize, off_struct, off_strings, off_rsvmap, _ver,
     _last, _bootcpu, size_strings, size_struct) = struct.unpack(
        ">10I", data[:40])
    reserves = []
    pos = off_rsvmap
    while True:
        addr, size = struct.unpack(">QQ", data[pos:pos + 16])
        pos += 16
        if addr == 0 and size == 0:
            break
        reserves.append((addr, size))

    strings = data[off_strings:off_strings + size_strings]

    def prop_name(off):
        end = strings.index(b"\x00", off)
        return strings[off:end].decode("utf-8", "replace")

    root = None
    stack = []
    pos = off_struct
    endpos = off_struct + size_struct
    while pos < endpos:
        (token,) = struct.unpack(">I", data[pos:pos + 4])
        pos += 4
        if token == FDT_BEGIN_NODE:
            end = data.index(b"\x00", pos)
            name = data[pos:end].decode("utf-8", "replace")
            pos = (end + 4) & ~3
            node = Node(name)
            if stack:
                node.parent = stack[-1]
                stack[-1].children.append(node)
            else:
                root = node
            stack.append(node)
        elif token == FDT_PROP:
            length, nameoff = struct.unpack(">II", data[pos:pos + 8])
            pos += 8
            value = data[pos:pos + length]
            pos += (length + 3) & ~3
            stack[-1].props.append([prop_name(nameoff), value])
        elif token == FDT_END_NODE:
            stack.pop()
        elif token == FDT_NOP:
            continue
        elif token == FDT_END:
            break
        else:
            raise ValueError("bad token %d at %d" % (token, pos - 4))
    return root, reserves


def emit(root, reserves):
    strings = bytearray()
    string_off = {}

    def soff(name):
        if name not in string_off:
            string_off[name] = len(strings)
            strings.extend(name.encode("utf-8") + b"\x00")
        return string_off[name]

    struct_block = bytearray()

    def pad4(buf):
        while len(buf) % 4:
            buf.append(0)

    def write_node(node):
        struct_block.extend(struct.pack(">I", FDT_BEGIN_NODE))
        struct_block.extend(node.name.encode("utf-8") + b"\x00")
        pad4(struct_block)
        for pname, value in node.props:
            struct_block.extend(struct.pack(">III", FDT_PROP,
                                            len(value), soff(pname)))
            struct_block.extend(value)
            pad4(struct_block)
        for child in node.children:
            write_node(child)
        struct_block.extend(struct.pack(">I", FDT_END_NODE))

    write_node(root)
    struct_block.extend(struct.pack(">I", FDT_END))

    rsv = bytearray()
    for addr, size in reserves:
        rsv.extend(struct.pack(">QQ", addr, size))
    rsv.extend(struct.pack(">QQ", 0, 0))

    header_size = 40
    off_rsvmap = header_size
    off_struct = off_rsvmap + len(rsv)
    off_strings = off_struct + len(struct_block)
    totalsize = off_strings + len(strings)

    header = struct.pack(
        ">10I", FDT_MAGIC, totalsize, off_struct, off_strings, off_rsvmap,
        17, 16, 0, len(strings), len(struct_block))
    return header + bytes(rsv) + bytes(struct_block) + bytes(strings)


def pack_words(words):
    return struct.pack(">%dI" % len(words), *words)


def find_by_compatible(root, substrings):
    out = []
    for node in root.walk():
        if any(s in c for c in node.compatibles() for s in substrings):
            out.append(node)
    return out


def phandle_of(node):
    w = node.words("phandle") or node.words("linux,phandle")
    return w[0] if w else None


def max_phandle(root):
    m = 0
    for node in root.walk():
        p = phandle_of(node)
        if p:
            m = max(m, p)
    return m


def find_node_by_phandle(root, ph):
    for node in root.walk():
        if phandle_of(node) == ph:
            return node
    return None


def dump(root, out):
    def fmt_words(b):
        if len(b) % 4 == 0 and b:
            return "<" + " ".join("%x" % w for w in
                                   struct.unpack(">%dI" % (len(b) // 4), b)) + ">"
        return repr(b[:40])

    def rec(node, path):
        line = path + "/" + node.name + " {"
        out.append(line)
        for pname, value in node.props:
            svals = [s for s in value.split(b"\x00") if s]
            if svals and all(all(32 <= ch < 127 for ch in s) for s in svals) \
                    and value.endswith(b"\x00"):
                out.append('    %s = "%s";' % (pname, '", "'.join(
                    s.decode() for s in svals)))
            else:
                out.append("    %s = %s;" % (pname, fmt_words(value)))
        for child in node.children:
            rec(child, path + "/" + node.name)
        out.append("  }")

    rec(root, "")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--surya-dtb", required=True)
    ap.add_argument("--virt-dtb", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--disable-qcom-soc", action="store_true",
                    help="variant B: status=disabled on qcom nodes under /soc")
    ap.add_argument("--virt-cpu-regs", action="store_true",
                    help="variant C: rewrite surya cpu@* reg MPIDRs "
                         "(0x0,0x100,...,0x700) to QEMU virt's flat 0..7")
    ap.add_argument("--dump", action="store_true",
                    help="print tree of --surya-dtb and exit")
    args = ap.parse_args()

    surya, reserves = parse(open(args.surya_dtb, "rb").read())
    if args.dump:
        lines = []
        dump(surya, lines)
        print("\n".join(lines))
        return 0

    virt, _ = parse(open(args.virt_dtb, "rb").read())
    applied = []

    # --- GIC: surya intc lives under /soc (1-cell bus addresses, phandle 1);
    #     virt intc lives at root with 2-cell reg ranges. In-place prop swap
    #     would corrupt reg decoding (reg is decoded with the PARENT bus's
    #     #address-cells). So: move a copy of the virt intc (incl. ITS
    #     children) to the surya root, keeping the surya phandle so every
    #     existing interrupt-parent=<1> reference keeps working, and drop
    #     the old /soc intc node (two arm,gic-v3 nodes must not coexist).
    surya_intc = find_by_compatible(surya, ["arm,gic"])[0]
    virt_intc = find_by_compatible(virt, ["arm,gic"])[0]
    intc_phandle = phandle_of(surya_intc)
    new_intc = copy.deepcopy(virt_intc)
    new_intc.set("phandle", pack_words([intc_phandle]))
    for child in new_intc.children:
        child.delete("phandle")
        child.delete("linux,phandle")
        child.parent = new_intc
    new_intc.parent = surya
    surya.children.append(new_intc)
    surya_intc.parent.children.remove(surya_intc)
    applied.append(
        "intc: virt /%s moved to surya root (it was /soc/%s) with surya "
        "phandle %#x kept; compatible=%s reg=<%s>; %d ITS child(ren) copied; "
        "old /soc intc node removed"
        % (new_intc.name, surya_intc.name, intc_phandle,
           new_intc.strings("compatible"),
           " ".join("%x" % w for w in new_intc.words("reg")),
           len(new_intc.children)))

    # --- PSCI: copy virt node wholesale (method=hvc on QEMU virt; the real
    #     surya hardware uses method=smc via EL3 firmware -- see DTS fix)
    virt_psci = find_by_compatible(virt, ["arm,psci"])[0]
    psci = copy.deepcopy(virt_psci)
    # The surya DTS ships its own /psci (method=smc, for hardware).
    # Replace it instead of appending a second "psci" node: duplicate
    # node names make QEMU reject the DTB at startup
    # (qemu_fdt_add_subnode: Failed to create subnode /psci: FDT_ERR_EXISTS).
    n_replaced = 0
    for old_psci in find_by_compatible(surya, ["arm,psci"]):
        old_psci.parent.children.remove(old_psci)
        n_replaced += 1
    psci.parent = surya
    surya.children.append(psci)
    applied.append("psci: copied from virt (%s, method=%s); replaced %d "
                   "existing surya psci node(s) (DTS node uses method=smc "
                   "for hardware)"
                   % (psci.strings("compatible"),
                      psci.strings("method"), n_replaced))

    # --- Arch timer interrupts: take virt encoding (same PPIs, virt GIC
    #     #interrupt-cells=3 layout) so PPI routing matches the patched GIC
    surya_timer = find_by_compatible(surya, ["arm,armv8-timer"])[0]
    virt_timer = find_by_compatible(virt, ["arm,armv8-timer"])[0]
    if virt_timer.get("interrupts") is not None:
        surya_timer.set("interrupts", virt_timer.get("interrupts"))
        applied.append("timer: interrupts replaced with virt encoding <%s>"
                       % " ".join("%x" % w for w in virt_timer.words("interrupts")))

    # --- Memory window: virt DRAM base/size for the -m used in the test
    surya_mem = [c for c in surya.children if c.name.startswith("memory")][0]
    virt_mem = [c for c in virt.children if c.name.startswith("memory")][0]
    surya_mem.set("reg", virt_mem.get("reg"))
    applied.append("memory: reg replaced with virt <%s>"
                   % " ".join("%x" % w for w in virt_mem.words("reg")))

    # --- PL011 console: copy virt serial node; re-point interrupt-parent to
    #     surya intc phandle, clocks to a copied fixed-clock node, fresh
    #     phandle, alias serial0 -> PL011
    virt_pl011 = find_by_compatible(virt, ["pl011"])[0]
    pl011 = copy.deepcopy(virt_pl011)
    ph = max_phandle(surya) + 1
    pl011.set("phandle", pack_words([ph]))
    pl011.set("interrupt-parent", pack_words([intc_phandle]))
    clock_note = "no clocks prop"
    clk_words = pl011.words("clocks")
    if clk_words:
        src = find_node_by_phandle(virt, clk_words[0])
        if src is not None:
            clk = copy.deepcopy(src)
            ph2 = ph + 1
            clk.set("phandle", pack_words([ph2]))
            clk.parent = surya
            surya.children.append(clk)
            # every cell referencing the old clock phandle must be rewritten
            # (virt PL011 lists the same fixed clock twice: <&clk &clk>)
            new_clk = [ph2 if w == clk_words[0] else w for w in clk_words]
            pl011.set("clocks", pack_words(new_clk))
            clock_note = "clock node '%s' copied with phandle %#x" % (
                clk.name, ph2)
    pl011.parent = surya
    surya.children.append(pl011)
    applied.append("pl011: copied from virt as /%s phandle %#x, "
                   "interrupt-parent -> intc %#x, %s"
                   % (pl011.name, ph, intc_phandle, clock_note))

    aliases = None
    for c in surya.children:
        if c.name == "aliases":
            aliases = c
    if aliases is None:
        aliases = Node("aliases")
        aliases.parent = surya
        surya.children.append(aliases)
    # dtc compiles aliases to node-path strings; the kernel's alias scan
    # expects that form, so use the string of the PL011's absolute path
    aliases.set("serial0", ("/" + pl011.name).encode("utf-8") + b"\x00")
    applied.append("aliases: serial0 -> \"/%s\" (was \"/soc/serial@a88000\", "
                   "the qcom GENI UART); PL011 phandle %#x unused by alias"
                   % (pl011.name, ph))

    # --- Variant C: CPU reg MPIDRs. Surya encodes affinity-1 per core
    #     (0x0, 0x100, ..., 0x700); QEMU virt assigns flat MPIDRs 0..7, so
    #     PSCI CPU_ON(0x100+) returns INVALID_PARAMETERS (-22) and only CPU0
    #     ever comes up. Rewrite reg (and node unit-address) to 0..7.
    if args.virt_cpu_regs:
        cpus = None
        for c in surya.children:
            if c.name == "cpus":
                cpus = c
        n = 0
        if cpus is not None:
            for cpu in cpus.children:
                if cpu.name.startswith("cpu@"):
                    cpu.set("reg", pack_words([0, n]))
                    cpu.name = "cpu@%x" % n
                    n += 1
        applied.append("variant C: rewrote %d cpu reg MPIDRs to flat 0..%d "
                       "(QEMU virt assignment); surya hardware encoding was "
                       "0x0,0x100,...,0x700" % (n, n - 1))

    # --- Variant B: disable every qcom node under /soc
    if args.disable_qcom_soc:
        soc = None
        for c in surya.children:
            if c.name.startswith("soc"):
                soc = c
        n_disabled = 0
        if soc is not None:
            for node in soc.walk():
                if any("qcom" in comp for comp in node.compatibles()):
                    node.set("status", b"disabled\x00")
                    n_disabled += 1
        applied.append("variant B: status=disabled set on %d qcom-compatible "
                       "nodes under /soc" % n_disabled)

    blob = emit(surya, reserves)
    # round-trip self-check
    reparsed, _ = parse(blob)
    assert find_by_compatible(reparsed, ["arm,gic"]), "round-trip failed"

    open(args.out, "wb").write(blob)
    print("wrote %s (%d bytes)" % (args.out, len(blob)))
    print("patches applied, in order:")
    for i, desc in enumerate(applied, 1):
        print("  %d. %s" % (i, desc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
