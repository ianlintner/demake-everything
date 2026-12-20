"""Pure-stdlib material ramps and hardware palette presets (ART-FORGE ticket 1)."""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import AbstractSet

RGB = tuple[int, int, int]


@dataclass(frozen=True)
class MaterialRamp:
    """A darkest-to-brightest colour ramp for one authored material."""

    name: str
    colors: tuple[RGB, ...]
    emissive: bool = False

    def __post_init__(self) -> None:
        if not self.colors:
            raise ValueError(f"MaterialRamp {self.name!r} needs at least one colour")


DEFAULT_MATERIALS: dict[str, MaterialRamp] = {
    "brick": MaterialRamp("brick", (
        (48, 22, 34), (82, 36, 46), (126, 56, 54),
        (170, 82, 62), (210, 118, 80), (240, 166, 114))),
    "sand": MaterialRamp("sand", (
        (66, 46, 54), (104, 74, 66), (146, 108, 82),
        (188, 146, 102), (222, 186, 130), (248, 224, 174))),
    "stone": MaterialRamp("stone", (
        (34, 36, 54), (58, 62, 82), (88, 94, 114),
        (124, 132, 150), (164, 174, 188), (212, 222, 232))),
    "trim": MaterialRamp("trim", (
        (42, 46, 68), (70, 78, 102), (104, 114, 138),
        (144, 156, 178), (186, 198, 214), (228, 236, 244))),
    "steel": MaterialRamp("steel", (
        (28, 34, 52), (48, 60, 84), (74, 92, 120),
        (108, 130, 158), (154, 178, 202), (210, 228, 242))),
    "leaf": MaterialRamp("leaf", (
        (18, 44, 42), (28, 74, 52), (44, 112, 62),
        (72, 154, 76), (118, 194, 94), (176, 226, 126))),
    "water": MaterialRamp("water", (
        (24, 46, 84), (34, 74, 124), (48, 110, 166),
        (74, 150, 204), (118, 192, 232), (182, 232, 248))),
    "glass": MaterialRamp("glass", (
        (46, 78, 112), (70, 114, 152), (104, 156, 192),
        (146, 198, 224), (192, 230, 244), (236, 250, 255))),
    "window": MaterialRamp("window", (
        (196, 120, 44), (226, 156, 54), (244, 190, 72),
        (252, 218, 112), (255, 238, 160), (255, 252, 214)), emissive=True),
    "ground": MaterialRamp("ground", (
        (56, 30, 40), (88, 44, 48), (124, 62, 54),
        (158, 84, 64), (190, 112, 82), (218, 144, 108))),
    "wood": MaterialRamp("wood", (
        (46, 28, 30), (76, 46, 38), (112, 68, 48),
        (148, 94, 60), (184, 124, 78), (218, 162, 106))),
    "copper": MaterialRamp("copper", (
        (34, 52, 56), (48, 84, 82), (68, 122, 112),
        (102, 162, 138), (148, 198, 168), (198, 230, 202))),
}


@dataclass(frozen=True)
class PaletteSpec:
    """A fixed hardware palette; index order is device order."""

    name: str
    colors: tuple[RGB, ...]
    transparent_index: int | None = 0
    max_on_screen: int | None = None


DMG_PALETTE = PaletteSpec(
    name="gb-dmg",
    colors=((155, 188, 15), (139, 172, 15), (48, 98, 48), (15, 56, 15)),
    transparent_index=None,
    max_on_screen=4,
)

GBC_PALETTE = PaletteSpec(
    name="gb-cgb",
    colors=(
        (20, 24, 38), (92, 50, 56), (170, 82, 62), (234, 164, 114),
        (20, 24, 38), (58, 66, 92), (124, 132, 150), (224, 234, 244),
        (20, 24, 38), (30, 82, 56), (68, 146, 76), (144, 206, 108),
        (20, 24, 38), (48, 110, 166), (196, 120, 44), (252, 214, 98),
    ),
    transparent_index=0,
    max_on_screen=16,
)

SNES_COMPOUND_16 = PaletteSpec(
    name="snes-4bpp",
    colors=(
        (0, 0, 0), (20, 24, 38), (52, 34, 48), (92, 50, 56),
        (142, 74, 66), (194, 110, 82), (234, 164, 114), (58, 66, 92),
        (104, 116, 142), (164, 176, 196), (224, 234, 244), (30, 82, 56),
        (68, 146, 76), (144, 206, 108), (56, 124, 180), (252, 214, 98),
    ),
    transparent_index=0,
    max_on_screen=16,
)

DOS_CGA4_PALETTE = PaletteSpec(
    name="cga4",
    colors=((0, 0, 0), (85, 255, 255), (255, 85, 255), (255, 255, 255)),
    transparent_index=None,
    max_on_screen=4,
)

DOS_EGA16_PALETTE = PaletteSpec(
    name="ega16",
    colors=(
        (0, 0, 0), (0, 0, 170), (0, 170, 0), (0, 170, 170),
        (170, 0, 0), (170, 0, 170), (170, 85, 0), (170, 170, 170),
        (85, 85, 85), (85, 85, 255), (85, 255, 85), (85, 255, 255),
        (255, 85, 85), (255, 85, 255), (255, 255, 85), (255, 255, 255),
    ),
    transparent_index=None,
    max_on_screen=16,
)

_HEX6 = re.compile(r"[0-9a-fA-F]{6}\Z")


def hex_to_rgb(value: str) -> RGB:
    text = value[1:] if value.startswith("#") else value
    if not _HEX6.fullmatch(text):
        raise ValueError(f"bad hex colour: {value!r}")
    return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


def rgb_to_bgr555(rgb: RGB) -> int:
    r, g, b = (max(0, min(255, int(c))) for c in rgb)
    return ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)


def quantize_rgb_to_palette(
    rgb: RGB,
    palette: PaletteSpec | Sequence[RGB],
    start_idx: int = 0,
) -> int:
    colors = palette.colors if isinstance(palette, PaletteSpec) else palette
    if start_idx < 0 or start_idx >= len(colors):
        raise ValueError(f"start_idx {start_idx} outside palette of {len(colors)} colours")
    best_idx, best = start_idx, None
    for idx in range(start_idx, len(colors)):
        pr, pg, pb = colors[idx]
        distance = (rgb[0] - pr) ** 2 + (rgb[1] - pg) ** 2 + (rgb[2] - pb) ** 2
        if best is None or distance < best:
            best, best_idx = distance, idx
    return best_idx


def apply_palette_tint(
    colors: Sequence[RGB],
    tint: tuple[float, float, float],
    emissive_indices: AbstractSet[int] = frozenset(),
) -> list[RGB]:
    return [
        color if i in emissive_indices else tuple(
            max(0, min(255, round(c * f))) for c, f in zip(color, tint)
        )
        for i, color in enumerate(colors)
    ]
