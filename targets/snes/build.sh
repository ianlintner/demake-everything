#!/usr/bin/env bash
# Build a SNES (LoROM) cartridge with PVSnesLib (816-tcc + WLA-DX).
# Usage: build.sh <src_dir> <out_rom>
# src_dir must contain a PVSnesLib Makefile (ROMNAME, data.asm, *.c).
set -euo pipefail

SRC_DIR="$(cd "${1:?Usage: build.sh <src_dir> <out_rom>}" && pwd)"
OUT_ROM="${2:?Usage: build.sh <src_dir> <out_rom>}"

export PVSNESLIB_HOME="${PVSNESLIB_HOME:-$HOME/.local/share/pvsneslib}"
if [[ ! -x "$PVSNESLIB_HOME/devkitsnes/bin/816-tcc" ]]; then
  echo "ERROR: PVSnesLib not found at $PVSNESLIB_HOME" >&2
  echo "Install PVSnesLib 4.8.0 (https://github.com/alekmaul/pvsneslib/releases) or set PVSNESLIB_HOME." >&2
  exit 1
fi

BUILD_DIR="$(mktemp -d "${TMPDIR:-/tmp}/dmk-snes-XXXXXX")"
trap 'rm -rf "$BUILD_DIR"' EXIT
cp -a "$SRC_DIR"/. "$BUILD_DIR"/

make -C "$BUILD_DIR" >"$BUILD_DIR/build.log" 2>&1 || { cat "$BUILD_DIR/build.log" >&2; exit 1; }
grep -iE 'warning|error' "$BUILD_DIR/build.log" | grep -viE '^\s*$|No warnings or errors' || true

ROMNAME="$(sed -n 's/^export ROMNAME := //p' "$SRC_DIR/Makefile")"
mkdir -p "$(dirname "$OUT_ROM")"
cp "$BUILD_DIR/$ROMNAME.sfc" "$OUT_ROM"
# Keep the WLA symbol file next to the ROM so QA scripts can read/assert game RAM by name
[[ -f "$BUILD_DIR/$ROMNAME.sym" ]] && cp "$BUILD_DIR/$ROMNAME.sym" "${OUT_ROM%.*}.sym"
ls -lh "$OUT_ROM"
