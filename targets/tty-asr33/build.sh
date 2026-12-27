#!/usr/bin/env bash
# Usage: build.sh <src_dir> <out.txt|out.tape>
# Runs exactly $DMK_NODE_HOME/bin/node at the pinned version. There is no PATH fallback.
set -euo pipefail

SRC_DIR="${1:?Usage: build.sh <src_dir> <out_artifact>}"
OUT="${2:?Usage: build.sh <src_dir> <out_artifact>}"
PINNED="v26.13.1"

if [[ -z "${DMK_NODE_HOME:-}" ]]; then
  echo "ERROR: DMK_NODE_HOME is not set; unpack Node.js ${PINNED#v} linux-x64 and point it there (SOURCES.md)." >&2
  exit 1
fi
NODE="$DMK_NODE_HOME/bin/node"
if [[ ! -x "$NODE" ]]; then
  echo "ERROR: Node.js not found at $NODE" >&2
  exit 1
fi
for name in ${!NODE_@} OPENSSL_CONF; do unset "$name"; done
FOUND="$("$NODE" --version)"
if [[ "$FOUND" != "$PINNED" ]]; then
  echo "ERROR: $NODE reports $FOUND; this pack is pinned to ${PINNED#v}" >&2
  exit 1
fi

mkdir -p "$(dirname "$OUT")"
rm -f "$OUT" # a failed build leaves no older artifact behind
exec "$NODE" "$(dirname "$0")/vm.mjs" build "$SRC_DIR" "$OUT"
