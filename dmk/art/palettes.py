"""Pure-stdlib material ramps and hardware palette presets (ART-FORGE ticket 1)."""
from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import AbstractSet, Literal

RGB = tuple[int, int, int]
RGBA = tuple[int, int, int, int]
Oklab = tuple[float, float, float]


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


def _srgb_to_linear(channel: float) -> float:
    c = max(0.0, min(255.0, float(channel))) / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _cbrt(value: float) -> float:
    return math.copysign(abs(value) ** (1.0 / 3.0), value)


@lru_cache(maxsize=16384)
def rgb_to_oklab(rgb: tuple[float, float, float]) -> Oklab:
    """Convert an sRGB triple (0..255) to perceptual Oklab (L, a, b)."""
    r = _srgb_to_linear(rgb[0])
    g = _srgb_to_linear(rgb[1])
    b = _srgb_to_linear(rgb[2])
    l_ = _cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m_ = _cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s_ = _cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    light = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    b_ch = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return (light, a, b_ch)


def oklab_distance_sq(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    """Squared perceptual Euclidean distance between two sRGB triples in Oklab."""
    la, aa, ba = rgb_to_oklab(a)
    lb, ab, bb = rgb_to_oklab(b)
    return (la - lb) ** 2 + (aa - ab) ** 2 + (ba - bb) ** 2


def quantize_rgb_to_palette(
    rgb: RGB,
    palette: PaletteSpec | Sequence[RGB],
    start_idx: int = 0,
    *,
    metric: Literal["oklab", "rgb"] = "oklab",
) -> int:
    """Return the index of the nearest palette colour using Oklab (default) or Euclidean RGB."""
    colors = palette.colors if isinstance(palette, PaletteSpec) else palette
    if start_idx < 0 or start_idx >= len(colors):
        raise ValueError(f"start_idx {start_idx} outside palette of {len(colors)} colours")
    if metric not in ("oklab", "rgb"):
        raise ValueError(f"unknown quantization metric: {metric!r}")
    best_idx, best = start_idx, None
    if metric == "oklab":
        la, aa, ba = rgb_to_oklab(rgb)
        for idx in range(start_idx, len(colors)):
            lb, ab, bb = rgb_to_oklab(colors[idx])
            distance = (la - lb) ** 2 + (aa - ab) ** 2 + (ba - bb) ** 2
            if best is None or distance < best:
                best, best_idx = distance, idx
    else:
        for idx in range(start_idx, len(colors)):
            pr, pg, pb = colors[idx]
            distance = (rgb[0] - pr) ** 2 + (rgb[1] - pg) ** 2 + (rgb[2] - pb) ** 2
            if best is None or distance < best:
                best, best_idx = distance, idx
    return best_idx


def _luma(rgb: RGB) -> float:
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def propose_material_ramps(
    grid: Sequence[Sequence[RGB | RGBA]],
    *,
    alpha_threshold: int = 128,
    max_colors: int = 255 * 15,
    max_chain: int = 15,
) -> list[MaterialRamp]:
    """Propose dark-to-light shade ramps from 4-neighbor adjacency and Oklab hue/lightness.

    Adapted from DeadInternetStudios/wet-pixels (ramps.py) in pure stdlib.
    Accepts any 2D RGB or RGBA pixel grid.
    """
    colors_set: set[RGB] = set()
    counts: Counter[tuple[RGB, RGB]] = Counter()
    height = len(grid)
    width = len(grid[0]) if height else 0

    for y in range(height):
        row = grid[y]
        if len(row) != width:
            raise ValueError(f"ragged pixel grid at row {y}")
        for x, px in enumerate(row):
            if len(px) == 4 and px[3] < alpha_threshold:
                continue
            rgb: RGB = (int(px[0]), int(px[1]), int(px[2]))
            colors_set.add(rgb)
            if len(colors_set) > max_colors:
                raise ValueError(f"palette exceeds {max_colors} unique colors")
            for nx, ny in ((x - 1, y), (x, y - 1)):
                if nx < 0 or ny < 0:
                    continue
                other_px = grid[ny][nx]
                if len(other_px) == 4 and other_px[3] < alpha_threshold:
                    continue
                other: RGB = (int(other_px[0]), int(other_px[1]), int(other_px[2]))
                if other != rgb:
                    counts[(rgb, other)] += 1
                    counts[(other, rgb)] += 1

    ordered = sorted(colors_set, key=lambda c: (_luma(c), c))
    lab_hue: dict[RGB, tuple[float, float | None]] = {}
    for c in ordered:
        light, a, b = rgb_to_oklab(c)
        hue = math.atan2(b, a) if math.hypot(a, b) > 1e-6 else None
        lab_hue[c] = (light, hue)

    links: dict[RGB, RGB] = {}
    for i, rgb in enumerate(ordered):
        light, hue = lab_hue[rgb]
        best = -math.inf
        for other in ordered[i + 1 :]:
            if _luma(other) == _luma(rgb):
                continue
            value, angle = lab_hue[other]
            delta = value - light
            dh = (
                abs((hue - angle + math.pi) % (2.0 * math.pi) - math.pi)
                if hue is not None and angle is not None
                else 0.0
            )
            if delta < 0.02 or dh > 1.2:
                continue
            score = counts[(rgb, other)] / (1.0 + 8.0 * delta) - 60.0 * max(0.0, delta - 0.16) - 2.0 * dh
            if score > best:
                best = score
                links[rgb] = other

    targets = set(links.values())
    ramps: list[MaterialRamp] = []
    for first in ordered:
        if first not in links or first in targets:
            continue
        cur: RGB = first
        while cur in links:
            chain = [cur]
            while chain[-1] in links and len(chain) < max_chain:
                chain.append(links[chain[-1]])
            ramps.append(MaterialRamp(name=f"ramp-{len(ramps) + 1}", colors=tuple(chain)))
            cur = chain[-1]
    return ramps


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
