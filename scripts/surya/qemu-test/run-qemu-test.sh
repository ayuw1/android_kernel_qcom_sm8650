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
