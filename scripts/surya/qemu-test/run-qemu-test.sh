#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
#
# QEMU virt smoke test for the surya 6.1 kernel Image.
#
# What this does and does NOT prove:
#   The kernel Image (extracted from the AnyKernel zip) booted on
#   QEMU's `virt` machine with QEMU's own generated DTB reaches
#   userspace /init from a tiny initramfs and powers down cleanly.
#   No Qualcomm driver is probed in that setup (the virt DTB has no
#   qcom nodes), so this validates the Image on a generic ARMv8
#   machine only -- it is NOT a surya hardware boot test.
#   Booting with the surya DTB on virt hangs with no serial output
#   (expected: GIC/clocks/UART described by it do not exist on virt).
#   Both outcomes are logged; see logs/ from the committed run.
#
#   Hybrid tests additionally boot the surya DTB with ONLY the nodes
#   virt actually provides patched in (GICv3/PL011/PSCI-HVC/timer/DRAM;
#   see make_hybrid_dtb.py and SURYA-QEMU-SYNC-REPORT.md). QEMU has no
#   SM7150 machine, so this is the closest possible emulation, and the
#   patch list is exactly the DTB<->virt divergence list. It still does
#   not validate Qualcomm drivers against real MMIO/clocks/hardware.
#
# Environment:
#   WORK   scratch dir (default /tmp/surya-qemu-test)
#   Requirements: curl (npm registry), gcc (host, for the glibc shim),
#   python3 + keystone-engine (pip install keystone-engine).
#
# QEMU itself is fetched from the npm registry package
# qemu-portable-linux-x64 (vendored linux-x64 QEMU 11.0.2). That build
# needs GLIBC_2.38 symbols; on older-glibc hosts patch_glibc_version.py
# rewrites the copies' verneed GLIBC_2.38 -> GLIBC_2.36 and
# glibc-shim.c provides the 13 missing symbols (semantics differ only
# for C23 0b literals, unused by QEMU here). Disclose, don't hide.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
WORK=${WORK:-/tmp/surya-qemu-test}
mkdir -p "$WORK" "$here/logs"

ZIP="$root/AnyKernel3-surya/surya-6.1.193-surya+-normal.zip"
[ -s "$ZIP" ] || { echo "error: $ZIP not found (build it first: scripts/surya/build.sh zip)" >&2; exit 1; }

# --- 1. QEMU binary (npm registry) ---
if [ ! -x "$WORK/qpkg/bin/qemu-system-aarch64" ]; then
	curl -sL -o "$WORK/qemu-portable.tgz" \
		https://registry.npmjs.org/qemu-portable-linux-x64/-/qemu-portable-linux-x64-0.1.0.tgz
	mkdir -p "$WORK/pkg"
	tar -xzf "$WORK/qemu-portable.tgz" -C "$WORK/pkg"
	cp -r "$WORK/pkg/package" "$WORK/qpkg"
	# glibc version shim + verneed patch (no-op needed on glibc >= 2.38 hosts;
	# harmless there because a real 2.38 libc is found first for its symbols
	# -- keep the preload only when the unpatched binary fails to start)
	gcc -shared -fPIC -O2 -o "$WORK/glibc-shim.so" "$here/glibc-shim.c" \
		-Wl,--version-script="$here/glibc-shim.map"
	if "$WORK/qpkg/bin/qemu-system-aarch64" --version >/dev/null 2>&1; then
		echo "qemu runs unpatched (host glibc >= 2.38)"
	else
		python3 "$here/patch_glibc_version.py" "$WORK/qpkg"
		echo "patched qemu verneed GLIBC_2.38 -> GLIBC_2.36, using shim via LD_PRELOAD"
		export LD_PRELOAD="$WORK/glibc-shim.so"
	fi
fi

QEMU="$WORK/qpkg/bin/qemu-system-aarch64"
"${QEMU}" --version | head -n 1

# --- 2. Kernel Image + surya DTB from the AnyKernel zip ---
python3 -c "
import zipfile, sys
z = zipfile.ZipFile('$ZIP')
z.extract('Image.gz', '$WORK')
z.extract('dtb', '$WORK')
"
gunzip -kf "$WORK/Image.gz"
DTB="$WORK/dtb"
IMAGE="$WORK/Image"

# --- 3. Tiny initramfs ---
python3 "$here/make_initramfs.py" "$WORK"

run() { # <logfile> [extra qemu args...]
	local log="$1"; shift
	echo ">> $log $*"
	timeout 120 "${QEMU}" -machine virt -cpu cortex-a57 -m 2048 -smp 2 \
		-kernel "$IMAGE" -initrd "$WORK/initramfs.cpio.gz" \
		-append "console=ttyAMA0" -display none -serial stdio \
		-monitor none -no-reboot "$@" > "$log" 2>&1 || true
}

