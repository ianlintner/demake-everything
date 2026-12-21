"""Target-aware hardware packers and budget gates (ART-FORGE ticket 2).

Converts :class:`~dmk.art.render.RenderBuffers` into device-authentic CHR,
tilemap, palette and C header assets.  Standard library only.
"""
from __future__ import annotations

import re
import struct
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dmk.art.palettes import (
    DMG_PALETTE,
    DOS_CGA4_PALETTE,
    DOS_EGA16_PALETTE,
    GBC_PALETTE,
    SNES_COMPOUND_16,
    PaletteSpec,
    hex_to_rgb,
    quantize_rgb_to_palette,
    rgb_to_bgr555,
)
from dmk.art.render import RenderBuffers, write_png_rgb
from dmk.rules.profiles import _resolve_palette, frame_colours_legal

RGB = tuple[int, int, int]
FORMATS = ("gb-2bpp", "gbc-2bpp", "snes-4bpp", "bitmap", "text_grid")
TILEMAP_FORMATS = ("gb-2bpp", "gbc-2bpp", "snes-4bpp")
FORMAT_BY_ART = {"gb-dmg": "gb-2bpp", "gb-cgb": "gbc-2bpp",
                 "snes-lorom": "snes-4bpp"}
SUBPALETTE_SIZE = {"gb-2bpp": 4, "gbc-2bpp": 4, "snes-4bpp": 16}
_SYMBOL = re.compile(r"[A-Z_][A-Z0-9_]*\Z")


class BudgetError(ValueError):
    """A hardware tile/colour/byte/display limit was exceeded."""


@dataclass(frozen=True)
class PackBudgets:
    max_tiles: int | None = None
    max_subpalettes: int | None = None
    max_colors: int | None = None
    max_bytes: int | None = None


@dataclass
class PackedArtifact:
    target_id: str
    format: str
    encoding: str | None
    width: int
    height: int
    tile_size: int
    unique_tiles: int
    total_cells: int
    subpalette_count: int
    tilemap_indices: list[int]
    tile_subpalettes: list[int]
    chr_bytes: bytes
    tilemap_bytes: bytes
    palette_bytes: bytes
    c_header: str
    text_grid: str | None
    indexed_pixels: list[list[int]]
    quantized_rgb: list[list[RGB]]
    used_colors: list[RGB]
    warnings: list[str]
    report: dict[str, Any]
    map_entry_count: int = 0


def encode_tile_2bpp(tile_8x8: Sequence[Sequence[int]]) -> bytes:
    """Encode an 8x8 2-colour-index tile as 16 DMG/GBC CHR bytes."""
    if len(tile_8x8) != 8 or any(len(row) != 8 for row in tile_8x8):
        raise ValueError("2bpp tile must be 8x8")
    out = bytearray(16)
    for y, row in enumerate(tile_8x8):
        for x, value in enumerate(row):
            if value not in (0, 1, 2, 3):
                raise ValueError(f"2bpp index out of range: {value!r}")
            bit = 7 - x
            out[2 * y] |= (value & 1) << bit
            out[2 * y + 1] |= ((value >> 1) & 1) << bit
    return bytes(out)


def encode_tile_4bpp(tile_8x8: Sequence[Sequence[int]]) -> bytes:
    """Encode an 8x8 16-colour-index tile as 32 SNES CHR bytes."""
    if len(tile_8x8) != 8 or any(len(row) != 8 for row in tile_8x8):
        raise ValueError("4bpp tile must be 8x8")
    out = bytearray(32)
    for y, row in enumerate(tile_8x8):
        for x, value in enumerate(row):
            if not isinstance(value, int) or not 0 <= value <= 15:
                raise ValueError(f"4bpp index out of range: {value!r}")
            bit = 7 - x
            out[2 * y] |= (value & 1) << bit
            out[2 * y + 1] |= ((value >> 1) & 1) << bit
            out[16 + 2 * y] |= ((value >> 2) & 1) << bit
            out[16 + 2 * y + 1] |= ((value >> 3) & 1) << bit
    return bytes(out)


