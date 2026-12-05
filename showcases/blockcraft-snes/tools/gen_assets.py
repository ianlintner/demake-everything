#!/usr/bin/env python3
"""Clean-room asset generator for BlockCraft '93 (SNES demake).

Everything here is original procedural/hand-authored pixel art. Outputs raw SNES
VRAM/CGRAM binaries + a C header into ../src so the ROM build is fully reproducible:

  blocks.pic   BG1 4bpp tiles in 16x16 tile-mode layout (block k -> base (k%8)*2 + (k//8)*32)
  far.pic/.map BG2 4bpp parallax mountains + clouds (32x32 map, 8x8 tiles)
  hud.pic      BG3 2bpp font, hearts, panels, logo bricks
  sprites.pic  OBJ 4bpp tiles in 16x16 cell layout (cell c -> base (c%8)*2 + (c//8)*32)
  pal_<phase>.pal  full 512-byte CGRAM per day phase (BG dims at night, torches stay lit)
  sfx_*.brr    BRR sound effects (synthesised WAV -> snesbrr)
"""
from __future__ import annotations

import math
import os
import random
import struct
import subprocess
import sys
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
GB_TOOLS = HERE.parent.parent / "blockcraft-gb" / "tools"
sys.path.insert(0, str(GB_TOOLS))
from gen_tiles import FONT_5X7  # noqa: E402  (reuse our own clean-room 5x7 font)

# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------

def bgr555(rgb: tuple[int, int, int]) -> int:
    r, g, b = (max(0, min(255, int(c))) for c in rgb)
    return ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)


def hexrgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


SLOT_BG = "1b2133"  # index 15 of every block palette: dark slot backdrop for hotbar icons

SKY = {
    "day": "78b4ff",
    "dusk1": "f0a070",
    "dusk2": "8a4a78",
    "night": "0a0e28",
    "dawn1": "6a5a9a",
    "dawn2": "f4b48a",
}

# BG palettes (16 colours each); index 0 transparent
PAL_EARTH = ["000000", "2e6b1f", "4a9a2c", "79c64a", "4a2f1c", "6e4a2c", "8f6640", "b89a5a",
             "d8c07a", "efdca0", "d8303a", "f4d03a", "2a1a10", "3f8a2a", "5fb03a", SLOT_BG]
PAL_STONE = ["000000", "3c3c44", "5a5a64", "7a7a84", "9a9aa4", "c0c0c8", "18181c", "8a6a50",
             "e0b090", "1e8a8a", "5ae0e0", "d8ffff", "101014", "14141a", "24242c", SLOT_BG]
PAL_WOOD = ["000000", "3a2614", "5c3e22", "7a5634", "c8a46a", "6a4a24", "a07a40", "c8a060",
            "1f5a1c", "2f8030", "4caa44", "a8d8f0", "f0ffff", "c82828", "8a8a94", SLOT_BG]
PAL_LIGHT = ["000000", "5c3e22", "8a6438", "e03018", "f88020", "ffd040", "fff8c0", "000000",
             "000000", "000000", "000000", "000000", "000000", "000000", "000000", SLOT_BG]
PAL_FAR = ["000000", "4a5a8a", "6a7cb0", "e8f0ff", "3a6a5a", "4e8a6e", "ffffff", "c8d8f0",
           "000000", "000000", "000000", "000000", "000000", "000000", "000000", "000000"]

# HUD 2bpp palettes (4 colours each, CGRAM 0..31)
HUD_PALS = [
    ["000000", "ffffff", "101018", "26304a"],  # 0 text white / panel navy
    ["000000", "ffe050", "101018", "26304a"],  # 1 highlight yellow
    ["000000", "e8303a", "301010", "26304a"],  # 2 hearts on navy HUD strip
    ["000000", "70e070", "101018", "26304a"],  # 3 OK green
    ["000000", "ff7070", "101018", "26304a"],  # 4 missing red
    ["000000", "5cc040", "7a5030", "1a1008"],  # 5 logo grass/dirt
    ["000000", "c8c8d0", "7a7a84", "1a1a20"],  # 6 logo stone
    ["000000", "a8b8e0", "5a6a90", "26304a"],  # 7 panel border (fill = text navy)
]

# Sprite palettes (CGRAM 128..255)
SPAL_PLAYER = ["000000", "1a1410", "e8b088", "c08060", "4a3020", "2aa0a0", "1a7070", "3a4ab0",
               "26307a", "6a6a70", "ffffff", "3050c0", "7a5634", "a0a0a8", "000000", "000000"]
SPAL_MOB = ["000000", "101410", "5aa050", "3a7034", "2a9aa8", "1a6a74", "4a3a8a", "2e2460",
            "080808", "8ae070", "5cc048", "3a8a30", "1a4a14", "e8ffe0", "000000", "000000"]
SPAL_UI = ["000000", "080808", "ffffff", "a0a0a8", "ffe050", "1b2133", "141418", "000000",
           "000000", "000000", "000000", "000000", "000000", "000000", "000000", "000000"]
SPAL_ITEMS = ["000000", "141418", "5c3e22", "a07a40", "202024", "e8c8b0", "a08070", "f0f0f8",
              "5ae0f0", "1e8a9a", "a07a40", "8a8a94", "e02828", "8a1414", "4caa44", SLOT_BG]

PHASES = ["day", "dusk1", "dusk2", "night", "dawn1", "dawn2"]
PHASE_TINT = {
    "day": (1.00, 1.00, 1.00),
    "dusk1": (0.92, 0.78, 0.72),
    "dusk2": (0.62, 0.52, 0.62),
    "night": (0.34, 0.36, 0.52),
    "dawn1": (0.55, 0.52, 0.70),
    "dawn2": (0.90, 0.80, 0.78),
}