# Test 1: QEMU-generated virt DTB -> expect boot to /init, marker, poweroff
run "$here/logs/qemu-virt-boot.log"
grep -q "SURYA-QEMU-TEST: init reached userspace" "$here/logs/qemu-virt-boot.log" \
	&& echo "TEST1 PASS: reached userspace init on virt" \
	|| echo "TEST1 FAIL: see logs/qemu-virt-boot.log"

# Test 2: surya DTB on virt -> expect hang/no output (platform mismatch)
run "$here/logs/qemu-surya-dtb-hang.log" -dtb "$DTB"
if ! grep -q "SURYA-QEMU-TEST" "$here/logs/qemu-surya-dtb-hang.log"; then
	echo "TEST2 as expected: surya DTB does not boot on virt (no init marker)"
else
	echo "TEST2 unexpected: surya DTB reached init on virt -- investigate!"
fi

# --- 4. Hybrid surya-on-virt tests (see SURYA-QEMU-SYNC-REPORT.md) ---
# QEMU has no SM7150 machine. make_hybrid_dtb.py patches ONLY the nodes
# virt actually provides (GICv3, PL011, PSCI/HVC, timer PPIs, DRAM) into
# the surya DTB. Variants:
#   A: platform patches only (qcom drivers still probe fake MMIO)
#   B: A + status=disabled on qcom nodes under /soc
#   C: A + CPU reg MPIDRs rewritten to virt's flat 0..7 (all 8 CPUs up)
run_hybrid() { # <dtb> <logfile> <label>
	local dtb="$1" log="$2" label="$3"
	echo ">> $log (hybrid $label)"
	timeout 60 "${QEMU}" -machine virt,gic-version=3 -cpu cortex-a57 \
		-smp 8 -m 2048 -kernel "$IMAGE" -dtb "$dtb" \
		-initrd "$WORK/initramfs.cpio.gz" \
		-append "console=ttyAMA0 earlycon=pl011,0x9000000" \
		-display none -serial stdio -monitor none -no-reboot \
		> "$log" 2>&1 || true
}

# Reference values for the patches: the DTB for these exact machine
# options, via dumpdtb. Note: the dumped file is NOT identical to the
# DTB QEMU uses at runtime (booting the dumped file directly hangs --
# observed, see report); only individual node values are copied from
# it, and the hybrid boots below are the validation.
timeout 10 "${QEMU}" -machine virt,gic-version=3,dumpdtb="$WORK/virt3.dtb" \
	-cpu cortex-a57 -smp 8 -m 2048 -display none -serial none \
	-monitor none >/dev/null 2>&1 || true

python3 "$here/make_hybrid_dtb.py" --surya-dtb "$DTB" \
	--virt-dtb "$WORK/virt3.dtb" --out "$WORK/hybridA.dtb" \
	> "$WORK/hybridA.patch.log"
python3 "$here/make_hybrid_dtb.py" --surya-dtb "$DTB" \
	--virt-dtb "$WORK/virt3.dtb" --out "$WORK/hybridB.dtb" \
	--disable-qcom-soc > "$WORK/hybridB.patch.log"
python3 "$here/make_hybrid_dtb.py" --surya-dtb "$DTB" \
	--virt-dtb "$WORK/virt3.dtb" --out "$WORK/hybridC.dtb" \
	--virt-cpu-regs > "$WORK/hybridC.patch.log"

for V in A B C; do
	run_hybrid "$WORK/hybrid$V.dtb" "$here/logs/qemu-hybrid$V-boot.log" "$V"
	if grep -q "SURYA-QEMU-TEST: init reached userspace" \
		"$here/logs/qemu-hybrid$V-boot.log"; then
		echo "HYBRID-$V PASS: surya DTB (patched) reached userspace init"
	else
		echo "HYBRID-$V FAIL: see logs/qemu-hybrid$V-boot.log"
	fi
done
grep -q "Brought up 1 node, 8 CPUs" "$here/logs/qemu-hybridC-boot.log" \
	&& echo "HYBRID-C CPUs: all 8 secondary CPUs booted via PSCI" \
	|| echo "HYBRID-C CPUs: NOT all 8 CPUs up -- see logs/qemu-hybridC-boot.log"

# --- 5. DTS <-> driver <-> config sync audit ---
python3 "$here/audit_sync.py" --root "$root" \
	--out "$here/logs/sync-audit.md" >/dev/null \
	&& echo "AUDIT PASS: 0 structural errors (logs/sync-audit.md)" \
	|| echo "AUDIT FAIL: structural errors present (logs/sync-audit.md)"
