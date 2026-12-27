"""Mesh Forge: right-handed Y-up coordinates, CCW triangles, top-left UVs.

This is a static mesh interchange subset, not a full scene or PBR loader.
It carries positions, unit normals, one UV set, optional RGBA vertex colours,
one opaque repeating diffuse PNG, and dmk_mesh metadata. See presets for
file/record limits (separate from each target's baked asset budgets).

- OBJ faces share vertices at matching (position, UV, normal) corners. If
  normals are incomplete they are regenerated, weighted by triangle area.
  The active material must be unique. With no selection the first diffuse
  map is used. Scale and offset are applied before the vertical UV flip;
  opacity, nonwhite Kd, nonidentity gain, and changes to the wrapping
  or turbulence of maps larger than 1×1 are not representable. Sidecars must
  stay under their owner directory. OBJ needs POSIX directory descriptors.
- A GLB contains one static, untransformed triangle primitive. A missing
  NORMAL produces flat faces, duplicating vertices across creases. A
  supplied NORMAL remains authoritative. Images and buffers are embedded.
- Imports normalize vectors in the source's own units; the standalone
  area-weighted helper retains its 1e-12 near-zero fallback by default.
- GLB writes use atomic private outputs: new files use 0600; an existing
  file must be regular and owned by the writer. Only its owner read/write
  bits are retained. Publish a separate copy to share a finished model.
"""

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
    PRESETS,
    PS1_PRESET,
    RGB,
    RGBA8,
    RetroMeshPreset,
    Vec2,
    Vec3,
    compute_texture_bytes,
    get_preset,
    snap_rgb555,
    snap_rgb555_channel,
)

__all__ = [
    "BUILTIN_MESHES", "DKC_PRESET", "N64_PRESET", "PRESETS", "PS1_PRESET",
    "RGB", "RGBA8", "MeshData", "RetroMeshPreset", "TextureImage", "Vec2", "Vec3",
    "build_lowpoly_crate", "build_retro_totem", "compute_texture_bytes", "compute_vertex_normals",
    "decode_png_bytes", "get_preset", "load_mesh", "load_obj", "read_glb",
    "snap_rgb555", "snap_rgb555_channel", "write_glb",
]
