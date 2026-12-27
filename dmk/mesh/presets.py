"""Retro mesh presets and shared colour/texture accounting (stdlib only)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

RGB = tuple[int, int, int]
Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]
RGBA8 = tuple[int, int, int, int]


def snap_rgb555_channel(c: int) -> int:
    """Snap an 8-bit channel to the nearest RGB555-representable value."""
    b5 = max(0, min(255, int(c))) >> 3
    return (b5 << 3) | (b5 >> 2)


def snap_rgb555(rgb: RGB) -> RGB:
    """Snap an RGB triple with :func:`snap_rgb555_channel`."""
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


PS1_PRESET = RetroMeshPreset(
    name="ps1", max_tris=800, min_tris_hint=150, tex_size=64,
    allowed_tex_sizes=(32, 64, 128), max_colors=256, max_tex_bytes=16384,
    hard_max_tex_bytes=None, tex_bpp=8, vertex_snap_bits=8,
    filter_mode="nearest", affine_uv=True, bake_vertex_colors=True,
    color_depth_bits=5, dkc_angles=0, dkc_frame_size=0,
)

N64_PRESET = RetroMeshPreset(
    name="n64", max_tris=1200, min_tris_hint=300, tex_size=64,
    allowed_tex_sizes=(16, 32, 64), max_colors=16, max_tex_bytes=4096,
    hard_max_tex_bytes=4096, tex_bpp=4, vertex_snap_bits=10,
    filter_mode="n64_3point", affine_uv=False, bake_vertex_colors=True,
    color_depth_bits=5, dkc_angles=0, dkc_frame_size=0,
)

DKC_PRESET = RetroMeshPreset(
    name="dkc", max_tris=1200, min_tris_hint=150, tex_size=64,
    allowed_tex_sizes=(32, 64, 128), max_colors=16, max_tex_bytes=32768,
    hard_max_tex_bytes=None, tex_bpp=4, vertex_snap_bits=10,
    filter_mode="nearest", affine_uv=False, bake_vertex_colors=True,
    color_depth_bits=5, dkc_angles=8, dkc_frame_size=64,
)

PRESETS: dict[str, RetroMeshPreset] = {
    "ps1": PS1_PRESET, "n64": N64_PRESET, "dkc": DKC_PRESET,
}


def get_preset(name: str) -> RetroMeshPreset:
    """Look up a pinned preset by name."""
    try:
        return PRESETS[name]
    except KeyError:
        raise ValueError(f"Unknown retro mesh preset: {name!r}") from None


def compute_texture_bytes(width: int, height: int, color_count: int) -> tuple[int, int]:
    """Return (bpp, total texture bytes incl. a full hardware CLUT bank)."""
    if width <= 0 or height <= 0 or color_count < 1:
        raise ValueError("width and height must be positive and color_count >= 1")
    bpp = 4 if color_count <= 16 else (8 if color_count <= 256 else 16)
    clut_slots = 16 if bpp == 4 else (256 if bpp == 8 else 0)
    pixel_bytes = (width * height * bpp + 7) // 8
    return bpp, pixel_bytes + clut_slots * 2
