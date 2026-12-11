#!/usr/bin/env python3
"""Regenerate patches/0001-original-palettes.patch from the palette list below (stdlib only).

The patch creates src/builtin-palettes.def from nothing (build.sh deletes the upstream file first),
so no line of the upstream table appears in it, not even as a removed line.
Colours are RGB here; the emulator wants 0xAABBGGRR.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Same four-shade looks as web/showcase.js; ids are positions in this list.
PALETTES = [
    ("DMG Green", [(155, 188, 15), (139, 172, 15), (48, 98, 48), (15, 56, 15)]),
    ("Pocket Silver", [(224, 232, 224), (160, 176, 160), (80, 96, 80), (24, 32, 24)]),
    ("Amber CRT", [(255, 207, 102), (217, 130, 24), (115, 56, 9), (31, 13, 3)]),
    ("Graphite", [(232, 237, 242), (147, 161, 178), (58, 70, 86), (11, 13, 15)]),
    ("Neutral Grey", [(240, 240, 240), (168, 168, 168), (88, 88, 88), (16, 16, 16)]),
    ("Ocean Blue", [(224, 240, 255), (128, 176, 224), (48, 88, 136), (8, 16, 32)]),
]


def abgr(rgb: tuple[int, int, int]) -> str:
    r, g, b = rgb
    return f"0xFF{b:02X}{g:02X}{r:02X}"


def def_lines() -> list[str]:
    lines = ["/* Original palettes for Demake Everything (see tools/binjgb). Index = position. */"]
    for i, (name, cols) in enumerate(PALETTES):
        lines.append(f"PAL3({', '.join(abgr(c) for c in cols)}) /* {i}: {name} */")
    return lines


def main() -> int:
    out = Path(__file__).resolve().parent / "patches" / "0001-original-palettes.patch"
    body = def_lines()
    text = ("Replace the built-in palette table with an original one (new file; build.sh removes\n"
            "the upstream file of the same name before applying this).\n\n"
            "--- /dev/null\n+++ b/src/builtin-palettes.def\n"
            f"@@ -0,0 +1,{len(body)} @@\n" + "".join(f"+{l}\n" for l in body))
    out.write_text(text, encoding="utf-8")
    print(out, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
