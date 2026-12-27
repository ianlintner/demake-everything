"""Mesh forge IR: presets, OBJ/GLB I/O and built-in procedural meshes."""

from .io import (
    BUILTIN_MESHES,
    MeshData,
    TextureImage,
    build_lowpoly_crate,
    build_retro_totem,
    compute_vertex_normals,
    decode_png_bytes,
    load_mesh,
    load_obj,
    read_glb,
    write_glb,
)
from .presets import (
    DKC_PRESET,
    N64_PRESET,
    PS1_PRESET,
    PRESETS,
    RGB,
    RGBA8,
    Vec2,
    Vec3,
    RetroMeshPreset,
    compute_texture_bytes,
    get_preset,
    snap_rgb555,
    snap_rgb555_channel,
)

__all__ = [
    "RGB", "Vec2", "Vec3", "RGBA8", "RetroMeshPreset", "PS1_PRESET",
    "N64_PRESET", "DKC_PRESET", "PRESETS", "get_preset", "compute_texture_bytes",
    "snap_rgb555_channel", "snap_rgb555", "TextureImage", "MeshData",
    "decode_png_bytes", "compute_vertex_normals", "load_obj", "write_glb",
    "read_glb", "build_lowpoly_crate", "build_retro_totem", "BUILTIN_MESHES",
    "load_mesh",
]
