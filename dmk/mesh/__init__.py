"""Mesh Forge: right-handed Y-up coordinates, CCW triangles, top-left UVs.

This is a static geometry interchange subset, not a scene or PBR renderer.
It carries unit normals, one UV set, optional vertex colours, an opaque PNG
and dmk_mesh metadata. Import ceilings are separate from baked budgets.

- When normals are missing, the shared mesh policy is area-weighted vertex
  normals, with +Y fallback for accumulated magnitudes under 1e-12. This is
  deliberately not glTF's implicit flat shading: supply normals or separate
  face vertices to keep sharp edges, and use model units above that threshold.
- OBJ unifies (position, UV, normal) corners. The selected material's map
  wins; otherwise use the first diffuse map. Without a library a material
  name is just a label. Only one active material is supported. Apply scale
  and offset before flipping V, and multiply diffuse Kd into vertex RGB.
  Nonidentity gain, transparency and varying-map turbulence are unsupported.
- GLB reads one untransformed root mesh with one triangle primitive. Extra
  root markers are fine, but not hierarchies, material extensions, nonwhite
  baseColorFactor or alpha blending. UVs default to (0,0); images and
  buffers are embedded. This is geometry import, not renderer emulation:
  doubleSided does not change the mesh. Output uses nearest repeat sampling.
  Clamp or mirror is accepted on axes with UVs in [0,1] or a single texel;
  the source's filtering and boundary sampling are not preserved.
- PNG input accepts grayscale rows up to 4096 pixels, RGB/opaque RGBA up
  to 1365 pixels. RGB output always requires the smaller width limit.
- OBJ and atomic GLB writes use POSIX directory handles. Use a trusted
  output directory and serialize writes to a path. Only owned regular files
  can be replaced; only owner read/write bits are retained. New files use
  0600. Set permissions on a separate copy for publication.
"""

from .bake import (
    BakeResult,
    MeshBakeOptions,
    MeshBudgetError,
    bake_gouraud_ao,
    bake_mesh,
    build_median_cut_palette,
    build_mesh_demo_bundle,
    check_mesh,
    quantize_positions,
    quantize_texture,
    render_dkc_spritesheet,
    write_mesh_demo_bundle,
)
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
from .preview import render_mesh_contact_sheet

__all__ = [
    "BUILTIN_MESHES", "BakeResult", "DKC_PRESET", "MeshBakeOptions",
    "MeshBudgetError", "N64_PRESET", "PRESETS", "PS1_PRESET",
    "RGB", "RGBA8", "MeshData", "RetroMeshPreset", "TextureImage", "Vec2", "Vec3",
    "bake_gouraud_ao", "bake_mesh", "build_lowpoly_crate", "build_mesh_demo_bundle",
    "build_retro_totem", "build_median_cut_palette", "check_mesh", "compute_texture_bytes", "compute_vertex_normals",
    "decode_png_bytes", "get_preset", "load_mesh", "load_obj", "quantize_positions",
    "quantize_texture", "read_glb", "render_dkc_spritesheet",
    "render_mesh_contact_sheet",
    "snap_rgb555", "snap_rgb555_channel", "write_glb", "write_mesh_demo_bundle",
]
