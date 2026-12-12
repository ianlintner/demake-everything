#!/usr/bin/env python3
"""Write web/vendor/binjgb.build.json (stdlib only)."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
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
    ap.add_argument("--exports-file", required=True)
    ap.add_argument("--def-file", required=True)
    ap.add_argument("--sources", nargs="+", required=True)
    ap.add_argument("--build-dir", action="append", required=True)
    ap.add_argument("--patch", action="append", default=[])
    args = ap.parse_args()

    root = Path(args.repo_root)
    vendor = Path(args.vendor)
    flags = [ln for ln in Path(args.flags_file).read_text().splitlines() if ln]
    names = ("binjgb.js", "binjgb.wasm")
    builds = [{n: sha256(Path(d) / n) for n in names} for d in args.build_dir]
    outputs = {n: {"sha256": sha256(vendor / n), "bytes": (vendor / n).stat().st_size} for n in names}
    patches = [{"path": Path(p).resolve().relative_to(root.resolve()).as_posix(),
                "sha256": sha256(Path(p)), "license": "MIT"} for p in args.patch]
    entries = len(re.findall(r"^PAL3?\(", Path(args.def_file).read_text(), flags=re.M))
    compile_flags = [f for f in flags if not f.startswith("-s")]
    link_flags = [f for f in flags if f.startswith("-s")]
    exports = Path(args.exports_file)

    manifest = {
        "name": "binjgb",
        "upstream": {"repo": args.repo_url, "sha": args.pin, "license": "MIT"},
        "emsdk": {"image": args.image, "version": args.emsdk_version, "emcc": args.emcc_version},
        "sources": args.sources,
        "compiler_flags": compile_flags,
        "link_flags": link_flags + ["-sEXPORTED_FUNCTIONS=@src/emscripten/exported.json"],
        "exported_functions": {"file": "src/emscripten/exported.json (upstream, at the pin)",
                               "sha256": sha256(exports)},
        "command": "emcc " + " ".join(flags) + " -sEXPORTED_FUNCTIONS=@src/emscripten/exported.json "
                   + " ".join(args.sources) + " -o binjgb.js",
        "palette_table": {
            "entries": entries,
            "origin": "original, tools/binjgb/gen_palettes.py",
            "upstream_file_removed": "src/builtin-palettes.def (deleted before the patch is applied)",
        },
        "patches": patches,
        "outputs": outputs,
        "builds": builds,
    }
    Path(args.out).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
