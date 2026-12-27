"""Retro asset budgets, demo materials and colour/texture accounting (stdlib only)."""

import math
from dataclasses import dataclass
from typing import Literal

RGB = tuple[int, int, int]
Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]
RGBA8 = tuple[int, int, int, int]

def snap_rgb555_channel(c: int) -> int:
    b5 = max(0, min(255, int(c))) >> 3
    return (b5 << 3) | (b5 >> 2)

def snap_rgb555(rgb: RGB) -> RGB:
    return tuple(snap_rgb555_channel(c) for c in rgb)  # type: ignore[return-value]

@dataclass(frozen=True)
class RetroMeshPreset:
    name: Literal["ps1", "n64", "dkc"]
    max_tris: int
    min_tris_hint: int
    tex_size: int
    allowed_tex_sizes: tuple[int, ...]
    max_colors: int
    max_tex_bytes: int
    hard_max_tex_bytes: int | None
    tex_bpp: int
    vertex_snap_bits: int
    filter_mode: Literal["nearest", "n64_3point"]
    affine_uv: bool
    bake_vertex_colors: bool
    color_depth_bits: int = 5
    dkc_angles: int = 0
    dkc_frame_size: int = 0

# Geometry, palette and texture limits follow the field order above.
PS1_PRESET = RetroMeshPreset("ps1", 800, 150, 64, (32, 64, 128), 256, 16384, None,
                             8, 8, "nearest", affine_uv=True, bake_vertex_colors=True)
N64_PRESET = RetroMeshPreset("n64", 1200, 300, 64, (16, 32, 64), 16, 4096, 4096,
                             4, 10, "n64_3point", affine_uv=False, bake_vertex_colors=True)
DKC_PRESET = RetroMeshPreset("dkc", 1200, 150, 64, (32, 64, 128), 16, 32768, None,
                             4, 10, "nearest", False, True, dkc_angles=8, dkc_frame_size=64)
PRESETS: dict[str, RetroMeshPreset] = {p.name: p for p in (PS1_PRESET, N64_PRESET, DKC_PRESET)}

def get_preset(name: str) -> RetroMeshPreset:
    if name not in PRESETS:
        raise ValueError(f"Unknown retro mesh preset: {name!r}")
    return PRESETS[name]

def compute_texture_bytes(width: int, height: int, color_count: int) -> tuple[int, int]:
    """Return (bpp, total texture bytes incl. a full hardware CLUT bank)."""
    if width <= 0 or height <= 0 or color_count < 1:
        raise ValueError("width and height must be positive and color_count >= 1")
    bpp = 4 if color_count <= 16 else (8 if color_count <= 256 else 16)
    clut_slots = 16 if bpp == 4 else (256 if bpp == 8 else 0)
    pixel_bytes = (width * height * bpp + 7) // 8
    return bpp, pixel_bytes + clut_slots * 2

# Import ceilings are independent of the smaller *baked* console budgets.
# Bound the number of Python records as well as the stored byte counts.
MAX_VERTICES, MAX_TRIANGLES = 131_072, 262_144
MAX_FILE, MAX_JSON = 32 << 20, 4 << 20
MAX_LIBRARIES, MAX_MTL, MAX_OBJ = 16, 256 << 10, 8 << 20
MAX_LINES, MAX_LINE = 300_000, 65_536

def check_image_size(width: int, height: int, channels: int = 3) -> None:
    if not (0 < width * channels <= 4096 and 0 < height <= 4096 and width * height <= 1_048_576):
        raise ValueError("mesh texture exceeds row or pixel budget")

# Material recipes are pure RGB samplers; mesh construction stays in io.py.
def plank_pixel(x: int, y: int) -> RGB:
    if min(x, y, 63 - x, 63 - y) < 6:
        dx, dy = min(x, 63 - x) - 3, min(y, 63 - y) - 3
        return (188, 184, 170) if dx*dx + dy*dy <= 5 else (44, 42, 40)
    if (y - 6) % 16 < 2:
        return 28, 20, 12
    grain = int(11 * math.sin(y * .31 + x * .09) + 6 * math.sin(y * .93 + x * .21))
    fleck = int(4 * math.sin(x * 1.7 + y * .53))
    return 126 + grain + fleck, 88 + grain // 2 + fleck // 2, 48 + grain // 3 + fleck // 3

