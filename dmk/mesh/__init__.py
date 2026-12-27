"""Mesh Forge: right-handed Y-up coordinates, CCW triangles, top-left UVs.

This is a static geometry interchange subset, not a scene or PBR renderer.
It carries unit normals, one UV set, optional vertex colours, an opaque PNG
and dmk_mesh metadata. Import ceilings are separate from baked budgets.

- When normals are missing, the shared mesh policy is area-weighted vertex
  normals, with +Y fallback for accumulated magnitudes under 1e-12. This is
  deliberately not glTF's implicit flat shading: supply normals or separate
  face vertices to keep sharp edges, and use model units above that threshold.
- OBJ unifies (position, UV, normal) corners. The selected material's map
  wins; otherwise use the first diffuse map. A material name without a
  library is just a label. Apply map scale/offset before flipping V.
  No tint, transparency, nonidentity gain, or varying-map clamp/turbulence.
- GLB reads one untransformed root mesh with one triangle primitive. Extra
  marker nodes are fine, but not a node hierarchy. Missing UVs become (0,0).
  Images and buffers are embedded. Only a single texel can ignore wrapping.
- PNG input accepts grayscale rows up to 4096 pixels, RGB/opaque RGBA up
  to 1365 pixels. RGB output always requires the smaller width limit.
- OBJ and atomic GLB writes require POSIX directory descriptors. Write into
  a directory owned by you, not writable by other users, with one writer
  per path. Only regular files owned by you may be replaced. Only owner
  read/write bits are retained; new files use 0600. Share a separate copy.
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