def tint(h: str, t: tuple[float, float, float]) -> tuple[int, int, int]:
    r, g, b = hexrgb(h)
    return int(r * t[0]), int(g * t[1]), int(b * t[2])


def build_cgram(phase: str) -> bytes:
    t = PHASE_TINT[phase]
    cols: list[tuple[int, int, int]] = [(0, 0, 0)] * 256
    # HUD (0..31) stays constant; CGRAM 0 is the backdrop sky
    for p, pal in enumerate(HUD_PALS):
        for i, c in enumerate(pal):
            cols[p * 4 + i] = hexrgb(c)
    cols[0] = hexrgb(SKY[phase])
    for slot, pal in ((2, PAL_EARTH), (3, PAL_STONE), (4, PAL_WOOD), (6, PAL_FAR)):
        for i, c in enumerate(pal):
            cols[slot * 16 + i] = tint(c, t)
    for i, c in enumerate(PAL_LIGHT):  # torches glow at night
        cols[5 * 16 + i] = hexrgb(c)
    # Sprites: always full brightness
    for slot, pal in ((0, SPAL_PLAYER), (1, SPAL_MOB), (2, SPAL_UI), (3, PAL_EARTH), (4, PAL_STONE),
                      (5, PAL_WOOD), (6, PAL_LIGHT), (7, SPAL_ITEMS)):
        for i, c in enumerate(pal):
            cols[128 + slot * 16 + i] = hexrgb(c)
    return b"".join(struct.pack("<H", bgr555(c)) for c in cols)


# ---------------------------------------------------------------------------
# Tile encoders
# ---------------------------------------------------------------------------

def enc4(px: list[list[int]]) -> bytes:
    out = bytearray(32)
    for r in range(8):
        for c in range(8):
            v = px[r][c]
            bit = 7 - c
            out[2 * r] |= (v & 1) << bit
            out[2 * r + 1] |= ((v >> 1) & 1) << bit
            out[16 + 2 * r] |= ((v >> 2) & 1) << bit
            out[16 + 2 * r + 1] |= ((v >> 3) & 1) << bit
    return bytes(out)


def enc2(px: list[list[int]]) -> bytes:
    out = bytearray(16)
    for r in range(8):
        for c in range(8):
            v = px[r][c]
            bit = 7 - c
            out[2 * r] |= (v & 1) << bit
            out[2 * r + 1] |= ((v >> 1) & 1) << bit
    return bytes(out)


def split16(img: list[list[int]]) -> list[list[list[int]]]:
    """16x16 -> [TL, TR, BL, BR] 8x8 subtiles."""
    return [[row[x:x + 8] for row in img[y:y + 8]] for y in (0, 8) for x in (0, 8)]


def place16(sheet: list[bytes], base: int, img: list[list[int]], enc=enc4) -> None:
    tl, tr, bl, br = split16(img)
    sheet[base] = enc(tl)
    sheet[base + 1] = enc(tr)
    sheet[base + 16] = enc(bl)
    sheet[base + 17] = enc(br)


