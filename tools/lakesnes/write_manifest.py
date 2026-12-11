#!/usr/bin/env python3
"""Write web/vendor/lakesnes.build.json (stdlib only)."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--vendor", required=True)
    ap.add_argument("--pin", required=True)
    ap.add_argument("--repo-url", required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--emsdk-version", required=True)
    ap.add_argument("--emcc-version", required=True)
    ap.add_argument("--flags-file", required=True)
    ap.add_argument("--sources", nargs="+", required=True)
    ap.add_argument("--build-dir", action="append", required=True)
    ap.add_argument("--patch", action="append", default=[])
    ap.add_argument("--protocol-url", required=True)
    args = ap.parse_args()

    root = Path(args.repo_root)
    vendor = Path(args.vendor)
    flags = [ln for ln in Path(args.flags_file).read_text().splitlines() if ln]
    names = ("lakesnes.js", "lakesnes.wasm")
    builds = [{n: sha256(Path(d) / n) for n in names} for d in args.build_dir]
    outputs = {n: {"sha256": sha256(vendor / n), "bytes": (vendor / n).stat().st_size} for n in names}

    patches = []
    for p in args.patch:
        rel = Path(p).resolve().relative_to(root.resolve()).as_posix()
        entry = {"path": rel, "sha256": sha256(Path(p)), "license": "MIT"}
        if "ipl" in Path(p).name:
            entry["protocol_url"] = args.protocol_url
            entry["note"] = "Original MIT code written from the published protocol description only."
        patches.append(entry)

    manifest = {
        "name": "lakesnes",
        "upstream": {"repo": args.repo_url, "sha": args.pin, "license": "MIT"},
        "emsdk": {"image": args.image, "version": args.emsdk_version, "emcc": args.emcc_version},
        "sources": args.sources,
        "compiler_flags": flags,
        "command": "emcc " + " ".join(flags) + " " + " ".join(args.sources) + " -o lakesnes.js",
        "boot_rom_removal": {
            "symbol": "bootRom",
            "tool": "tools/lakesnes/strip_symbol.py",
            "method": "definition located and deleted by name; contents never displayed, stored or diffed",
        },
        "patches": patches,
        "outputs": outputs,
        "builds": builds,
    }
    Path(args.out).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
