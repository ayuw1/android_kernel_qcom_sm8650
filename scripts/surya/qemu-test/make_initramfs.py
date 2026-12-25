#!/usr/bin/env python3
# Build a tiny initramfs for the QEMU virt smoke test:
#   /init         static aarch64 ELF using raw syscalls only
#                 (write(1, marker); reboot(POWER_OFF); loop)
#   /dev/console  (5,1), /dev/null (1,3)
# Usage: make_initramfs.py <output-dir>   (needs keystone-engine: pip install keystone-engine)
import gzip
import struct
import sys
from pathlib import Path

outdir = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/surya-qemu-test")
outdir.mkdir(parents=True, exist_ok=True)

from keystone import Ks, KS_ARCH_ARM64, KS_MODE_LITTLE_ENDIAN

MSG = b"SURYA-QEMU-TEST: init reached userspace on QEMU virt\n"

asm = f"""
_start:
    mov x8, #64
    mov x0, #1
    adr x1, msg
    mov x2, #{len(MSG)}
    svc #0
    mov x8, #142
    movz x0, #0xdead
    movk x0, #0xfee1, lsl #16
    movz x1, #0x1969
    movk x1, #0x2812, lsl #16
    movz x2, #0xfedc
    movk x2, #0x4321, lsl #16
    mov x3, #0
    svc #0
loop:
    b loop
msg:
"""
ks = Ks(KS_ARCH_ARM64, KS_MODE_LITTLE_ENDIAN)
hdr_size = 64 + 56
entry = 0x400000 + hdr_size
code, _ = ks.asm(asm, addr=entry)
code = bytes(code) + MSG
filesize = hdr_size + len(code)

ehdr = bytearray(64)
ehdr[:4] = b"\x7fELF"
ehdr[4] = 2  # ELFCLASS64
ehdr[5] = 1  # little endian
ehdr[6] = 1  # EV_CURRENT
struct.pack_into("<HHI", ehdr, 16, 2, 183, 1)  # ET_EXEC, EM_AARCH64, version
struct.pack_into("<Q", ehdr, 24, entry)         # e_entry
struct.pack_into("<Q", ehdr, 32, 64)            # e_phoff
struct.pack_into("<HHH", ehdr, 52, 64, 56, 1)   # ehsize, phentsize, phnum

phdr = bytearray(56)
struct.pack_into("<II", phdr, 0, 1, 7)           # PT_LOAD, RWX
struct.pack_into("<Q", phdr, 8, 0)               # p_offset
struct.pack_into("<Q", phdr, 16, 0x400000)       # p_vaddr
struct.pack_into("<Q", phdr, 24, 0x400000)       # p_paddr
struct.pack_into("<Q", phdr, 32, filesize)       # p_filesz
struct.pack_into("<Q", phdr, 40, filesize)       # p_memsz
struct.pack_into("<Q", phdr, 48, 0x1000)         # p_align

(outdir / "init").write_bytes(bytes(ehdr) + bytes(phdr) + code)


def newc(name, data, mode, rdevmajor=0, rdevminor=0):
    namesz = len(name) + 1
    # 13 fields after the literal "070701" magic (110-byte header total)
    fields = [0, mode, 0, 0, 1, 0, len(data), 0, 0, rdevmajor, rdevminor, namesz, 0]
    out = b"070701" + b"".join(b"%08x" % f for f in fields)
    out += name.encode() + b"\0"
    out += b"\0" * ((4 - len(out) % 4) % 4)
    out += data
    out += b"\0" * ((4 - len(out) % 4) % 4)
    return out


arc = b""
arc += newc("init", (outdir / "init").read_bytes(), 0o100755)
arc += newc("dev", b"", 0o040755)
arc += newc("dev/console", b"", 0o020600, 5, 1)
arc += newc("dev/null", b"", 0o020666, 1, 3)
arc += newc("TRAILER!!!", b"", 0)
arc += b"\0" * ((512 - len(arc) % 512) % 512)
with gzip.open(outdir / "initramfs.cpio.gz", "wb") as f:
    f.write(arc)
print(f"initramfs written: {outdir / 'initramfs.cpio.gz'} ({len(arc)} bytes uncompressed)")