def cell_base(k: int) -> int:
    return (k % 8) * 2 + (k // 8) * 32


def blank(n: int = 16, v: int = 0) -> list[list[int]]:
    return [[v] * n for _ in range(n)]


def art(rows: list[str], legend: dict[str, int]) -> list[list[int]]:
    assert len(rows) == 16, len(rows)
    out = []
    for r in rows:
        assert len(r) == 16, (r, len(r))
        out.append([legend.get(ch, 0) for ch in r])
    return out


# ---------------------------------------------------------------------------
# Procedural block textures (16x16, palette-indexed)
# ---------------------------------------------------------------------------

def noise_fill(seed: int, choices: list[int], weights: list[int]) -> list[list[int]]:
    rng = random.Random(seed)
    return [[rng.choices(choices, weights)[0] for _ in range(16)] for _ in range(16)]


def tex_dirt(seed=11):
    return noise_fill(seed, [4, 5, 6], [2, 6, 2])


def tex_grass():
    img = tex_dirt(12)
    rng = random.Random(13)
    for x in range(16):
        depth = 3 + rng.choice([0, 0, 1, 1, 2])
        for y in range(depth):
            img[y][x] = rng.choice([2, 2, 3]) if y < depth - 1 else 1
        if rng.random() < 0.3:
            img[depth][x] = 1
    return img


def tex_sand():
    return noise_fill(21, [7, 8, 9], [2, 6, 3])


def tex_stone(seed=31):
    img = noise_fill(seed, [2, 3, 4], [2, 6, 2])
    rng = random.Random(seed + 1)
    for _ in range(3):  # cracks
        x, y = rng.randrange(16), rng.randrange(16)
        for _ in range(5):
            img[y][x] = 1
            x = (x + rng.choice([-1, 0, 1])) % 16
            y = (y + 1) % 16
    return img


def tex_cobble():
    img = blank(16, 3)
    rng = random.Random(41)
    stones = [(1, 1, 6, 5), (8, 0, 7, 6), (0, 7, 5, 5), (6, 7, 6, 4), (12, 7, 4, 5), (2, 12, 6, 4), (9, 12, 7, 4)]
    for x0, y0, w, h in stones:
        shade = rng.choice([3, 4, 3])
        for y in range(y0, min(16, y0 + h)):
            for x in range(x0, min(16, x0 + w)):
                img[y][x] = shade
        for x in range(x0, min(16, x0 + w)):
            img[min(15, y0 + h - 1)][x] = 2
        for y in range(y0, min(16, y0 + h)):
            img[y][min(15, x0 + w - 1)] = 2
        img[y0][x0] = 5
    for y in range(16):
        for x in range(16):
            if img[y][x] == 3 and rng.random() < 0.12:
                img[y][x] = 1
    return img


def tex_ore(spots: list[int], seed: int):
    img = tex_stone(seed)
    rng = random.Random(seed + 7)
    for _ in range(5):
        cx, cy = rng.randrange(2, 13), rng.randrange(2, 13)
        for dy in range(2):
            for dx in range(2 + rng.randrange(2)):
                img[cy + dy][cx + dx] = spots[(dx + dy) % len(spots)]
        img[cy][cx] = spots[-1]
    return img


def tex_bedrock():
    return noise_fill(51, [12, 1, 2, 6], [5, 3, 1, 2])


def tex_cave():
    img = noise_fill(61, [13, 14], [7, 3])
    return img


def tex_log():
    img = blank()
    rng = random.Random(71)
    for x in range(16):
        base = [1, 2, 3, 2][x % 4] if x not in (0, 15) else 1
        for y in range(16):
            img[y][x] = base if rng.random() > 0.15 else 1
    return img


def tex_leaves():
    rng = random.Random(81)
    img = [[rng.choices([8, 9, 10, 0], [4, 6, 3, 1])[0] for _ in range(16)] for _ in range(16)]
    return img


def tex_planks():
    img = blank(16, 6)
    rng = random.Random(91)
    for y in range(16):
        if y % 4 == 3:
            for x in range(16):
                img[y][x] = 5
        else:
            for x in range(16):
                if rng.random() < 0.18:
                    img[y][x] = 7 if rng.random() < 0.5 else 5
    for band, off in enumerate((3, 11, 6, 14)):
        img[band * 4 + 1][off] = 5
        img[band * 4 + 2][off] = 5
    return img


def tex_glass():
    img = blank()
    for i in range(16):
        img[0][i] = img[15][i] = img[i][0] = img[i][15] = 11
    for i in range(3, 8):
        img[i][i + 2] = 12
        img[i + 1][i + 2] = 12
    img[11][11] = img[12][12] = 12
    return img


def tex_table():
    img = tex_planks()
    for x in range(16):
        img[0][x] = 15 if False else 1
        img[1][x] = 7
        img[2][x] = 7
        img[3][x] = 1
    # tools painted on the side: saw + hammer
    for y in range(6, 12):
        img[y][4] = 14
        img[y][11] = 1
    for x in range(3, 7):
        img[6][x] = 14
    for x in range(9, 14):
        img[6][x] = 14
        img[7][x] = 14
    return img


def tex_furnace():
    img = tex_cobble()
    for y in range(8, 14):
        for x in range(4, 12):
            img[y][x] = 1
    for x in range(5, 11):
        img[12][x] = 15
        img[11][x] = 15 if x % 2 else 1
    for x in range(3, 13):
        img[7][x] = 5
    return img


def tex_torch():
    return art([
        "................",
        "................",
        "......6.........",
        "......56........",
        ".....5545.......",
        ".....4434.......",
        "......33........",
        "......21........",
        "......21........",
        "......21........",
        "......21........",
        "......21........",
        "......21........",
        "......21........",
        "......11........",
        "................",
    ], {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6})


def tex_flower():
    return art([
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "......aa........",
        ".....abba.......",
        "......aa........",
        ".......1........",
        "......21........",
        ".......12.......",
        ".......1........",
        "......2122......",
        ".....21112......",
        "................",
    ], {"a": 10, "b": 11, "1": 1, "2": 2})


def tex_tuft():
    return art([
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "...........3....",
        "..3.......32....",
        "..23..3...2.....",
        "...2.32..21..3..",
        "...21.2..2..32..",
        "..121.21.1.21...",
        ".1.2.121.1121...",
        ".1121.1112.1....",
        "................",
    ], {"1": 13, "2": 14, "3": 3})


# (name, palette, texture fn, solid, hardness frames, min tool tier, drop item)
# Order defines block IDs used by main.c (see assets.h)
BLOCKS = [
    ("AIR", 2, lambda: blank(), 0, 0, 0, "NONE"),
    ("GRASS", 2, tex_grass, 1, 18, 0, "DIRT"),
    ("DIRT", 2, tex_dirt, 1, 16, 0, "DIRT"),
    ("STONE", 3, tex_stone, 1, 40, 1, "COBBLE"),
    ("COBBLE", 3, tex_cobble, 1, 44, 1, "COBBLE"),
    ("LOG", 4, tex_log, 1, 34, 0, "LOG"),
    ("LEAVES", 4, tex_leaves, 1, 8, 0, "APPLE"),
    ("PLANK", 4, tex_planks, 1, 30, 0, "PLANK"),
    ("SAND", 2, tex_sand, 1, 14, 0, "SAND"),
    ("COAL_ORE", 3, lambda: tex_ore([6, 6, 1], 101), 1, 48, 1, "COAL"),
    ("IRON_ORE", 3, lambda: tex_ore([7, 8, 8], 111), 1, 56, 2, "IRON"),
    ("DIAMOND_ORE", 3, lambda: tex_ore([9, 10, 11], 121), 1, 70, 3, "DIAMOND"),
    ("BEDROCK", 3, tex_bedrock, 1, 0, 9, "NONE"),
    ("TORCH", 5, tex_torch, 0, 2, 0, "TORCH"),
    ("GLASS", 4, tex_glass, 1, 10, 0, "GLASS"),
    ("TABLE", 4, tex_table, 1, 30, 0, "TABLE"),
    ("FURNACE", 3, tex_furnace, 1, 44, 1, "FURNACE"),
    ("CAVE", 3, tex_cave, 0, 0, 9, "NONE"),
    ("FLOWER", 2, tex_flower, 0, 2, 0, "NONE"),
    ("TUFT", 2, tex_tuft, 0, 2, 0, "NONE"),
]

ITEMS = ["NONE", "DIRT", "COBBLE", "LOG", "PLANK", "TORCH", "SAND", "GLASS", "TABLE", "FURNACE",
         "COAL", "IRON", "INGOT", "DIAMOND", "STICK", "APPLE", "WPICK", "SPICK", "IPICK", "DPICK", "SWORD"]
ITEM_LABEL = {
    "NONE": "", "DIRT": "DIRT", "COBBLE": "COBBLE", "LOG": "LOG", "PLANK": "PLANKS", "TORCH": "TORCH",
    "SAND": "SAND", "GLASS": "GLASS", "TABLE": "CRAFT TABLE", "FURNACE": "FURNACE", "COAL": "COAL",
    "IRON": "IRON ORE", "INGOT": "IRON INGOT", "DIAMOND": "DIAMOND", "STICK": "STICK", "APPLE": "APPLE",
    "WPICK": "WOOD PICK", "SPICK": "STONE PICK", "IPICK": "IRON PICK", "DPICK": "DIAMOND PICK",
    "SWORD": "STONE SWORD",
}
# item -> block it places (if any)
ITEM_PLACES = {"DIRT": "DIRT", "COBBLE": "COBBLE", "LOG": "LOG", "PLANK": "PLANK", "TORCH": "TORCH",
               "SAND": "SAND", "GLASS": "GLASS", "TABLE": "TABLE", "FURNACE": "FURNACE"}

# ---------------------------------------------------------------------------
# Sprites
# ---------------------------------------------------------------------------
P = {".": 0, "o": 1, "s": 2, "S": 3, "h": 4, "t": 5, "T": 6, "p": 7, "P": 8, "g": 9, "w": 10, "e": 11, "k": 12, "m": 13}

PLAYER_HEAD = [
    "................",
    "....oooooooo....",
    "....ohhhhhho....",
    "....ohhhhhho....",
    "....ossssssos...",
    "....oswesswe....",
    "....ossssssso...",
    "....osSooSso....",
    "....oSssssSo....",
    "....oooooooo....",
    "...otttttttto...",
    "...ottTtttTtto..",
    "...ottTtttTtto..",
    "...ostTtttTtso..",
    "...osotttttoso..",
    "...oo.tttttoo...",
]
LEGS_IDLE = [
    "......ttttt.....",
    ".....oTTTTTo....",
    ".....oppppppo...",
    ".....oppppppo...",
    ".....opppPppo...",
    ".....opppoppo...",
    ".....oppPoPpo...",
    ".....oppPoPpo...",
    ".....oppPoPpo...",
    ".....oppPoPpo...",
    ".....oppPoPpo...",
    ".....oppooppo...",
    ".....ogggogggo..",
    ".....ogggogggo..",
    ".....ooooooooo..",
    "................",
]
LEGS_WALK1 = [
    "......ttttt.....",
    ".....oTTTTTo....",
    ".....oppppppo...",
    ".....oppppppo...",
    "....opppPopppo..",
    "....oppPo.oppo..",
    "...oppPo..oppo..",
    "...oppo....oppo.",
    "..oppo.....oppo.",
    "..oppo......oppo",
    "..oppo......oppo",
    ".ogggo......oggg",
    ".ogggo......oggg",
    ".ooooo......oooo",
    "................",
    "................",
]
LEGS_WALK2 = [
    "......ttttt.....",
    ".....oTTTTTo....",
    ".....oppppppo...",
    ".....oppppppo...",
    ".....oppPpppo...",
    ".....opPoPppo...",
    "......opPoPpo...",
    "......oppoPpo...",
    "......oppoopo...",
    "......oppooppo..",
    "......oppooppo..",
    "......ogggoggo..",
    "......ogggoggo..",
    "......oooooooo..",
    "................",
    "................",
]
HEAD_MINE = [
    "................",
    "....oooooooo....",
    "....ohhhhhho....",
    "....ohhhhhho....",
    "....ossssssos...",
    "....oswesswe....",
    "....ossssssso...",
    "....osSooSso..mm",
    "....oSssssSo.mmm",
    "....oooooooomkm.",
    "...ottttttttsko.",
    "...ottTtttTtsso.",
    "...ottTtttTto...",
    "...ottTtttTto...",
    "...oottttttoo...",
    "....ottttttto...",
]

Z = {".": 0, "o": 1, "s": 2, "S": 3, "t": 4, "T": 5, "p": 6, "P": 7, "e": 8}
ZOMBIE_HEAD = [
    "................",
    "....oooooooo....",
    "....oSSsSSSo....",
    "....osSssSso....",
    "....osssssss....",
    "....oseessee....",
    "....ossssssso...",
    "....osSSSSso....",
    "....oooooooo....",
    "...otttttttooooo",
    "...ottTtttsssss.",
    "...ottTtttsssss.",
    "...ottTtttooooo.",
    "...ottTtttto....",
    "...otttttttto...",
    "....otttttto....",
]
ZLEGS1 = [
    ".....otttttto...",
    ".....oppppppo...",
    ".....oppppppo...",
    ".....opppPppo...",
    ".....opppoppo...",
    ".....oppPoPpo...",
    ".....oppPoPpo...",
    ".....oppPoPpo...",
    ".....oppPoPpo...",
    ".....oppPoPpo...",
    ".....oppooppo...",
    ".....osssossso..",
    ".....osssossso..",
    ".....ooooooooo..",
    "................",
    "................",
]
ZLEGS2 = [
    ".....otttttto...",
    ".....oppppppo...",
    ".....oppppppo...",
    "....opppPopppo..",
    "....oppPo.oppo..",
    "...oppPo..oppo..",
    "...oppo....oppo.",
    "..oppo.....oppo.",
    "..oppo......oppo",
    "..oppo......oppo",
    "..oppo......oppo",
    ".osssso.....osss",
    ".osssso.....osss",
    ".oooooo.....oooo",
    "................",
    "................",
]
SL = {".": 0, "o": 12, "l": 9, "m": 10, "d": 11, "e": 1, "w": 13}
SLIME1 = [
    "................",
    "................",
    "................",
    "................",
    "...oooooooooo...",
    "..olllllllllmo..",
    "..olwlllllllmo..",
    "..ollmmmmmmlmo..",
    "..olmeemmeemmo..",
    "..olmeemmeemmo..",
    "..olmmmmmmmmdo..",
    "..olmmmeemmmdo..",
    "..olmmmmmmmddo..",
    "..odddddddddddo.",
    "...oooooooooooo.",
    "................",
]
SLIME2 = [
    "................",
    "................",
    "................",
    "................",
    "................",
    "................",
    "..oooooooooooo..",
    ".ollllllllllmmo.",
    ".olwllllllllmmo.",
    ".ollmeemmmeemmo.",
    ".olmmeemmmeemmo.",
    ".olmmmmmmmmmmdo.",
    ".olmmmmeemmmmdo.",
    ".odddddddddddddo",
    "..ooooooooooooo.",
    "................",
]


def crack(stage: int) -> list[list[int]]:
    rng = random.Random(500)
    img = blank()
    paths = [(8, 8, 1, 1), (8, 8, -1, 1), (8, 8, 1, -1), (8, 8, -1, -1), (7, 8, 0, 1), (8, 7, 1, 0)]
    length = 3 + stage * 2
    for i, (x, y, dx, dy) in enumerate(paths[: 2 + stage]):
        for _ in range(length):
            if 0 <= x < 16 and 0 <= y < 16:
                img[y][x] = 6 if (x + y) % 3 else 1
            x += dx if rng.random() < 0.8 else 0
            y += dy if rng.random() < 0.8 else 0
    return img


def reticle() -> list[list[int]]:
    img = blank()
    for i in range(16):
        for j in (0, 15):
            img[j][i] = img[i][j] = 1
        for j in (1, 14):
            if 1 <= i <= 14:
                img[j][i] = img[i][j] = 2
    for x in range(5, 11):  # open the sides for a bracket look
        for j in (0, 1, 14, 15):
            img[j][x] = 0
            img[x][j] = 0
    return img


def selector() -> list[list[int]]:
    img = blank()
    for i in range(16):
        for j in (0, 15):
            img[j][i] = img[i][j] = 4
    return img


IT = {".": 0, "o": 1, "s": 2, "S": 3, "c": 4, "i": 5, "I": 6, "w": 7, "d": 8, "D": 9, "h": 10, "k": 11,
      "r": 12, "R": 13, "g": 14}
ITEM_ART = {
    "COAL": [
        "................", "................", "................", "......oooo......",
        ".....occcco.....", "....occcccco....", "...occckccco....", "...occccccccco..",
        "...occcccckco...", "....occcccco....", "....occcco......", ".....oooo.......",
        "................", "................", "................", "................"],
    "IRON": [
        "................", "................", "................", ".....ooooo......",
        "....oiiiIIo.....", "...oiiIiiiIo....", "...oiIIiiiIIo...", "...oiiiiIiiio...",
        "....oIiiiiIo....", "....oiiIIiio....", ".....oooiio.....", "........oo......",
        "................", "................", "................", "................"],
    "INGOT": [
        "................", "................", "................", "................",
        "................", "....oooooooo....", "...owwwwwwwwo...", "..owwiiiiiiwwo..",
        "..oiiiiiiiiiIo..", "..oIIIIIIIIIIo..", "...oooooooooo...", "................",
        "................", "................", "................", "................"],
    "DIAMOND": [
        "................", "................", ".....oooooo.....", "....owwddddo....",
        "...owdddddDDo...", "..owddddddDDDo..", "..odddddddDDDo..", "...oddddDDDDo...",
        "....oddDDDDo....", ".....odDDDo.....", "......oDDo......", ".......oo.......",
        "................", "................", "................", "................"],
    "STICK": [
        "................", "................", "............oo..", "...........oso..",
        "..........osSo..", ".........osSo...", "........osSo....", ".......osSo.....",
        "......osSo......", ".....osSo.......", "....osSo........", "...osSo.........",
        "...oso..........", "....o...........", "................", "................"],
    "APPLE": [
        "................", "........o.......", ".......os.gg....", "......oos.ggg...",
        ".....orrorro....", "....orrrrrrRo...", "...orwrrrrrrRo..", "...orwrrrrrrRo..",
        "...orrrrrrrrRo..", "...orrrrrrrRRo..", "....orrrrrRRo...", ".....oRRoRRo....",
        "......oo.oo.....", "................", "................", "................"],
    "SWORD": [
        "................", "............ooo.", "...........okko.", "..........okkko.",
        ".........okkko..", "........okkko...", ".......okkko....", "..oo..okkko.....",
        "..oso.okko......", "...oSokko.......", "....oSSo........", "...osoSso.......",
        "..oso..oo.......", ".oso............", ".oo.............", "................"],
}


def pick(head: int) -> list[str]:
    hd = {10: "h", 11: "k", 6: "I", 8: "d"}[head]
    return [
        "................",
        "....ooooooo.....",
        "...oHHHHHHHo....".replace("H", hd),
        "..oHHoooooHHo...".replace("H", hd),
        "..oHo..osoHHo...".replace("H", hd),
        "..oo..osSooHo...".replace("H", hd),
        "......oSSo.oo...",
        ".....osSo.......",
        "....osSo........",
        "...osSo.........",
        "..osSo..........",
        ".osSo...........",
        ".oSo............",
        "..o.............",
        "................",
        "................",
    ]


ITEM_ART["WPICK"] = pick(10)
ITEM_ART["SPICK"] = pick(11)
ITEM_ART["IPICK"] = pick(6)
ITEM_ART["DPICK"] = pick(8)

# ---------------------------------------------------------------------------
# HUD 2bpp tiles
# ---------------------------------------------------------------------------

def font_tile(ch: str, panel: bool) -> list[list[int]]:
    pat = FONT_5X7.get(ch, FONT_5X7[" "])
    img = [[3 if panel else 0] * 8 for _ in range(8)]
    for y, row in enumerate(pat):
        for x, c in enumerate(row):
            if c == "#":
                if y + 1 < 8 and x + 2 < 8 and img[y + 1][x + 2] != 1:
                    img[y + 1][x + 2] = 2
    for y, row in enumerate(pat):
        for x, c in enumerate(row):
            if c == "#":
                img[y][x + 1] = 1
    return img


def heart(full: bool) -> list[list[int]]:
    rows = [
        "........",
        ".oo.oo..",
        "oRRoRRo.",
        "oRrrrro.",
        "orrrrro.",
        ".orrro..",
        "..oro...",
        "...o....",
    ]
    m = {".": 3, "o": 2, "R": 1 if full else 2, "r": 1 if full else 3}
    return [[m[c] for c in r] for r in rows]


def solid(v: int) -> list[list[int]]:
    return [[v] * 8 for _ in range(8)]


def border(kind: str) -> list[list[int]]:
    img = solid(3)
    if "T" in kind:
        img[0] = [1] * 8
        img[1] = [2] * 8
    if "B" in kind:
        img[7] = [1] * 8
        img[6] = [2] * 8
    for r in range(8):
        if "L" in kind:
            img[r][0] = 1
            img[r][1] = 2 if img[r][1] == 3 else img[r][1]
        if "R" in kind:
            img[r][7] = 1
            img[r][6] = 2 if img[r][6] == 3 else img[r][6]
    return img


def logo_brick(top: bool) -> list[list[int]]:
    img = solid(2)
    for x in range(8):
        img[7][x] = 3
    for y in range(8):
        img[y][7] = 3
    if top:
        for y in range(3):
            for x in range(7):
                img[y][x] = 1
        img[3][1] = img[3][4] = 1
    return img


def stone_brick() -> list[list[int]]:
    img = solid(1)
    for x in range(8):
        img[7][x] = 3
    for y in range(8):
        img[y][7] = 3
    img[2][2] = img[4][5] = img[5][1] = 2
    return img


HUD_SPECIAL = {
    "HEART_FULL": 160,
    "HEART_EMPTY": 161,
    "PANEL": 162,
    "B_TL": 163, "B_T": 164, "B_TR": 165, "B_L": 166, "B_R": 167, "B_BL": 168, "B_B": 169, "B_BR": 170,
    "STRIP": 171,
    "LOGO_TOP": 172, "LOGO_DIRT": 173, "LOGO_STONE": 174,
}


def build_hud() -> bytes:
    tiles = [enc2(solid(0))] * 176
    for code in range(32, 96):
        ch = chr(code)
        tiles[code] = enc2(font_tile(ch, panel=False))
        tiles[code + 64] = enc2(font_tile(ch, panel=True))
    tiles[160] = enc2(heart(True))
    tiles[161] = enc2(heart(False))
    tiles[162] = enc2(solid(3))
    for name, kind in (("B_TL", "TL"), ("B_T", "T"), ("B_TR", "TR"), ("B_L", "L"), ("B_R", "R"),
                       ("B_BL", "BL"), ("B_B", "B"), ("B_BR", "BR")):
        tiles[HUD_SPECIAL[name]] = enc2(border(kind))
    tiles[171] = enc2(solid(3))
    tiles[172] = enc2(logo_brick(True))
    tiles[173] = enc2(logo_brick(False))
    tiles[174] = enc2(stone_brick())
    return b"".join(tiles)


# ---------------------------------------------------------------------------
# BG2 parallax (mountains + clouds)
# ---------------------------------------------------------------------------

def build_far() -> tuple[bytes, bytes]:
    W = H = 256
    img = [[0] * W for _ in range(H)]
    for x in range(W):
        far = 120 + int(22 * math.sin(x * 2 * math.pi / 256 * 2) + 12 * math.sin(x * 2 * math.pi / 256 * 5 + 1.3))
        far = far // 2 * 2
        near = 160 + int(10 * math.sin(x * 2 * math.pi / 256 * 3 + 0.4) + 6 * math.sin(x * 2 * math.pi / 256 * 7))
        near = near // 2 * 2
        for y in range(far, H):
            img[y][x] = 2 if y < far + 3 else 1
        for y in range(far, min(far + 6, H)):
            if far < 112:
                img[y][x] = 3
        for y in range(near, H):
            img[y][x] = 5 if y < near + 2 else 4
    # clouds
    for cx, cy, w in ((20, 40, 40), (120, 24, 56), (196, 52, 36)):
        for y in range(cy, cy + 14):
            for x in range(cx, cx + w):
                dx = (x - cx - w / 2) / (w / 2)
                dy = (y - cy - 7) / 7
                if dx * dx + dy * dy * 1.6 < 1.0:
                    img[y][x % W] = 7 if y > cy + 9 else 6
    tiles: list[bytes] = [enc4(solid(0))]
    index: dict[bytes, int] = {tiles[0]: 0}
    mp = bytearray()
    for ty in range(32):
        for tx in range(32):
            sub = [row[tx * 8:tx * 8 + 8] for row in img[ty * 8:ty * 8 + 8]]
            data = enc4(sub)
            if data not in index:
                index[data] = len(tiles)
                tiles.append(data)
            mp += struct.pack("<H", index[data] | (6 << 10))
    assert len(tiles) <= 256, len(tiles)
    return b"".join(tiles), bytes(mp)


# ---------------------------------------------------------------------------
# Audio: synthesise short WAV effects and convert to BRR with snesbrr
# ---------------------------------------------------------------------------

SFX_RATE = 8000  # played back with PVSnesLib pitch 4 (= 8 kHz); short = fast SPC upload


def write_wav(path: Path, samples: list[float], rate: int = SFX_RATE) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, s)) * 30000)) for s in samples))