def _subtiles_8(grid: Sequence[Sequence[int]], tile_size: int,
                grid_cols: int, grid_rows: int
                ) -> list[tuple[tuple[int, ...], tuple[int, int]]]:
    """Yield row-major 8x8 CHR tiles paired with their (ty, tx) tile position."""
    tiles: list[tuple[tuple[int, ...], tuple[int, int]]] = []
    for cy in range(grid_rows):
        for cx in range(grid_cols):
            positions = ([(cy, cx)] if tile_size == 8 else
                         [(cy * 2, cx * 2), (cy * 2, cx * 2 + 1),
                          (cy * 2 + 1, cx * 2), (cy * 2 + 1, cx * 2 + 1)])
            for ty, tx in positions:
                y0, x0 = ty * 8, tx * 8
                tiles.append((tuple(grid[y][x] for y in range(y0, y0 + 8)
                                    for x in range(x0, x0 + 8)), (ty, tx)))
    return tiles


def deduplicate_tiles(
    indexed_grid: Sequence[Sequence[int]], tile_size: int = 8,
) -> tuple[list[tuple[int, ...]], list[int], int, int]:
    """Deduplicate 8x8 CHR tiles, returning tiles, map indices, cols and rows."""
    if tile_size not in (8, 16):
        raise ValueError(f"tile_size must be 8 or 16, got {tile_size!r}")
    height = len(indexed_grid)
    if height == 0:
        raise ValueError("empty indexed grid")
    width = len(indexed_grid[0])
    if width == 0 or any(len(row) != width for row in indexed_grid):
        raise ValueError("indexed grid must be non-empty and rectangular")
    if height % tile_size or width % tile_size:
        raise ValueError(f"grid {width}x{height} is not a multiple of {tile_size}")
    grid_cols, grid_rows = width // tile_size, height // tile_size
    unique: list[tuple[int, ...]] = []
    slots: dict[tuple[int, ...], int] = {}
    indices: list[int] = []
    for tile, _pos in _subtiles_8(indexed_grid, tile_size, grid_cols, grid_rows):
        idx = slots.get(tile)
        if idx is None:
            idx = len(unique)
            slots[tile] = idx
            unique.append(tile)
        indices.append(idx)
    return unique, indices, grid_cols, grid_rows


def resolve_pack_format(platform: Mapping[str, Any],
                        fmt: str | None = None) -> str:
    """Resolve the hardware packing format from an explicit name or platform."""
    if fmt is not None:
        if fmt not in FORMATS:
            raise ValueError(f"unknown pack format: {fmt!r}")
        return fmt
    display = platform.get("display", {})
    if not isinstance(display, Mapping):
        raise ValueError(f"platform display must be a mapping, got {type(display).__name__}")
    ui = display.get("ui_paradigm")
    artifacts = platform.get("artifacts") or [{}]
    if not isinstance(artifacts, Sequence) or isinstance(artifacts, (str, bytes)):
        raise ValueError("platform artifacts must be a sequence of mappings")
    first = artifacts[0] if artifacts else {}
    if not isinstance(first, Mapping):
        raise ValueError(f"first artifact must be a mapping, got {type(first).__name__}")
    art_fmt = first.get("format")
    if ui == "tilemap":
        if art_fmt not in FORMAT_BY_ART:
            raise ValueError(f"unsupported tilemap artifact format: {art_fmt!r}")
        return FORMAT_BY_ART[art_fmt]
    if ui == "bitmap":
        return "bitmap"
    if ui in ("text_grid", "block_form"):
        return "text_grid"
    raise ValueError(f"unsupported ui_paradigm for packing: {ui!r}")


