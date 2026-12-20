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

# Optional extra lcc flags from <src_dir>/lcc.flags. Showcases without the file
# build as before.
EXTRA_FLAGS=()
if [[ -f "$SRC_DIR/lcc.flags" ]]; then
  read -r -a EXTRA_FLAGS < "$SRC_DIR/lcc.flags"
fi

# Compile with the GBDK-2020 mos6502:nes port (see SOURCES.md); -Wm-yS turns the .noi into a .sym.
"$LCC" -mmos6502:nes -Wa-l -Wl-m -Wl-j -Wm-yS "${EXTRA_FLAGS[@]}" -o "$OUT_ROM" "${C_FILES[@]}"
ls -lh "$OUT_ROM"
