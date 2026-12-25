#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
#
# Pack a surya build as an AnyKernel3 zip.
# Usage: mkzip.sh <build output dir> <AnyKernel3 checkout> <destination dir>
#
# The zip contains Image.gz + dtb (to be placed inside the header-v2
# boot image) and anykernel.sh; the installer replaces only boot.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
[ $# -eq 3 ] || { sed -n '4,7s/^# //p' "$0"; exit 1; }
out=$(realpath "$1")
ak=$(realpath "$2")
mkdir -p "$3"
dest=$(realpath "$3")

boot=$out/arch/arm64/boot
ver=$(cat "$out/include/config/kernel.release")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

mkdir "$tmp/base"
cp -r "$ak"/{META-INF,LICENSE,tools} "$tmp/base"
cp "$boot/Image.gz" "$tmp/base"
cp "$boot/dts/qcom/sm7150-xiaomi-surya.dtb" "$tmp/base/dtb"

pack() { # <suffix> <title> <trial>
	local zip="$dest/surya-$ver-$1.zip"
	sed -e "s/@TITLE@/$2/" -e "s/@TRIAL@/$3/" \
		"$here/anykernel.sh" > "$tmp/base/anykernel.sh"
	rm -f "$zip"
	python3 - "$tmp/base" "$zip" <<'PYEOF'
import os, sys, zipfile
base, dst = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for root, dirs, files in os.walk(base):
        dirs.sort()
        for f in sorted(files):
            full = os.path.join(root, f)
            z.write(full, os.path.relpath(full, base))
PYEOF
	echo "$zip"
}

pack trial "(TRIAL)" 1
pack normal "stage-1" 0

(cd "$dest" && sha256sum "surya-$ver"-*.zip > SHA256SUMS)