def _display(platform: Mapping[str, Any], fmt: str) -> Mapping[str, Any]:
    display = platform.get("display")
    if not isinstance(display, Mapping):
        raise ValueError("platform is missing a display mapping")
    needed = ("width", "height") if fmt != "text_grid" else ("columns", "rows")
    for key in needed:
        if key not in display:
            raise ValueError(f"display is missing required key {key!r}")
        try:
            value = int(display[key])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"display {key!r} must be an integer") from exc
        if value <= 0:
            raise ValueError(f"display {key!r} must be positive, got {value}")
    if display.get("max_colors") is not None:
        try:
            max_colors = int(display["max_colors"])
        except (TypeError, ValueError) as exc:
            raise ValueError("display 'max_colors' must be an integer") from exc
        if max_colors < 0:
            raise ValueError("display 'max_colors' must not be negative")
    return display


def _resolve_palette_spec(platform: Mapping[str, Any], fmt: str,
                          palette: PaletteSpec | None) -> PaletteSpec:
    if palette is not None:
        return palette
    if "palette" in platform:
        pal_dict = _resolve_palette(platform)
        colors = tuple(hex_to_rgb(c) for c in pal_dict["colors"])
        return PaletteSpec(
            name=str(platform.get("profile") or platform["id"]),
            colors=colors,
            transparent_index=None if fmt in ("gb-2bpp", "bitmap") else 0,
            max_on_screen=int(pal_dict["max_on_screen"]),
        )
    if fmt == "gb-2bpp":
        return DMG_PALETTE
    if fmt == "gbc-2bpp":
        return GBC_PALETTE
    if fmt == "snes-4bpp":
        return SNES_COMPOUND_16
    if fmt == "bitmap":
        max_colors = int(_display(platform, fmt).get("max_colors", 16))
        return DOS_CGA4_PALETTE if max_colors <= 4 else DOS_EGA16_PALETTE
    raise ValueError(f"no default palette for format {fmt!r}")


def _split_subpalettes(palette: PaletteSpec, fmt: str
                       ) -> list[PaletteSpec]:
    size = SUBPALETTE_SIZE[fmt]
    colors = palette.colors
    if len(colors) == 0:
        raise ValueError("palette has no colors")
    if len(colors) % size:
        raise ValueError(f"palette of {len(colors)} colours is not a multiple of {size}")
    subs = [PaletteSpec(palette.name, colors[i:i + size], palette.transparent_index,
                        palette.max_on_screen)
            for i in range(0, len(colors), size)]
    if fmt == "gb-2bpp" and len(subs) != 1:
        raise BudgetError("gb-2bpp supports exactly one 4-colour palette")
    if fmt != "gb-2bpp" and len(subs) > 8:
        raise BudgetError(f"{fmt} supports at most 8 subpalettes, got {len(subs)}")
    return subs


def _dist2(rgb: RGB, color: RGB) -> int:
    return sum((a - b) ** 2 for a, b in zip(rgb, color))


def _select_subpalettes(buffers: RenderBuffers, palette: PaletteSpec,
                        subpalettes: Sequence[PaletteSpec], start_idx: int,
                        block: int = 8) -> list[list[int]]:
    """Choose one subpalette per hardware palette block by minimum error.

    ``block`` is 8 for CGB/DMG attribute tiles.  SNES 16x16 map entries carry
    a single palette field, so a 16x16 cell must select one subpalette for all
    four of its 8x8 CHR subtiles.
    """
    if block not in (8, 16):
        raise ValueError(f"unsupported subpalette block size: {block!r}")
    tx_count = buffers.width // block
    ty_count = buffers.height // block
    grid: list[list[int]] = []
    for ty in range(ty_count):
        row: list[int] = []
        for tx in range(tx_count):
            best_idx, best_cost = 0, None
            for sp_idx, sp in enumerate(subpalettes):
                cost = 0
                for py in range(ty * block, ty * block + block):
                    for px in range(tx * block, tx * block + block):
                        if buffers.materials[py][px] is None:
                            continue
                        cost += min(_dist2(buffers.rgb[py][px], c)
                                    for c in sp.colors[start_idx:])
                if best_cost is None or cost < best_cost:
                    best_idx, best_cost = sp_idx, cost
            row.append(best_idx)
        grid.append(row)
    return grid


