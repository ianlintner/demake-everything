"""Deterministic geometry-to-pixel-art compiler (ART-FORGE)."""
from dmk.art.palettes import (
    DEFAULT_MATERIALS,
    DMG_PALETTE,
    DOS_CGA4_PALETTE,
    DOS_EGA16_PALETTE,
    GBC_PALETTE,
    SNES_COMPOUND_16,
    MaterialRamp,
    PaletteSpec,
    apply_palette_tint,
    hex_to_rgb,
    oklab_distance_sq,
    propose_material_ramps,
    quantize_rgb_to_palette,
    rgb_to_bgr555,
    rgb_to_oklab,
)
from dmk.art.geom import VoxelGrid
from dmk.art.render import (
    RenderBuffers,
    RenderConfig,
    encode_png_rgb,
    render_scene,
    write_png_rgb,
)
from dmk.art.pack import (
    BudgetError,
    PackBudgets,
    PackedArtifact,
    deduplicate_tiles,
    encode_tile_2bpp,
    encode_tile_4bpp,
    pack_render,
    resolve_pack_format,
)

__all__ = [
    "MaterialRamp", "DEFAULT_MATERIALS", "PaletteSpec",
    "DMG_PALETTE", "GBC_PALETTE", "SNES_COMPOUND_16",
    "DOS_CGA4_PALETTE", "DOS_EGA16_PALETTE",
    "hex_to_rgb", "rgb_to_bgr555", "quantize_rgb_to_palette",
    "apply_palette_tint", "VoxelGrid", "RenderConfig", "RenderBuffers",
    "render_scene", "encode_png_rgb", "write_png_rgb",
    "BudgetError", "PackBudgets", "PackedArtifact",
    "encode_tile_2bpp", "encode_tile_4bpp", "deduplicate_tiles",
    "resolve_pack_format", "pack_render",
]
from dmk.art.preview import render_contact_sheet
from dmk.art.scene import BUILTIN_SCENES, load_scene
from dmk.art.examples import build_dungeon_keep, build_martian_compound
from dmk.art.qa import (
    ComponentReport,
    SmallComponent,
    SpriteStyleSpec,
    SteadyFrameComparison,
    SteadyReport,
    StyleIssue,
    check_components,
    check_sprite_style,
    check_steady,
    normalize_rgba_grid,
)
from dmk.art.retouch import (
    FrameRetouch,
    RetouchConflict,
    RetouchPatch,
    RetouchPixel,
    apply_retouch,
    apply_retouch_to_buffers,
    diff_frames,
    load_retouch,
    render_conflict_sheet,
    save_retouch,
)

__all__ += [
    "rgb_to_oklab", "oklab_distance_sq", "propose_material_ramps",
    "render_contact_sheet", "BUILTIN_SCENES", "load_scene",
    "build_martian_compound", "build_dungeon_keep",
    "SpriteStyleSpec", "StyleIssue", "check_sprite_style",
    "SmallComponent", "ComponentReport", "check_components",
    "SteadyFrameComparison", "SteadyReport", "check_steady",
    "normalize_rgba_grid",
    "RetouchPixel", "FrameRetouch", "RetouchConflict", "RetouchPatch",
    "diff_frames", "apply_retouch", "apply_retouch_to_buffers",
    "save_retouch", "load_retouch", "render_conflict_sheet",
]