def stone_pixel(x: int, y: int) -> RGB:
    if 12 <= y <= 19 and x in (17, 18, 19, 44, 45, 46):
        return 244, 168, 60
    if abs(abs(x - 32) - abs(y - 32)) <= 2 and 18 < y < 46:
        return 52, 168, 158
    if y % 21 < 3:
        return 178, 146, 72
    strata = int(9 * math.sin(y * .42 + 2 * math.sin(x * .07)))
    grit = int(7 * math.sin(x * .87 + y * .31) + 4 * math.cos(x * 1.63 - y * .77))
    return 94 + strata + grit, 106 + strata + grit // 2, 118 + strata + grit // 3

def crate_boxes():
    """Bounds for the core, corner posts, paired rails and braces, in assembly order."""
    yield (-.44, -.44, -.44), (.44, .44, .44)
    for x in (-.46, .46):
        for z in (-.46, .46):
            yield (x - .07, -.5, z - .07), (x + .07, .5, z + .07)
    for y in (-.46, .40):
        for x in (-.46, .46):
            yield (x - .07, y, -.5), (x + .07, y + .10, .5)
        for z in (-.46, .46):
            yield (-.5, y, z - .07), (.5, y + .10, z + .07)
    for v in (-.46, .46):
        yield (-.5, -.05, v - .06), (.5, .09, v + .06)
        yield (v - .06, -.05, -.5), (v + .06, .09, .5)

def totem_boxes():
    """Wings and raised facial detail, from brow to jaw."""
    for side in (-1, 1):
        for i, y in enumerate((-.20, .04, .28)):
            x = side * (.42 + .035 * i)
            left, right = sorted((x, x + side * .30))
            yield (left, y, -.13), (right, y + .15, .13)
    yield (-.32, .36, .40), (.32, .43, .50)
    yield (-.09, .12, .40), (.09, .31, .52)
    yield (-.25, .24, .50), (-.09, .33, .55)
    yield (.09, .24, .50), (.25, .33, .55)
    yield (-.23, -.05, .42), (.23, .08, .52)

def face_cross(a: Vec3, b: Vec3, c: Vec3) -> Vec3:
    x, y, z = (v - u for u, v in zip(a, b))
    p, q, r = (v - u for u, v in zip(a, c))
    return y*r - z*q, z*p - x*r, x*q - y*p

def unit_normal(v, threshold=0.) -> Vec3:
    length = math.hypot(*v)
    return (v[0]/length, v[1]/length, v[2]/length) if length and length >= threshold else (0., 1., 0.)

def rgb_rows(raw: bytes, width: int) -> bytearray:
    """Compare filtered alpha bytes to the unique all-opaque plane, before RGB decode."""
    stride, rgb = 4 * width + 1, bytearray()
    for start in range(0, len(raw), stride):
        kind, above = raw[start], 255 if start else 0
        if kind > 4:
            raise ValueError("unknown PNG filter")
        # Earlier samples are opaque by induction. Paeth picks 255 if either neighbour exists.
        for x, alpha in enumerate(raw[start + 4:start + stride:4]):
            left = 255 if x else 0
            predictor = (0, left, above, (left + above) // 2, max(left, above))[kind]
            if alpha != 255 - predictor:
                raise ValueError("transparent texture not supported")
        # Each PNG filter predicts from the same channel; retain its other residuals intact.
        row = bytearray(raw[start:start + stride])
        del row[4::4]
        rgb.extend(row)
    return rgb

def map_uv(uvs: list[Vec2], opts: dict) -> None:
    """Apply MTL scale/offset in Wavefront space before the top-left conversion."""
    sx, sy = (opts.get("-s", []) + [1., 1.])[:2]
    ox, oy = (opts.get("-o", []) + [0., 0.])[:2]
    uvs[:] = [(u * sx + ox, v * sy + oy) for u, v in uvs]

def check_wrap(uvs, size, wraps):
    for axis, (wrap, side) in enumerate(zip(wraps, size)):
        if wrap == 10497:  # repeat is the baked sampler
            continue
        if wrap not in (33071, 33648) or (side > 1 and any(not 0 <= uv[axis] <= 1 for uv in uvs)):
            raise ValueError("cannot convert tiled UVs to repeat wrapping")

def obj_channel(value: float) -> int:
    return max(0, min(255, round(value if value > 1 else value * 255)))

def is_byte(value):
    return type(value) is int and 0 <= value <= 255

def valid_rows(rows, width, valid):
    return all(isinstance(r, tuple) and len(r) == width and all(map(valid, r)) for r in rows)

FLOAT_MAX = float.fromhex("0x1.fffffep127")

def float32(v):
    return type(v) in (int, float) and abs(v) <= FLOAT_MAX