def _row_major_subpalettes(sp_grid: Sequence[Sequence[int]], width: int,
                           height: int) -> list[int]:
    """GBC attribute bytes: one entry per 8x8 tile in hardware row-major order.

    The PackedArtifact.tile_subpalettes field intentionally stays in
    [TL, TR, BL, BR] cell-major order (matching the SNES map's 16x16 layout),
    but CGB attribute memory is indexed by 8x8 tile coordinate regardless of
    the logical cell size, so the emitted ATTR array must be flattened in
    plain row-major order.
    """
    return [sp_grid[ty][tx]
            for ty in range(height // 8) for tx in range(width // 8)]


def _bayer_indices(buffers: RenderBuffers, palette: PaletteSpec
                   ) -> tuple[list[list[int]], list[list[RGB]]]:
    order = sorted(range(4), key=lambda i: -(
        0.299 * palette.colors[i][0] + 0.587 * palette.colors[i][1]
        + 0.114 * palette.colors[i][2]))
    indices: list[list[int]] = []
    rgb: list[list[RGB]] = []
    for py in range(buffers.height):
        irow: list[int] = []
        rrow: list[RGB] = []
        for px in range(buffers.width):
            if buffers.materials[py][px] is None:
                irow.append(0)
                rrow.append(palette.colors[0])
                continue
            bayer = ((px & 1) * 2 + (py & 1) - 1.5) * 10.0
            v = max(0.0, min(255.0, buffers.grayscale[py][px] + bayer))
            shade = 3 if v < 68 else 2 if v < 128 else 1 if v < 188 else 0
            idx = order[shade]
            irow.append(idx)
            rrow.append(palette.colors[idx])
        indices.append(irow)
        rgb.append(rrow)
    return indices, rgb


def _tiles_to_header(prefix: str, fmt: str, width: int, height: int,
                     unique_tiles: int, chr_bytes: bytes, tilemap_bytes: bytes,
                     tile_subpalettes: Sequence[int] | None = None,
                     palette_bytes: bytes = b"") -> str:
    p = prefix
    lines = [f"#ifndef {p}_ASSETS_H", f"#define {p}_ASSETS_H",
             "#include <stdint.h>", "",
             f"#define {p}_WIDTH {width}U", f"#define {p}_HEIGHT {height}U", ""]

    def array(name: str, ctype: str, data: bytes) -> None:
        lines.append(f"static const {ctype} {p}_{name}[] = {{")
        if ctype == "uint16_t":
            if len(data) % 2:
                raise ValueError(f"{name}: uint16_t data has odd byte length")
            values = struct.unpack(f"<{len(data) // 2}H", data)
            for start in range(0, len(values), 8):
                chunk = ", ".join(f"0x{w:04X}U" for w in values[start:start + 8])
                lines.append(f"    {chunk},")
        else:
            for start in range(0, len(data), 16):
                chunk = ", ".join(f"0x{b:02X}U" for b in data[start:start + 16])
                lines.append(f"    {chunk},")
        lines.append("};")
        lines.append("")

    if fmt == "gb-2bpp":
        lines.append(f"#define {p}_UNIQUE_TILES {unique_tiles}U")
        lines.append(f"#define {p}_BGP 0xE4U")
        lines.append("")
        array("CHR", "uint8_t", chr_bytes)
        array("MAP", "uint8_t", tilemap_bytes)
    elif fmt == "gbc-2bpp":
        lines.append(f"#define {p}_UNIQUE_TILES {unique_tiles}U")
        lines.append("")
        array("CHR", "uint8_t", chr_bytes)
        array("MAP", "uint8_t", tilemap_bytes)
        array("ATTR", "uint8_t", bytes(tile_subpalettes or []))
        array("PAL", "uint16_t", palette_bytes)
    elif fmt == "snes-4bpp":
        lines.append(f"#define {p}_UNIQUE_TILES {unique_tiles}U")
        lines.append("")
        array("CHR", "uint8_t", chr_bytes)
        array("MAP", "uint16_t", tilemap_bytes)
        array("PAL", "uint16_t", palette_bytes)
    elif fmt == "bitmap":
        array("PIXELS", "uint8_t", chr_bytes)
        array("PAL", "uint8_t", palette_bytes)
    lines.append(f"#endif /* {p}_ASSETS_H */")
    return "\n".join(lines) + "\n"


def _text_header(prefix: str, width: int, height: int,
                 chr_bytes: bytes) -> str:
    p = prefix
    lines = [f"#ifndef {p}_ASSETS_H", f"#define {p}_ASSETS_H",
             "#include <stdint.h>", "",
             f"#define {p}_COLS {width}U", f"#define {p}_ROWS {height}U", "",
             f"static const uint8_t {p}_SCREEN[] = {{"]
    for start in range(0, len(chr_bytes), 16):
        chunk = ", ".join(f"0x{b:02X}U" for b in chr_bytes[start:start + 16])
        lines.append(f"    {chunk},")
    lines += ["};", "", f"#endif /* {p}_ASSETS_H */"]
    return "\n".join(lines) + "\n"


def _check_budgets(budgets: PackBudgets, *, unique_tiles: int,
                   subpalette_count: int, used_color_count: int,
                   total_bytes: int, color_limit: int | None = None) -> None:
    """Apply the same budget gates to every packing format."""
    limit = color_limit
    if limit is not None and used_color_count > limit:
        raise BudgetError(f"{used_color_count} colours exceed limit {limit}")
    if budgets.max_tiles is not None and unique_tiles > budgets.max_tiles:
        raise BudgetError(f"{unique_tiles} tiles exceed limit {budgets.max_tiles}")
    if (budgets.max_subpalettes is not None
            and subpalette_count > budgets.max_subpalettes):
        raise BudgetError(
            f"{subpalette_count} subpalettes exceed limit {budgets.max_subpalettes}")
    if budgets.max_bytes is not None and total_bytes > budgets.max_bytes:
        raise BudgetError(f"{total_bytes} bytes exceed limit {budgets.max_bytes}")


def _finish(target_id: str, fmt: str, encoding: str | None,
            width: int, height: int, tile_size: int, unique_tiles: int,
            total_cells: int, subpalette_count: int, tilemap_indices: list[int],
            tile_subpalettes: list[int], chr_bytes: bytes,
            tilemap_bytes: bytes, palette_bytes: bytes, c_header: str,
            text_grid: str | None, indexed_pixels: list[list[int]],
            quantized_rgb: list[list[RGB]], used_colors: list[RGB],
            warnings: list[str], profile: Any,
            map_entry_count: int = 0) -> PackedArtifact:
    report = {
        "target_id": target_id, "profile": profile, "format": fmt,
        "encoding": encoding, "width": width, "height": height,
        "tile_size": tile_size, "unique_tiles": unique_tiles,
        "total_cells": total_cells, "subpalette_count": subpalette_count,
        "chr_bytes": len(chr_bytes), "tilemap_bytes": len(tilemap_bytes),
        "palette_bytes": len(palette_bytes),
        "used_color_count": len(used_colors), "warnings": list(warnings),
    }
    return PackedArtifact(
        target_id=target_id, format=fmt, encoding=encoding,
        width=width, height=height, tile_size=tile_size,
        unique_tiles=unique_tiles, total_cells=total_cells,
        subpalette_count=subpalette_count,
        tilemap_indices=tilemap_indices, tile_subpalettes=tile_subpalettes,
        chr_bytes=chr_bytes, tilemap_bytes=tilemap_bytes,
        palette_bytes=palette_bytes, c_header=c_header, text_grid=text_grid,
        indexed_pixels=indexed_pixels, quantized_rgb=quantized_rgb,
        used_colors=used_colors, warnings=warnings, report=report,
        map_entry_count=map_entry_count,
    )


def pack_render(buffers: RenderBuffers, platform: Mapping[str, Any], *,
                fmt: str | None = None, palette: PaletteSpec | None = None,
                tile_size: int = 8, budgets: PackBudgets | None = None,
                symbol_prefix: str = "ART",
                allow_oversize: bool = False,
                dither: bool | None = None) -> PackedArtifact:
    """Pack rendered buffers into the target's authentic hardware format."""
    if not isinstance(platform, Mapping):
        raise ValueError(f"platform must be a mapping, got {type(platform).__name__}")
    fmt = resolve_pack_format(platform, fmt)
    budgets = PackBudgets() if budgets is None else budgets
    target_id = str(platform.get("id", ""))
    profile = platform.get("profile")
    if not _SYMBOL.fullmatch(symbol_prefix):
        raise ValueError(f"invalid symbol_prefix: {symbol_prefix!r}")
    if buffers.width <= 0 or buffers.height <= 0:
        raise ValueError("render buffers must have positive dimensions")
    if (len(buffers.materials) != buffers.height
            or len(buffers.grayscale) != buffers.height
            or len(buffers.rgb) != buffers.height
            or any(len(row) != buffers.width for row in buffers.materials)
            or any(len(row) != buffers.width for row in buffers.grayscale)
            or any(len(row) != buffers.width for row in buffers.rgb)):
        raise ValueError("render buffers must be rectangular and match dimensions")
    display = _display(platform, fmt)
    warnings: list[str] = []

    if fmt == "text_grid":
        return _pack_text(buffers, platform, display, target_id, profile,
                          budgets, symbol_prefix, warnings)

    if (buffers.width > int(display["width"])
            or buffers.height > int(display["height"])):
        message = (f"frame {buffers.width}x{buffers.height} exceeds display "
                   f"{display['width']}x{display['height']}")
        if not allow_oversize:
            raise BudgetError(message)
        warnings.append(message)

    spec = _resolve_palette_spec(platform, fmt, palette)
    if not spec.colors:
        raise ValueError("palette has no colors")
    if fmt == "bitmap" and len(spec.colors) > 256:
        raise BudgetError(f"bitmap palette has {len(spec.colors)} colours (max 256)")

    subpalettes: list[PaletteSpec] = []
    if fmt in TILEMAP_FORMATS:
        subpalettes = _split_subpalettes(spec, fmt)
        if tile_size not in (8, 16):
            raise ValueError(f"tile_size must be 8 or 16, got {tile_size!r}")
        if buffers.width % tile_size or buffers.height % tile_size:
            raise ValueError(
                f"frame {buffers.width}x{buffers.height} is not a multiple of {tile_size}")

    start_idx = 0 if spec.transparent_index is None else 1
    sp_block = tile_size if fmt == "snes-4bpp" else 8
    sp_grid: list[list[int]] = []
    if fmt in TILEMAP_FORMATS:
        sp_grid = _select_subpalettes(buffers, spec, subpalettes, start_idx,
                                      block=sp_block)

    indexed: list[list[int]] = []
    quantized: list[list[RGB]] = []
    if fmt == "gb-2bpp" and (dither if dither is not None
                             else buffers.dither_mode == "bayer2x2"):
        indexed, quantized = _bayer_indices(buffers, spec)
    else:
        for py in range(buffers.height):
            irow: list[int] = []
            rrow: list[RGB] = []
            for px in range(buffers.width):
                if buffers.materials[py][px] is None:
                    irow.append(0)
                    rrow.append(spec.colors[0])
                    continue
                sp = sp_grid[py // sp_block][px // sp_block] if sp_grid else 0
                pal = subpalettes[sp] if subpalettes else spec
                idx = quantize_rgb_to_palette(
                    buffers.rgb[py][px], pal, start_idx=start_idx)
                irow.append(idx)
                rrow.append(pal.colors[idx])
            indexed.append(irow)
            quantized.append(rrow)

    used_colors = sorted({px for row in quantized for px in row})

    chr_bytes = b""
    tilemap_bytes = b""
    palette_bytes = b""
    tilemap_indices: list[int] = []
    tile_subpalettes: list[int] = []
    unique_tiles = total_cells = subpalette_count = 0
    map_entry_count = 0
    out_tile_size = 1
    c_header = ""

    def sp_at(ty: int, tx: int) -> int:
        # ty/tx are 8x8 CHR tile coordinates; the palette grid has one entry
        # per sp_block pixels, i.e. one entry per sp_block//8 CHR tiles.
        div = sp_block // 8
        return sp_grid[ty // div][tx // div] if sp_grid else 0

    if fmt in TILEMAP_FORMATS:
        unique, indices, _cols, _rows = deduplicate_tiles(indexed, tile_size)
        unique_tiles = len(unique)
        total_cells = (buffers.width // tile_size) * (buffers.height // tile_size)
        map_entry_count = len(indices)
        if map_entry_count != total_cells:
            warnings.append(
                f"tile_size={tile_size}: total_cells={total_cells} counts "
                f"{tile_size}x{tile_size} cells, but the 8x8 CHR map has "
                f"{map_entry_count} entries (see map_entry_count)")
        if tile_size == 8:
            tilemap_indices = indices
            tile_subpalettes = [sp_at(ty, tx)
                                for ty in range(buffers.height // 8)
                                for tx in range(buffers.width // 8)]
        else:
            tilemap_indices = indices
            tile_subpalettes = [
                sp_at(ty, tx)
                for cy in range(buffers.height // 16)
                for cx in range(buffers.width // 16)
                for ty, tx in ((cy * 2, cx * 2), (cy * 2, cx * 2 + 1),
                               (cy * 2 + 1, cx * 2), (cy * 2 + 1, cx * 2 + 1))]
        subpalette_count = len(set(tile_subpalettes)) if tile_subpalettes else 0
        out_tile_size = tile_size
        encoder = encode_tile_4bpp if fmt == "snes-4bpp" else encode_tile_2bpp
        chr_bytes = b"".join(
            encoder([tile[y * 8:y * 8 + 8] for y in range(8)]) for tile in unique)
        if fmt == "snes-4bpp":
            if unique_tiles > 1024:
                raise BudgetError(f"{unique_tiles} CHR tiles exceed SNES limit of 1024")
            if len(subpalettes) > 8 or any(sp > 7 for sp in tile_subpalettes):
                raise BudgetError("SNES tile subpalette out of range 0..7")
            tilemap_bytes = b"".join(
                struct.pack("<H", idx | (sp << 10))
                for idx, sp in zip(tilemap_indices, tile_subpalettes))
            palette_bytes = b"".join(struct.pack("<H", rgb_to_bgr555(c))
                                     for c in spec.colors)
        else:
            if unique_tiles > 256:
                raise BudgetError(f"{unique_tiles} CHR tiles exceed 256-tile limit")
            tilemap_bytes = bytes(tilemap_indices)
            if fmt == "gb-2bpp":
                palette_bytes = b"\xe4"
            else:
                palette_bytes = b"".join(struct.pack("<H", rgb_to_bgr555(c))
                                         for c in spec.colors)
        c_header = _tiles_to_header(
            symbol_prefix, fmt, buffers.width, buffers.height, unique_tiles,
            chr_bytes, tilemap_bytes,
            _row_major_subpalettes(sp_grid, buffers.width, buffers.height)
            if fmt == "gbc-2bpp" else tile_subpalettes, palette_bytes)
    else:
        total_cells = buffers.width * buffers.height
        subpalette_count = 1
        chr_bytes = bytes(idx for row in indexed for idx in row)
        palette_bytes = bytes(c for rgb in spec.colors for c in rgb)
        c_header = _tiles_to_header(
            symbol_prefix, fmt, buffers.width, buffers.height, 0,
            chr_bytes, b"", None, palette_bytes)

    # Budget gates.
    display_max = display.get("max_colors")
    color_limit = min(int(display_max), budgets.max_colors) if (
        display_max is not None and budgets.max_colors is not None) else (
        int(display_max) if display_max is not None else budgets.max_colors)
    total_bytes = len(chr_bytes) + len(tilemap_bytes) + len(palette_bytes)
    _check_budgets(budgets, unique_tiles=unique_tiles,
                   subpalette_count=subpalette_count,
                   used_color_count=len(used_colors),
                   total_bytes=total_bytes, color_limit=color_limit)

    if "palette" in platform:
        with tempfile.TemporaryDirectory(prefix="dmk-art-pack-") as tmp:
            png = write_png_rgb(Path(tmp) / "frame.png", quantized)
            ok, reasons = frame_colours_legal(png, platform)
        if not ok:
            raise BudgetError("; ".join(reasons))

    return _finish(
        target_id, fmt, None, buffers.width, buffers.height, out_tile_size,
        unique_tiles, total_cells, subpalette_count, tilemap_indices,
        tile_subpalettes, chr_bytes, tilemap_bytes, palette_bytes, c_header,
        None, indexed, quantized, used_colors, warnings, profile,
        map_entry_count=map_entry_count)


def _pack_text(buffers: RenderBuffers, platform: Mapping[str, Any],
               display: Mapping[str, Any], target_id: str, profile: Any,
               budgets: PackBudgets, symbol_prefix: str,
               warnings: list[str]) -> PackedArtifact:
    cols, rows = int(display["columns"]), int(display["rows"])
    charset = display.get("charset", "ascii")
    if charset not in ("ascii", "ascii-upper", "cp437"):
        raise ValueError(f"unsupported charset: {charset!r}")
    if buffers.width <= 0 or buffers.height <= 0:
        raise ValueError("text_grid needs a non-empty rendered frame")
    if (len(buffers.materials) != buffers.height
            or len(buffers.grayscale) != buffers.height
            or any(len(row) != buffers.width for row in buffers.materials)
            or any(len(row) != buffers.width for row in buffers.grayscale)):
        raise ValueError("render buffers must be rectangular and match dimensions")
    ramp = " ░▒▓█" if charset == "cp437" else " .:-=+*#%@"
    lines: list[str] = []
    for cy in range(rows):
        sy = min(buffers.height - 1, (cy * buffers.height) // rows)
        line: list[str] = []
        for cx in range(cols):
            sx = min(buffers.width - 1, (cx * buffers.width) // cols)
            if buffers.materials[sy][sx] is None:
                line.append(" ")
            else:
                # Cover the full ramp span for foreground: clamp the darkest
                # shades to ramp[1] rather than collapsing them into index 0.
                gray = max(0, min(255, int(buffers.grayscale[sy][sx])))
                glyph = max(1, min(len(ramp) - 1,
                                   (gray * len(ramp)) // 256))
                line.append(ramp[glyph])
        lines.append("".join(line))
    encoding = "cp437" if charset == "cp437" else "ascii"
    text_grid = "\n".join(lines) + "\n"
    chr_bytes = "".join(lines).encode(encoding, "strict")
    _check_budgets(budgets, unique_tiles=0, subpalette_count=0,
                   used_color_count=0, total_bytes=len(chr_bytes))
    c_header = _text_header(symbol_prefix, cols, rows, chr_bytes)
    return _finish(
        target_id, "text_grid", encoding, cols, rows, 1, 0, cols * rows, 0,
        [], [], chr_bytes, b"", b"", c_header, text_grid, [], [], [],
        warnings, profile)
