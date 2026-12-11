#!/usr/bin/env bash
# Build the LakeSnes WebAssembly core into web/vendor (core only, no SDL).
# Usage: build.sh [--prepare-only]   (prints the prepared work dir, skips the compile)
# Needs: git, patch, python3, a docker-compatible CLI with the emsdk image cached.
set -euo pipefail

PIN=9db90b86e46a377609305e298dd92d71cd1d4c8a
REPO_URL=https://github.com/angelo-wf/LakeSnes.git
EMSDK_IMAGE=docker.io/emscripten/emsdk
EMSDK_VERSION=3.1.74
PROTOCOL_URL=https://snes.nesdev.org/wiki/Booting_the_SPC700
CONTAINER_CLI=${CONTAINER_CLI:-docker}

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$HERE/../.." && pwd)
VENDOR=$REPO_ROOT/web/vendor
SCRATCH=$HERE/.scratch
mkdir -p "$SCRATCH"
WORK=$(mktemp -d "$SCRATCH/build.XXXXXX")

cleanup() {
  # Only ever remove the directory mktemp just created inside our own scratch dir.
  case "$WORK" in
    "$SCRATCH"/build.*) if [ -d "$WORK" ]; then rm -rf -- "$WORK"; fi ;;
  esac
}
PREPARE_ONLY=0
if [ "${1:-}" = "--prepare-only" ]; then PREPARE_ONLY=1; fi
trap '[ "$PREPARE_ONLY" = 1 ] || cleanup' EXIT

SOURCES=(snes/spc.c snes/dsp.c snes/apu.c snes/cpu.c snes/dma.c snes/ppu.c snes/cart.c
         snes/input.c snes/statehandler.c snes/snes.c snes/snes_other.c)
mapfile -t FLAGS < <(grep -v '^$' "$HERE/flags.txt")

echo "== fetch $PIN" >&2
git clone --quiet "$REPO_URL" "$WORK/src"
git -C "$WORK/src" checkout --quiet "$PIN"
[ "$(git -C "$WORK/src" rev-parse HEAD)" = "$PIN" ] || { echo "pin mismatch" >&2; exit 1; }

echo "== verify license / API / layout at pin" >&2
head -1 "$WORK/src/LICENSE.txt" | grep -qx 'MIT License' || { echo "unexpected license" >&2; exit 1; }
grep -q 'Copyright (c) 2021-2023 angelo_wf and contributors' "$WORK/src/LICENSE.txt"
for sym in snes_init snes_free snes_reset snes_runFrame snes_loadRom snes_setButtonState \
           snes_setPixelFormat snes_setPixels snes_setSamples snes_saveBattery snes_loadBattery; do
  grep -q "$sym(" "$WORK/src/snes/snes.h" || { echo "missing API $sym" >&2; exit 1; }
done
grep -q 'pixelBuffer\[512 \* 4 \* 239 \* 2\]' "$WORK/src/snes/ppu.h" || { echo "pixel layout changed" >&2; exit 1; }
grep -q 'size is 4 (rgba) \* 512 (w) \* 480 (h)' "$WORK/src/snes/snes_other.c" || { echo "frame layout changed" >&2; exit 1; }
grep -q 'ramSize' "$WORK/src/snes/cart.h"

echo "== remove upstream boot array (by name) and apply patches" >&2
python3 -I "$HERE/strip_symbol.py" "$WORK/src/snes/apu.c" bootRom >&2
PATCHES=("$HERE"/patches/*.patch)
for p in "${PATCHES[@]}"; do
  patch -p1 -d "$WORK/src" --quiet < "$p"
done
if grep -q 'bootRom' "$WORK/src/snes/apu.c"; then echo "boot array reference remains" >&2; exit 1; fi
cp "$HERE/shim.c" "$WORK/src/shim.c"

if [ "$PREPARE_ONLY" = 1 ]; then
  # Leave the stripped and patched tree in place and print its work dir on stdout.
  echo "$WORK"
  exit 0
fi

compile() {
  local out=$1
  mkdir -p "$WORK/$out"
  "$CONTAINER_CLI" run --rm -v "$WORK:/work" -w /work/src -e EM_CACHE=/tmp/emcache \
    "$EMSDK_IMAGE:$EMSDK_VERSION" \
    emcc "${FLAGS[@]}" "${SOURCES[@]}" shim.c -o "/work/$out/lakesnes.js"
}

echo "== build 1" >&2; compile out1
echo "== build 2" >&2; compile out2
for f in lakesnes.js lakesnes.wasm; do
  cmp -s "$WORK/out1/$f" "$WORK/out2/$f" || { echo "non-reproducible build: $f" >&2; exit 1; }
done
EMCC_VERSION=$("$CONTAINER_CLI" run --rm "$EMSDK_IMAGE:$EMSDK_VERSION" emcc --version | head -1)

mkdir -p "$VENDOR"
cp "$WORK/out1/lakesnes.js" "$WORK/out1/lakesnes.wasm" "$VENDOR/"
chmod 644 "$VENDOR/lakesnes.js" "$VENDOR/lakesnes.wasm"
{
  cat "$WORK/src/LICENSE.txt"
  cat <<NOTE

----------------------------------------------------------------------
Modification note

The files lakesnes.js and lakesnes.wasm were built from LakeSnes at commit
$PIN
($REPO_URL) with these changes:
 - the upstream boot-ROM array and its read path were removed (by name,
   mechanically; see tools/lakesnes/strip_symbol.py);
 - an original MIT-licensed replacement implements the four-port upload
   handshake natively (tools/lakesnes/patches), from the published protocol
   description at $PROTOCOL_URL;
 - the SDL front end was left out and a thin shim (tools/lakesnes/shim.c)
   exposes the core to JavaScript.
Modifications are copyright their contributors and released under the same
MIT terms as above.
NOTE
} > "$VENDOR/LICENSE.lakesnes"

PATCH_ARGS=()
for p in "${PATCHES[@]}"; do PATCH_ARGS+=(--patch "$p"); done
python3 -I "$HERE/write_manifest.py" --repo-root "$REPO_ROOT" --out "$VENDOR/lakesnes.build.json" \
  --vendor "$VENDOR" --pin "$PIN" --repo-url "$REPO_URL" --image "$EMSDK_IMAGE" \
  --emsdk-version "$EMSDK_VERSION" --emcc-version "$EMCC_VERSION" --flags-file "$HERE/flags.txt" \
  --sources "${SOURCES[@]}" shim.c --build-dir "$WORK/out1" --build-dir "$WORK/out2" \
  --protocol-url "$PROTOCOL_URL" "${PATCH_ARGS[@]}"
echo "== done" >&2
