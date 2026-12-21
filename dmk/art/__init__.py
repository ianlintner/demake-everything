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
    quantize_rgb_to_palette,
    rgb_to_bgr555,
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

__all__ += [
    "render_contact_sheet", "BUILTIN_SCENES", "load_scene",
    "build_martian_compound", "build_dungeon_keep",
]
