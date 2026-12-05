#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="${1:?Usage: build.sh <src_dir> <out_rom>}"
OUT_ROM="${2:?Usage: build.sh <src_dir> <out_rom>}"

GBDK_HOME="${GBDK_HOME:-$HOME/.local/share/gbdk}"
LCC="$GBDK_HOME/bin/lcc"

if [[ ! -x "$LCC" ]]; then
  echo "ERROR: GBDK-2020 lcc not found at $LCC" >&2
  echo "Install GBDK-2020 to ~/.local/share/gbdk or set GBDK_HOME." >&2
  exit 1
fi

mkdir -p "$(dirname "$OUT_ROM")"

# Collect all .c files in SRC_DIR
mapfile -t C_FILES < <(find "$SRC_DIR" -maxdepth 2 -name '*.c' | sort)
if [[ ${#C_FILES[@]} -eq 0 ]]; then
  echo "ERROR: No .c files found in $SRC_DIR" >&2
  exit 1
fi

# Compile with GBDK-2020 for DMG-01 (-Wm-yn sets cartridge header title, -Wl-yp fixes header/global checksums)
"$LCC" -Wa-l -Wl-m -Wl-j -Wm-yS -o "$OUT_ROM" "${C_FILES[@]}"
ls -lh "$OUT_ROM"
