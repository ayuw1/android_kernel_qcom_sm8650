#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
#
# Fast stage-1 build of the 6.1 SM7150 (surya) kernel in this tree.
#
# Usage:
#   scripts/surya/build.sh [zip]
#
# Environment:
#   CLANG_DIR   directory with clang/lld (AOSP clang-r510928 recommended).
#               Default: clang in PATH, else $HOME/clang-r510928,
#               else /tmp/toolchain/clang-host/clang-r510928 (sandbox).
#   HOSTTOOLS   directory with flex/bison/bc/m4 (default: PATH, then
#               /tmp/toolchain/host/bin).
#   JOBS        parallel jobs (default: nproc).
#   OUT         output dir (default: out-surya).
#
# Produces $OUT/arch/arm64/boot/Image.gz and
# $OUT/arch/arm64/boot/dts/qcom/sm7150-xiaomi-surya.dtb.
# With "zip", also packs an AnyKernel3 zip into $OUT/.
#
# Host requirements: gcc/make (host tools), flex, bison, bc, m4, perl,
# xz/gzip, python3, and an AOSP clang-r510928 (see scripts/surya/README.md
# for how to fetch it with git, no apt needed).
set -euo pipefail

srctree=$(cd "$(dirname "$0")/../.." && pwd)
cd "$srctree"

OUT=${OUT:-$srctree/out-surya}
JOBS=${JOBS:-$(nproc)}

# --- toolchain ---
if [ -z "${CLANG_DIR:-}" ]; then
	if command -v clang >/dev/null 2>&1; then
		CLANG_DIR=$(dirname "$(command -v clang)")/..
	elif [ -d "$HOME/clang-r510928" ]; then
		CLANG_DIR=$HOME/clang-r510928
	elif [ -d /tmp/toolchain/clang-host/clang-r510928 ]; then
		CLANG_DIR=/tmp/toolchain/clang-host/clang-r510928
	else
		echo "error: no clang found; set CLANG_DIR (AOSP clang-r510928)" >&2
		exit 1
	fi
fi
export PATH="$CLANG_DIR/bin:${HOSTTOOLS:-/tmp/toolchain/host/bin}:$PATH"

# certs/extract-cert needs OpenSSL headers + libcrypto on the host.
# If they were staged under $HOSTTOOLS/include|lib (sandbox without
# libssl-dev), point the host compiler at them.
HOSTTOOLS_DIR=${HOSTTOOLS:-/tmp/toolchain/host/bin}
if [ -f "$HOSTTOOLS_DIR/../include/openssl/bio.h" ]; then
	export CPATH="$HOSTTOOLS_DIR/../include${CPATH:+:$CPATH}"
	export LIBRARY_PATH="$HOSTTOOLS_DIR/../lib${LIBRARY_PATH:+:$LIBRARY_PATH}"
fi

for tool in clang ld.lld flex bison bc m4 perl python3; do
	command -v "$tool" >/dev/null 2>&1 || {
		echo "error: host tool '$tool' not found in PATH" >&2
		exit 1
	}
done

export ARCH=arm64
export LLVM=1
export KBUILD_BUILD_USER=surya-builder
export KBUILD_BUILD_HOST=6.1-port

mkdir -p "$OUT"
make -C "$srctree" O="$OUT" defconfig
"$srctree/scripts/kconfig/merge_config.sh" -m -O "$OUT" "$OUT/.config" \
	"$srctree/arch/arm64/configs/vendor/surya.fragment"
make -C "$srctree" O="$OUT" olddefconfig

# Fail loudly if a key driver was dropped by olddefconfig instead of
# silently producing a kernel that cannot probe the SoC.
for opt in CONFIG_ARCH_QCOM CONFIG_SM_GCC_6150 CONFIG_SM_CAMCC_6150 \
	   CONFIG_SM_DISPCC_6150 CONFIG_SM_GPUCC_6150 CONFIG_SM_VIDEOCC_6150 \
	   CONFIG_PINCTRL_SM6150 CONFIG_INTERCONNECT_QCOM_SM6150 \
	   CONFIG_QCOM_CLK_RPMH CONFIG_QCOM_RPMH CONFIG_QCOM_SCM \
	   CONFIG_QCOM_PDC CONFIG_SPMI_MSM_PMIC_ARB \
	   CONFIG_SERIAL_QCOM_GENI CONFIG_MMC_SDHCI_MSM; do
	grep -q "^${opt}=y$" "$OUT/.config" || {
		echo "error: ${opt} did not survive olddefconfig" >&2
		exit 1
	}
done

echo ">> building Image.gz + surya DTB with -j$JOBS (LLVM=1, clang: $(clang --version | head -n1))"
make -C "$srctree" O="$OUT" -j"$JOBS" Image.gz \
	qcom/sm7150-xiaomi-surya.dtb

ls -lh "$OUT/arch/arm64/boot/Image.gz" \
	"$OUT/arch/arm64/boot/dts/qcom/sm7150-xiaomi-surya.dtb"

# Save the exact resolved config next to the fragment for reference.
cp "$OUT/.config" "$srctree/arch/arm64/configs/surya_defconfig"

if [ "${1:-}" = "zip" ]; then
	AK3=${AK3:-/tmp/AnyKernel3}
	if [ ! -d "$AK3/tools" ]; then
		rm -rf "$AK3"
		git clone --depth 1 -q https://github.com/osm0sis/AnyKernel3 "$AK3"
	fi
	scripts/surya/anykernel/mkzip.sh "$OUT" "$AK3" "$OUT"
fi

echo ">> done"
