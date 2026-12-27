#!/usr/bin/env python3
"""Generate clean-room NES 2bpp tiles for BlockCraft '85 into src/tiles.h.

The bytes are upload data for GBDK's set_bkg_data / set_sprite_data, which take
the low and high plane bytes paired per row and write the planar PPU pattern
tables themselves. They are not in native NES CHR order. World blocks are 16x16
metatiles built from four 8x8 tiles so that one attribute-table palette
(per 16x16 area) colours one block. The 5x7 font glyph shapes are shared with the
Game Boy Color showcase generator.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "src" / "tiles.h"
GBC_GEN = HERE.parent.parent / "blockcraft-gbc" / "tools" / "gen_tiles.py"

_spec = importlib.util.spec_from_file_location("gbc_gen_tiles", GBC_GEN)
_gbc = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_gbc)
FONT_5X7: dict[str, list[str]] = _gbc.FONT_5X7

SHADE = {".": 0, "1": 1, "2": 2, "3": 3, "#": 3}


def encode_tile(rows: list[str]) -> list[int]:
    assert len(rows) == 8, rows
    data: list[int] = []
    for r in rows:
        assert len(r) == 8, r
        lo = hi = 0
        for x, ch in enumerate(r):
            v = SHADE[ch]
            bit = 7 - x
            if v & 1:
                lo |= 1 << bit
            if v & 2:
                hi |= 1 << bit
        data += (lo, hi)
    return data


class Lcg:
    def __init__(self, seed: int) -> None:
        self.s = seed & 0xFFFF

    def next(self, n: int) -> int:
        self.s = (self.s * 25173 + 13849) & 0xFFFF
        return (self.s >> 5) % n


def grid(fill: str) -> list[list[str]]:
    return [[fill] * 16 for _ in range(16)]


def speckle(g: list[list[str]], seed: int, chars: str, count: int) -> None:
    rng = Lcg(seed)
    for _ in range(count):
        g[rng.next(16)][rng.next(16)] = chars[rng.next(len(chars))]


def block_grids() -> list[tuple[str, list[list[str]]]]:
    out: list[tuple[str, list[list[str]]]] = []

    sky = grid(".")
    out.append(("SKY", sky))

    cloud = grid(".")
    for y in range(16):
        for x in range(16):
            dx, dy = x - 7.5, y - 8.5
            if dx * dx / 56.0 + dy * dy / 20.0 < 1.0:
                cloud[y][x] = "1"
            if dx * dx / 56.0 + dy * dy / 20.0 < 1.0 and dy > 1.5:
                cloud[y][x] = "2"
    out.append(("CLOUD", cloud))

    cave = grid("#")
    speckle(cave, 11, "22#", 26)
    out.append(("CAVE", cave))

    grass = grid("2")
    speckle(grass, 21, "2223#", 70)
    for x in range(16):
        for y in range(4):
            grass[y][x] = "1"
        grass[4][x] = "1" if (x % 3 != 1) else "2"
        grass[5][x] = "2" if (x % 4 != 0) else "#"
    speckle(grass, 22, "13", 6)
    out.append(("GRASS", grass))

    dirt = grid("2")
    speckle(dirt, 31, "1#2212", 60)
    out.append(("DIRT", dirt))

    stone = grid("2")
    speckle(stone, 41, "1#2", 48)
    for i in range(16):
        stone[(i * 5 + 3) % 16][i] = "#"
        stone[(i * 5 + 4) % 16][i] = "#"
    out.append(("STONE", stone))

    ore = grid("#")
    speckle(ore, 51, "##2", 30)
    for cx, cy in ((4, 4), (11, 5), (6, 11), (12, 12)):
        for dy in (0, 1):
            for dx in (0, 1):
                ore[cy + dy][cx + dx] = "1"
        ore[cy][cx + 1] = "2"
    out.append(("ORE", ore))

    bedrock = grid("#")
    speckle(bedrock, 61, "2#", 40)
    out.append(("BEDROCK", bedrock))

    wood = grid("#")
    for y in range(16):
        for x in range(16):
            col = x % 8
            wood[y][x] = "#" if col in (0, 7) else ("2" if col in (1, 2, 5, 6) else "1")
    speckle(wood, 71, "2#", 10)
    out.append(("WOOD", wood))

    leaves = grid("2")
    speckle(leaves, 81, "1#212", 90)
    for y in (0, 15):
        for x in range(16):
            if (x + y) % 3 == 0:
                leaves[y][x] = "#"
    out.append(("LEAVES", leaves))

    planks = grid("1")
    for y in range(16):
        for x in range(16):
            if y % 8 == 7 or y % 8 == 0 and y > 0:
                planks[y][x] = "#"
            elif (x + 8 * ((y // 8) % 2)) % 16 == 0:
                planks[y][x] = "#"
            elif y % 8 in (2, 5) and x % 5 == 2:
                planks[y][x] = "2"
    out.append(("PLANKS", planks))

    torch = grid("#")
    for y in range(3, 15):
        torch[y][7] = "2"
        torch[y][8] = "2"
    flame = ["....11....", "...1221...", "...1221...", "....11...."]
    for dy, row in enumerate(flame):
        for dx, ch in enumerate(row):
            if ch != ".":
                torch[1 + dy][3 + dx] = ch
    out.append(("TORCH", torch))

    hud = grid("#")
    out.append(("HUDBG", hud))
    return out


def tiles_of_block(g: list[list[str]]) -> list[list[int]]:
    tiles = []
    for ty in range(2):
        for tx in range(2):
            rows = ["".join(g[ty * 8 + y][tx * 8 + x] for x in range(8)) for y in range(8)]
            tiles.append(encode_tile(rows))
    return tiles


def font_glyph(ch: str) -> list[int]:
    """Light glyph (index 1) on an opaque dark (index 3) cell, so text never shows the backdrop."""
    pat = FONT_5X7.get(ch, FONT_5X7[" "])
    rows = ["#" * 8]
    for line in pat:
        rows.append("#" + "".join("1" if c == "#" else "#" for c in line) + "##")
    return encode_tile(rows)


SPRITES: list[tuple[str, list[str]]] = [
    ("SPR_HEAD", [
        "..3333..",
        ".333333.",
        ".311311.",
        ".311311.",
        ".333333.",
        ".322223.",
        "..3333..",
        "........",
    ]),
    ("SPR_BODY0", [
        ".222222.",
        "22222222",
        "21222212",
        "21222212",
        ".222222.",
        ".33..33.",
        ".33..33.",
        ".33..33.",
    ]),
    ("SPR_BODY1", [
        ".222222.",
        "22222222",
        "21222212",
        "21222212",
        ".222222.",
        "..3333..",
        "..3333..",
        "..3..3..",
    ]),
    ("SPR_RETICLE", [
        "111..111",
        "1......1",
        "1.......",
        "........",
        "........",
        "1.......",
        "1......1",
        "111..111",
    ]),
    ("SPR_SLIME0", [
        "........",
        "....1111",
        "..112222",
        ".1222222",
        "12212222",
        "12222222",
        "12222222",
        ".3333333",
    ]),
    ("SPR_SLIME1", [
        "........",
        "........",
        "........",
        "....1111",
        "..112222",
        ".1222222",
        "12222222",
        "33333333",
    ]),
    ("SPR_HEART", [
        ".11..11.",
        "12211221",
        "12222221",
        "12222221",
        ".122221.",
        "..1221..",
        "...11...",
        "........",
    ]),
    ("SPR_SPLIT", [
        "33333333",
        "33333333",
        "33333333",
        "33333333",
        "33333333",
        "33333333",
        "33333333",
        "33333333",
    ]),
]


def emit(lines: list[str], name: str, data: list[int]) -> None:
    lines.append(f"static const uint8_t {name}[] = {{")
    for i in range(0, len(data), 16):
        lines.append("    " + ", ".join(f"0x{b:02X}" for b in data[i:i + 16]) + ",")
    lines.append("};")
    lines.append("")


def main() -> None:
    lines = [
        "/* Auto-generated by tools/gen_tiles.py; clean-room 2bpp tiles, low/high bytes paired per row for GBDK set_*_data. */",
        "#ifndef BLOCKCRAFT_NES_TILES_H",
        "#define BLOCKCRAFT_NES_TILES_H",
        "#include <stdint.h>",
        "",
    ]
    blocks = block_grids()
    # Background pattern layout: 0 = blank sky, 1 = opaque dark, 32..95 = ASCII font,
    # 100.. = metatile quads (four tiles per block type: TL TR BL BR).
    bg: list[list[int]] = [[0] * 16 for _ in range(256)]
    bg[1] = encode_tile(["#" * 8] * 8)
    for code in range(32, 96):
        bg[code] = font_glyph(chr(code))
    mt_base = 100
    for idx, (name, g) in enumerate(blocks):
        lines.append(f"#define B_{name} {idx}U")
        for k, t in enumerate(tiles_of_block(g)):
            bg[mt_base + idx * 4 + k] = t
    lines.append(f"#define B_COUNT {len(blocks)}U")
    lines.append(f"#define MT_BASE {mt_base}U")
    last = mt_base + len(blocks) * 4
    lines.append(f"#define BG_TILE_COUNT {last}U")
    lines.append("")
    for idx, (name, _) in enumerate(SPRITES):
        lines.append(f"#define {name} {idx}U")
    lines.append(f"#define SPR_TILE_COUNT {len(SPRITES)}U")
    lines.append("")
    flat: list[int] = []
    for t in bg[:last]:
        flat.extend(t)
    emit(lines, "BG_TILES", flat)
    sflat: list[int] = []
    for _, g in SPRITES:
        sflat.extend(encode_tile(g))
    emit(lines, "SPR_TILES", sflat)
    lines.append("#endif")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Generated {OUT.name}: {last} BG tiles, {len(SPRITES)} sprite tiles")


if __name__ == "__main__":
    main()