def sfx_samples(kind: str, rate: int = SFX_RATE) -> list[float]:
    rng = random.Random(kind)
    out: list[float] = []
    if kind == "dig":
        n = int(rate * 0.05)
        last = 0.0
        for i in range(n):
            env = (1 - i / n) ** 2
            last = last * 0.55 + rng.uniform(-1, 1) * 0.45
            out.append(last * env)
    elif kind == "break":
        n = int(rate * 0.10)
        for i in range(n):
            env = (1 - i / n) ** 1.5
            out.append((rng.uniform(-1, 1) * 0.8 + 0.3 * math.sin(i * 0.09)) * env)
    elif kind == "place":
        n = int(rate * 0.06)
        for i in range(n):
            env = (1 - i / n) ** 3
            out.append((math.sin(2 * math.pi * 110 * i / rate) * 0.7 + rng.uniform(-1, 1) * 0.3) * env)
    elif kind == "jump":
        n = int(rate * 0.07)
        for i in range(n):
            f = 300 + 500 * i / n
            out.append(math.copysign(0.5, math.sin(2 * math.pi * f * i / rate)) * (1 - i / n))
    elif kind == "craft":
        n = int(rate * 0.14)
        for i in range(n):
            f = 880 if i < n // 2 else 1320
            out.append(math.sin(2 * math.pi * f * i / rate) * 0.6 * (1 - (i % (n // 2)) / (n // 2)))
    elif kind == "hurt":
        n = int(rate * 0.09)
        for i in range(n):
            f = 220 - 120 * i / n
            out.append((math.copysign(0.6, math.sin(2 * math.pi * f * i / rate)) + rng.uniform(-.2, .2)) * (1 - i / n))
    # BRR blocks are 16 samples
    while len(out) % 16:
        out.append(0.0)
    return out


SFX = ["dig", "break", "place", "jump", "craft", "hurt"]
IT_RATE = 16000  # spcEffect pitch 4 = 16 kHz


def write_it(path: Path, samples: list[tuple[str, list[float]]]) -> None:
    """Minimal Impulse Tracker module (sample mode, 1 empty pattern) for snesmod's smconv.

    Effects live as resident samples in SPC RAM, so spcEffect() is a cheap command
    instead of streaming BRR data on every play.
    """
    n = len(samples)
    ordn, insn, smpn, patn = 2, 0, n, 1
    hdr = bytearray(0xC0)
    hdr[0:4] = b"IMPM"
    hdr[4:4 + 12] = b"BLOCKCRAFT93"
    struct.pack_into("<8H", hdr, 0x20, ordn, insn, smpn, patn, 0x0214, 0x0200, 0x0009, 0)
    struct.pack_into("<6B", hdr, 0x30, 128, 48, 6, 125, 128, 0)
    for c in range(64):
        hdr[0x40 + c] = 32 if c < 8 else 160
        hdr[0x80 + c] = 64
    orders = bytes([0, 255])
    table_len = 4 * (insn + smpn + patn)
    off = 0xC0 + ordn + table_len
    smp_offs = [off + 80 * i for i in range(n)]
    pat_off = off + 80 * n
    pattern = struct.pack("<HH4x", 64, 64) + bytes(64)  # 64 empty rows
    data_off = pat_off + len(pattern)
    shdrs = bytearray()
    pcm = bytearray()
    for name, smp in samples:
        ptr = data_off + len(pcm)
        h = bytearray(80)
        h[0:4] = b"IMPS"
        h[4:4 + len(name)] = name.encode()[:12]
        h[0x11] = 64      # global vol
        h[0x12] = 0x03    # sample present + 16-bit
        h[0x13] = 64      # default vol
        h[0x14:0x14 + len(name)] = name.encode()[:25]
        h[0x2E] = 0x01    # signed samples
        h[0x2F] = 32      # default pan
        struct.pack_into("<I", h, 0x30, len(smp))
        struct.pack_into("<I", h, 0x3C, IT_RATE)
        struct.pack_into("<I", h, 0x48, ptr)
        shdrs += h
        for s in smp:
            pcm += struct.pack("<h", int(max(-1, min(1, s)) * 30000))
    out = hdr + orders + b"".join(struct.pack("<I", o) for o in smp_offs) + struct.pack("<I", pat_off)
    out += shdrs + pattern + pcm
    path.write_bytes(bytes(out))


def build_sfx(tmp: Path) -> None:
    write_it(SRC / "sfx.it", [(k, sfx_samples(k, IT_RATE)) for k in SFX])
    for stale in SRC.glob("sfx_*.brr"):
        stale.unlink()


def build_sfx_brr(tmp: Path) -> None:
    home = os.environ.get("PVSNESLIB_HOME", str(Path.home() / ".local/share/pvsneslib"))
    tool = Path(home) / "devkitsnes" / "tools" / "snesbrr"
    for kind in SFX:
        wav = tmp / f"sfx_{kind}.wav"
        write_wav(wav, sfx_samples(kind))
        out = SRC / f"sfx_{kind}.brr"
        subprocess.run([str(tool), "-e", str(wav), str(out)], check=True, capture_output=True)
        wav.unlink()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    SRC.mkdir(parents=True, exist_ok=True)
    # BG1 blocks
    sheet = [enc4([[0] * 8 for _ in range(8)])] * 128
    for k, (name, pal, fn, *_rest) in enumerate(BLOCKS):
        place16(sheet, cell_base(k), fn())
    (SRC / "blocks.pic").write_bytes(b"".join(sheet))

    # Sprites
    spr = [enc4([[0] * 8 for _ in range(8)])] * 256
    cells: dict[str, int] = {}

    def put(name: str, img: list[list[int]]) -> None:
        c = len(cells)
        cells[name] = c
        place16(spr, cell_base(c), img)

    put("P_HEAD", art(PLAYER_HEAD, P))
    put("P_LEGS0", art(LEGS_IDLE, P))
    put("P_LEGS1", art(LEGS_WALK1, P))
    put("P_LEGS2", art(LEGS_WALK2, P))
    put("P_MINE", art(HEAD_MINE, P))
    put("Z_HEAD", art(ZOMBIE_HEAD, Z))
    put("Z_LEGS1", art(ZLEGS1, Z))
    put("Z_LEGS2", art(ZLEGS2, Z))
    put("SLIME1", art(SLIME1, SL))
    put("SLIME2", art(SLIME2, SL))
    for s in range(4):
        put(f"CRACK{s}", crack(s))
    put("RETICLE", reticle())
    put("SELECT", selector())
    empty = [[5] * 16 for _ in range(16)]
    for i in range(16):
        empty[0][i] = empty[15][i] = empty[i][0] = empty[i][15] = 1
    put("EMPTY", empty)
    block_by_name = {b[0]: b for b in BLOCKS}
    item_pal: list[int] = [0]
    for it in ITEMS[1:]:
        if it in ITEM_PLACES:
            b = block_by_name[ITEM_PLACES[it]]
            img = b[2]()
            img = [[15 if v == 0 else v for v in row] for row in img]
            put("I_" + it, img)
            item_pal.append(b[1] + 1)  # block BG pal 2..5 -> sprite pal 3..6
        else:
            img = art(ITEM_ART[it], IT)
            img = [[15 if v == 0 else v for v in row] for row in img]
            put("I_" + it, img)
            item_pal.append(7)
    assert len(cells) <= 64
    (SRC / "sprites.pic").write_bytes(b"".join(spr))

    # HUD, parallax, palettes
    (SRC / "hud.pic").write_bytes(build_hud())
    far_tiles, far_map = build_far()
    (SRC / "far.pic").write_bytes(far_tiles)
    (SRC / "far.map").write_bytes(far_map)
    for ph in PHASES:
        (SRC / f"pal_{ph}.pal").write_bytes(build_cgram(ph))

    build_sfx(Path(os.environ.get("TMPDIR", "/tmp")))

    # Header
    L: list[str] = ["/* AUTO-GENERATED by tools/gen_assets.py - do not edit */", "#ifndef ASSETS_H", "#define ASSETS_H", ""]
    for k, b in enumerate(BLOCKS):
        L.append(f"#define B_{b[0]} {k}")
    L.append(f"#define NUM_BLOCKS {len(BLOCKS)}")
    L.append("")
    for i, it in enumerate(ITEMS):
        L.append(f"#define I_{it} {i}")
    L.append(f"#define NUM_ITEMS {len(ITEMS)}")
    L.append("")
    for name, c in cells.items():
        L.append(f"#define CELL_{name} {cell_base(c)}")
    L.append("")
    for name, idx in HUD_SPECIAL.items():
        L.append(f"#define HUD_{name} {idx}")
    L.append("")
    for i, kind in enumerate(SFX):
        L.append(f"#define SFX_{kind.upper()} {i}")
    L.append(f"#define NUM_SFX {len(SFX)}")
    L.append("")
    L.append("/* per-block tables */")
    L.append("static const u16 block_tile[NUM_BLOCKS] = {" + ", ".join(
        f"{cell_base(k) | (b[1] << 10)}" for k, b in enumerate(BLOCKS)) + "};")
    L.append("static const u8 block_solid[NUM_BLOCKS] = {" + ", ".join(str(b[3]) for b in BLOCKS) + "};")
    L.append("static const u8 block_hard[NUM_BLOCKS] = {" + ", ".join(str(b[4]) for b in BLOCKS) + "};")
    L.append("static const u8 block_tier[NUM_BLOCKS] = {" + ", ".join(str(b[5]) for b in BLOCKS) + "};")
    L.append("static const u8 block_drop[NUM_BLOCKS] = {" + ", ".join(f"I_{b[6]}" for b in BLOCKS) + "};")
    L.append("static const u8 item_places[NUM_ITEMS] = {" + ", ".join(
        f"B_{ITEM_PLACES[it]}" if it in ITEM_PLACES else "0" for it in ITEMS) + "};")
    L.append("static const u16 item_cell[NUM_ITEMS] = {0, " + ", ".join(
        f"CELL_I_{it}" for it in ITEMS[1:]) + "};")
    L.append("static const u8 item_pal[NUM_ITEMS] = {" + ", ".join(str(p) for p in item_pal) + "};")
    L.append("static char * const item_name[NUM_ITEMS] = {" + ", ".join(
        f'"{ITEM_LABEL[it]}"' for it in ITEMS) + "};")
    L.append("")
    L.append("#endif")
    (SRC / "assets.h").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"Generated assets: {len(BLOCKS)} blocks, {len(cells)} sprite cells, {len(far_tiles)//32} far tiles, {len(SFX)} sfx")


if __name__ == "__main__":
    main()
