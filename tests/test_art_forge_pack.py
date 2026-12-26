"""ART-FORGE ticket 2: hardware packers, tile dedup and budget gates."""
from __future__ import annotations

import struct
import unittest

from dmk.art import (
    BudgetError,
    DMG_PALETTE,
    GBC_PALETTE,
    SNES_COMPOUND_16,
    DOS_EGA16_PALETTE,
    PaletteSpec,
    PackBudgets,
    RenderBuffers,
    deduplicate_tiles,
    encode_tile_2bpp,
    encode_tile_4bpp,
    pack_render,
    resolve_pack_format,
)


def make_buffers(width=16, height=16, *, dither="none", fg=None):
    """A deterministic 2-tone frame with a simple foreground block."""
    if fg is None:
        fg = lambda x, y: 0 <= x < width // 2 and 0 <= y < height // 2
    def shade(x, y):
        return (60, 70, 90) if (x + y) % 2 else (200, 190, 160)
    return RenderBuffers(
        width=width, height=height,
        rgb=[[shade(x, y) if fg(x, y) else (5, 6, 7) for x in range(width)]
             for y in range(height)],
        normals=[[None for _ in range(width)] for _ in range(height)],
        depth=[[None for _ in range(width)] for _ in range(height)],
        materials=[[("stone" if fg(x, y) else None) for x in range(width)]
                   for y in range(height)],
        steps=[[0 for _ in range(width)] for _ in range(height)],
        grayscale=[[120 if fg(x, y) else 6 for x in range(width)]
                   for y in range(height)],
        foreground_count=sum(fg(x, y) for y in range(height) for x in range(width)),
        dither_mode=dither, bg_color=(5, 6, 7),
    )


def platform(pid="gameboy", *, width=160, height=144, ui="tilemap",
             art="gb-dmg", **extra):
    return {"id": pid, "profile": pid,
            "display": {"width": width, "height": height,
                        "max_colors": 16, "ui_paradigm": ui},
            "artifacts": [{"format": art}], **extra}


class EncoderTests(unittest.TestCase):
    def test_2bpp_exact_bytes(self):
        tile = [[(x + y) % 4 for x in range(8)] for y in range(8)]
        data = encode_tile_2bpp(tile)
        self.assertEqual(len(data), 16)
        for y in range(8):
            self.assertEqual(data[2 * y], sum(((x + y) & 1) << (7 - x)
                                              for x in range(8)))
            self.assertEqual(data[2 * y + 1], sum((((x + y) >> 1) & 1) << (7 - x)
                                                  for x in range(8)))

    def test_4bpp_exact_bytes(self):
        tile = [[(x * 2 + y) % 16 for x in range(8)] for y in range(8)]
        data = encode_tile_4bpp(tile)
        self.assertEqual(len(data), 32)
        for y in range(8):
            for x in range(8):
                v = (x * 2 + y) % 16
                bit = 7 - x
                self.assertEqual((data[2 * y] >> bit) & 1, v & 1)
                self.assertEqual((data[2 * y + 1] >> bit) & 1, (v >> 1) & 1)
                self.assertEqual((data[16 + 2 * y] >> bit) & 1, (v >> 2) & 1)
                self.assertEqual((data[16 + 2 * y + 1] >> bit) & 1, (v >> 3) & 1)

    def test_encoder_validation(self):
        for enc, bad in ((encode_tile_2bpp, 4), (encode_tile_4bpp, 16)):
            with self.subTest(enc=enc.__name__):
                with self.assertRaises(ValueError):
                    enc([[0] * 8 for _ in range(8)] + [[0] * 8])
                tile = [[0] * 8 for _ in range(8)]
                tile[3][2] = bad
                with self.assertRaises(ValueError):
                    enc(tile)


class DedupTests(unittest.TestCase):
    def test_8x8_dedup_row_major(self):
        a = tuple([0] * 8 for _ in range(8))
        b = tuple([1] * 8 for _ in range(8))
        width, height = 16, 16
        indexed = [[0 if x < 8 else 1 for x in range(width)]
                   for _ in range(height)]
        tiles, indices, cols, rows = deduplicate_tiles(indexed)
        self.assertEqual(len(tiles), 2)
        self.assertEqual(indices, [0, 1, 0, 1])
        self.assertEqual((cols, rows), (2, 2))

    def test_16x16_tl_tr_bl_br_order(self):
        grid = [[0] * 32 for _ in range(32)]
        tl = tuple(0 for _ in range(64))
        other = tuple(1 for _ in range(64))
        # top-left 8x8 = 1, top-right = 2, bottom-left = 3, bottom-right = 0
        for y in range(8):
            for x in range(8):
                grid[y][x] = 1
                grid[y][8 + x] = 2
            for x in range(8):
                grid[8 + y][x] = 3
                grid[8 + y][8 + x] = 0
        tiles, indices, cols, rows = deduplicate_tiles(grid, 16)
        self.assertEqual((cols, rows), (2, 2))
        self.assertEqual(len(indices), 4 * cols * rows)
        # Verify exact subtiles in [TL, TR, BL, BR] order.
        sub = lambda v: tuple(v for _ in range(64))
        self.assertEqual(tiles[indices[0]], sub(1))
        self.assertEqual(tiles[indices[1]], sub(2))
        self.assertEqual(tiles[indices[2]], sub(3))
        self.assertEqual(tiles[indices[3]], sub(0))
        self.assertEqual(len(tiles), 4)

    def test_subpalette_agnostic_reuse(self):
        # Same 8x8 local indices appearing twice are one CHR slot.
        grid = [[0] * 16 for _ in range(8)]
        for row in grid:
            row[8:] = [0] * 8
        tiles, indices, _c, _r = deduplicate_tiles(grid)
        self.assertEqual(len(tiles), 1)
        self.assertEqual(indices, [0, 0])

    def test_bad_dimensions(self):
        for grid, ts in ((([0] * 8 for _ in range(8)) and [[0] * 8], 3),
                         ([], 8), ([[0] * 9], 8), ([[0] * 8] * 3, 8)):
            with self.subTest(ts=ts), self.assertRaises(ValueError):
                deduplicate_tiles(grid, ts)


class FormatTests(unittest.TestCase):
    def test_all_formats(self):
        cases = (
            (platform(ui="tilemap", art="gb-dmg"), "gb-2bpp"),
            (platform(ui="tilemap", art="gb-cgb"), "gbc-2bpp"),
            (platform(ui="tilemap", art="snes-lorom"), "snes-4bpp"),
            (platform(ui="bitmap"), "bitmap"),
            (platform(ui="text_grid"), "text_grid"),
            (platform(ui="block_form"), "text_grid"),
        )
        for pf, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(resolve_pack_format(pf), expected)
        self.assertEqual(resolve_pack_format({}, "bitmap"), "bitmap")
        with self.assertRaises(ValueError):
            resolve_pack_format({}, "nope")

    def test_unsupported_ui(self):
        for ui in ("window_gui", "line_printer", "vector", "segment_lcd",
                   "mystery"):
            with self.subTest(ui=ui), self.assertRaises(ValueError):
                resolve_pack_format(platform(ui=ui))


class PackTests(unittest.TestCase):
    def assert_report_keys(self, artifact):
        self.assertEqual(set(artifact.report), {
            "target_id", "profile", "format", "encoding", "width", "height",
            "tile_size", "unique_tiles", "total_cells", "subpalette_count",
            "chr_bytes", "tilemap_bytes", "palette_bytes", "used_color_count",
            "warnings"})

    def test_gb_bayer_and_plain_background(self):
        pf = platform()
        plain = pack_render(make_buffers(dither="none"), pf)
        dithered = pack_render(make_buffers(dither="bayer2x2"), pf)
        self.assertEqual(plain.palette_bytes, b"\xe4")
        self.assertIn("#define ART_BGP 0xE4U", plain.c_header)
        self.assertIn("#ifndef ART_ASSETS_H", plain.c_header)
        self.assertIn("#endif /* ART_ASSETS_H */", plain.c_header)
        self.assertEqual(plain.format, "gb-2bpp")
        self.assertEqual(plain.encoding, None)
        self.assertEqual(len(plain.tilemap_indices), 4)
        self.assertEqual(plain.subpalette_count, 1)
        self.assertEqual(len(plain.indexed_pixels), 16)
        for x in range(16):
            self.assertEqual(plain.indexed_pixels[15][x], 0)
            self.assertEqual(plain.quantized_rgb[15][x], DMG_PALETTE.colors[0])
        self.assertIn(DMG_PALETTE.colors[0], plain.used_colors)
        # Dither toggling changes some foreground indices but never background.
        self.assertTrue(any(plain.indexed_pixels[y][x] != dithered.indexed_pixels[y][x]
                            for y in range(8) for x in range(8)))
        self.assert_report_keys(plain)

    def test_gb_custom_palette_legality(self):
        pf = platform(palette={
            "source": "measured", "max_on_screen": 4, "tolerance": 0,
            "colors": ["#000000", "#555555", "#aaaaaa", "#ffffff"],
        })
        buffers = make_buffers(fg=lambda x, y: True)
        buffers.rgb = [[(0, 0, 0) if x % 2 else (85, 85, 85)
                        for x in range(16)] for _ in range(16)]
        art = pack_render(buffers, pf)
        self.assertEqual(len(art.quantized_rgb), 16)
        self.assertEqual(len(art.quantized_rgb[0]), 16)
        self.assertLessEqual(len(art.used_colors), 4)

    def test_gbc_16px_subpalette_alignment(self):
        pf = platform(ui="tilemap", art="gb-cgb")
        buffers = make_buffers(32, 32, fg=lambda x, y: x % 16 < 8)
        art = pack_render(buffers, pf, tile_size=16)
        self.assertEqual(art.format, "gbc-2bpp")
        self.assertEqual(art.tile_size, 16)
        self.assertEqual(art.total_cells, 4)
        self.assertEqual(len(art.tilemap_indices), 16)
        self.assertEqual(len(art.tile_subpalettes), len(art.tilemap_indices))
        self.assertEqual(len(art.palette_bytes), 2 * len(GBC_PALETTE.colors))
        self.assertIn("static const uint8_t ART_ATTR[]", art.c_header)
        self.assertIn("static const uint16_t ART_PAL[]", art.c_header)
        self.assert_report_keys(art)

    def test_snes_4bpp_16px(self):
        pf = platform(ui="tilemap", art="snes-lorom")
        buffers = make_buffers(32, 32)
        art = pack_render(buffers, pf, tile_size=16)
        self.assertEqual(art.format, "snes-4bpp")
        self.assertEqual(len(art.tilemap_indices), 16)
        self.assertTrue(all(sp < 8 for sp in art.tile_subpalettes))
        self.assertEqual(len(art.tilemap_bytes), 2 * 16)
        self.assertEqual(len(art.palette_bytes), 2 * len(SNES_COMPOUND_16.colors))
        self.assertIn("static const uint16_t ART_MAP[]", art.c_header)
        self.assert_report_keys(art)

    def test_bitmap_rgb24(self):
        pf = platform(ui="bitmap")
        art = pack_render(make_buffers(8, 8), pf)
        self.assertEqual(art.format, "bitmap")
        self.assertEqual(art.tile_size, 1)
        self.assertEqual(art.total_cells, 64)
        self.assertEqual(art.unique_tiles, 0)
        self.assertEqual(art.subpalette_count, 1)
        self.assertEqual(len(art.chr_bytes), 64)
        self.assertEqual(art.palette_bytes, bytes(
            c for rgb in DOS_EGA16_PALETTE.colors for c in rgb))
        self.assertTrue(art.used_colors)
        self.assertIn("static const uint8_t ART_PIXELS[]", art.c_header)

    def test_text_grid_ascii_cp437(self):
        for charset, encoding in (("ascii", "ascii"),
                                  ("ascii-upper", "ascii"),
                                  ("cp437", "cp437")):
            pf = platform(ui="text_grid")
            pf["display"].update(columns=8, rows=4, charset=charset)
            with self.subTest(charset=charset):
                art = pack_render(make_buffers(8, 8), pf)
                self.assertEqual(art.encoding, encoding)
                self.assertEqual(len(art.chr_bytes), 32)
                self.assertIsNotNone(art.text_grid)
                assert art.text_grid is not None
                self.assertEqual(len(art.text_grid.splitlines()), 4)
                self.assertEqual(art.width, 8)
                self.assertEqual(art.height, 4)
                self.assertEqual(art.total_cells, 32)
                self.assertEqual(art.indexed_pixels, [])
                self.assertEqual(art.report["encoding"], encoding)
                self.assertEqual(art.tilemap_bytes, b"")
                self.assertIn("#define ART_COLS 8U", art.c_header)
                self.assertIn("static const uint8_t ART_SCREEN[]", art.c_header)
                self.assert_report_keys(art)

    def test_text_grid_unsupported_charset(self):
        pf = platform(ui="text_grid")
        pf["display"].update(columns=8, rows=4)
        for charset in ("petscii", "atascii", "zx81", "teletext", "other"):
            with self.subTest(charset=charset), self.assertRaises(ValueError):
                bad = dict(pf)
                bad["display"] = {**pf["display"], "charset": charset}
                pack_render(make_buffers(8, 8), bad)

    def test_bad_dimensions_valueerror_not_indexerror(self):
        pf = platform()
        buffers = make_buffers(17, 16, fg=lambda x, y: x < 4)
        with self.assertRaises(ValueError):
            pack_render(buffers, pf)

    def test_missing_display_keys(self):
        with self.assertRaises(ValueError):
            pack_render(make_buffers(8, 8), {"id": "x", "display": {},
                                             "artifacts": [{"format": "gb-dmg"}]})


    def test_malformed_platform_mappings(self):
        with self.assertRaises(ValueError):
            resolve_pack_format({"display": "tilemap"})
        with self.assertRaises(ValueError):
            resolve_pack_format({"display": {"ui_paradigm": "tilemap"},
                                 "artifacts": [None]})
        with self.assertRaises(ValueError):
            resolve_pack_format({"display": {"ui_paradigm": "tilemap"},
                                 "artifacts": "gb-dmg"})
        with self.assertRaises(ValueError):
            pack_render(make_buffers(8, 8), "not-a-mapping", fmt="bitmap")

    def test_gbc_16px_attr_is_row_major(self):
        pf = platform(ui="tilemap", art="gb-cgb")
        buffers = make_buffers(32, 32, fg=lambda x, y: x % 16 < 8)
        art = pack_render(buffers, pf, tile_size=16)
        # SNES-style cell-major subpalette list stays in [TL,TR,BL,BR] order,
        # but the emitted GBC ATTR array must be row-major 8x8 (hardware map).
        attr_start = art.c_header.index("static const uint8_t ART_ATTR[]")
        attr_end = art.c_header.index("static const uint16_t ART_PAL[]")
        attr_values = [int(v.strip().rstrip("U"), 16) for line in
                       art.c_header[attr_start:attr_end].splitlines()
                       for v in line.split("{")[-1].split("}")[0].split(",")
                       if v.strip().startswith("0x")]
        self.assertEqual(len(attr_values), 16)
        ts = art.tile_subpalettes
        self.assertEqual(attr_values, [ts[0], ts[0], ts[4], ts[4],
                                       ts[4], ts[4], ts[0], ts[0],
                                       ts[8], ts[8], ts[12], ts[12],
                                       ts[12], ts[12], ts[8], ts[8]])


    def test_gbc_16px_attr_distinct_subpalettes(self):
        pf = platform(ui="tilemap", art="gb-cgb")
        colors = []
        for sp in range(4):
            colors.append((0, 0, 0))
            colors += [(100 * sp + v, 100 * sp + v, 100 * sp + v)
                       for v in (20, 60, 100)]
        pal = PaletteSpec("four-subpalettes", tuple(colors), transparent_index=0)
        b = make_buffers(32, 32, fg=lambda x, y: True)
        for y in range(32):
            for x in range(32):
                sp = (2 if y >= 16 else 0) + (1 if x >= 16 else 0)
                b.rgb[y][x] = colors[4 * sp + 1]
                b.grayscale[y][x] = 20 * sp + 20
        art = pack_render(b, pf, tile_size=16, palette=pal,
                          budgets=PackBudgets(max_colors=1000))
        self.assertEqual(art.tile_subpalettes,
                         [0] * 4 + [1] * 4 + [2] * 4 + [3] * 4)
        attr_start = art.c_header.index("static const uint8_t ART_ATTR[]")
        attr_end = art.c_header.index("static const uint16_t ART_PAL[]")
        attr_values = [int(v.strip().rstrip("U"), 16) for line in
                       art.c_header[attr_start:attr_end].splitlines()
                       for v in line.split("{")[-1].split("}")[0].split(",")
                       if v.strip().startswith("0x")]
        self.assertEqual(attr_values, [0, 0, 1, 1, 0, 0, 1, 1,
                                       2, 2, 3, 3, 2, 2, 3, 3])


    def test_map_entry_count_and_warning(self):
        pf = platform()
        art = pack_render(make_buffers(16, 16), pf, tile_size=16)
        self.assertEqual(art.total_cells, 1)
        self.assertEqual(art.map_entry_count, len(art.tilemap_indices))
        self.assertEqual(art.map_entry_count, 4)
        self.assertEqual(len(art.tilemap_bytes), 4)
        self.assertTrue(any("map_entry_count" in w for w in art.warnings))
        plain = pack_render(make_buffers(16, 16), pf)
        self.assertEqual(plain.map_entry_count, plain.total_cells)
        self.assertFalse(any("map_entry_count" in w for w in plain.warnings))

    def test_empty_or_malformed_text_buffers(self):
        pf = platform(ui="text_grid")
        pf["display"].update(columns=8, rows=4)
        empty = make_buffers(0, 0)
        with self.assertRaises(ValueError):
            pack_render(empty, pf)
        ragged = make_buffers(8, 8)
        ragged.grayscale[0] = ragged.grayscale[0][:-1]
        with self.assertRaises(ValueError):
            pack_render(ragged, pf)
        pf["display"].update(columns=0, rows=4)
        with self.assertRaises(ValueError):
            pack_render(make_buffers(8, 8), pf)

    def test_text_grid_ramp_full_range(self):
        pf = platform(ui="text_grid")
        pf["display"].update(columns=4, rows=1, charset="cp437")
        b = make_buffers(4, 1, fg=lambda x, y: True)
        b.grayscale = [[1, 128, 200, 255]]
        art = pack_render(b, pf)
        assert art.text_grid is not None
        self.assertEqual(art.text_grid.splitlines()[0], "░▒▓█")

    def test_budget_gates_across_formats(self):
        b = make_buffers(8, 8)
        limits = PackBudgets(max_tiles=0, max_subpalettes=0,
                             max_colors=0, max_bytes=1)
        with self.assertRaises(BudgetError):
            pack_render(b, platform(), budgets=limits)
        with self.assertRaises(BudgetError):
            pack_render(b, platform(ui="bitmap"), budgets=limits)
        pf = platform(ui="text_grid")
        pf["display"].update(columns=8, rows=4)
        with self.assertRaises(BudgetError):
            pack_render(b, pf, budgets=limits)


    def test_snes_tile_limit_isolated(self):
        # A high-entropy 288x288 frame yields >1024 unique 8x8 CHR tiles;
        # colour/subpalette budgets are relaxed so the only failing gate is
        # the SNES 1024-tile VRAM limit.
        pf = platform(ui="tilemap", art="snes-lorom", width=512, height=512)
        b = make_buffers(288, 288, fg=lambda x, y: True)
        import random
        rng = random.Random(7)
        for row in b.rgb:
            for x in range(len(row)):
                row[x] = (0, 0, 0) if rng.getrandbits(1) else (255, 255, 255)
        with self.assertRaisesRegex(BudgetError, "exceed SNES limit of 1024"):
            pack_render(b, pf, budgets=PackBudgets(max_colors=100000,
                                                   max_subpalettes=100))

    def test_snes_16px_cell_has_single_subpalette(self):
        # SNES subpalettes are 16 colours each; four distinct quadrant
        # colours live in four different 16-colour blocks.
        colors = []
        for sp in range(4):
            colors += [(0, 0, 0)]
            colors += [(1000 + 100 * sp + v,) * 3 for v in range(1, 16)]
        pal = PaletteSpec("four-subpalettes", tuple(colors), transparent_index=0)
        pf = platform(ui="tilemap", art="snes-lorom")
        b = make_buffers(32, 32, fg=lambda x, y: True)
        for y in range(32):
            for x in range(32):
                sp = (2 if y >= 16 else 0) + (1 if x >= 16 else 0)
                b.rgb[y][x] = colors[16 * sp + 1]
        art = pack_render(b, pf, tile_size=16, palette=pal,
                          budgets=PackBudgets(max_colors=1000))
        # Each 16x16 cell's four 8x8 entries denote one hardware palette.
        self.assertEqual(art.tile_subpalettes,
                         [0] * 4 + [1] * 4 + [2] * 4 + [3] * 4)


class BudgetTests(unittest.TestCase):
    def test_empty_palette(self):
        with self.assertRaises(ValueError):
            pack_render(make_buffers(8, 8), platform(),
                        palette=PaletteSpec("empty", ()))

    def test_each_budget(self):
        pf = platform()
        b = make_buffers(8, 8)
        for limit in (PackBudgets(max_tiles=0),
                      PackBudgets(max_subpalettes=0),
                      PackBudgets(max_colors=0),
                      PackBudgets(max_bytes=1)):
            with self.subTest(limit=limit), self.assertRaises(BudgetError):
                pack_render(b, pf, budgets=limit)

    def test_text_grid_max_bytes(self):
        pf = platform(ui="text_grid")
        pf["display"].update(columns=8, rows=4)
        with self.assertRaises(BudgetError):
            pack_render(make_buffers(8, 8), pf, budgets=PackBudgets(max_bytes=4))

    def test_oversize(self):
        pf = platform(width=8, height=8)
        b = make_buffers(16, 16)
        with self.assertRaises(BudgetError):
            pack_render(b, pf)
        art = pack_render(b, pf, allow_oversize=True)
        self.assertEqual(len(art.warnings), 1)
        self.assertEqual(art.report["warnings"], art.warnings)

    def test_bitmap_too_many_colors(self):
        colors = tuple((i, 0, 0) for i in range(257))
        with self.assertRaises(BudgetError):
            pack_render(make_buffers(8, 8), platform(ui="bitmap"),
                        palette=PaletteSpec("big", colors))

    def test_gb_subpalette_count(self):
        with self.assertRaises(BudgetError):
            pack_render(make_buffers(8, 8), platform(),
                        palette=PaletteSpec("eight", ((0, 0, 0),) * 8))

    def test_snes_tile_limit(self):
        pf = platform(ui="tilemap", art="snes-lorom")
        # Force >1024 unique tiles via a big frame; use a huge budget for other gates.
        b = make_buffers(288, 288, fg=lambda x, y: (x * 31 + y * 17) % 7 == 0)
        with self.assertRaises(BudgetError):
            pack_render(b, pf, budgets=PackBudgets(max_colors=1000))

    def test_frame_colours_legal_pass_and_fail(self):
        pf = platform(palette={
            "source": "measured", "max_on_screen": 1, "tolerance": 0,
            "colors": ["#000000", "#555555", "#aaaaaa", "#ffffff"],
        })
        # A fully-foreground frame quantizes two distinct colours, but the
        # profile's max_on_screen is 1, so frame_colours_legal must reject it.
        b3 = make_buffers(8, 8, fg=lambda x, y: True)
        b3.rgb = [[(0, 0, 0) if x < 4 else (255, 255, 255)
                   for x in range(8)] for _ in range(8)]
        with self.assertRaises(BudgetError):
            pack_render(b3, pf)
        b = make_buffers(8, 8, fg=lambda x, y: True)
        b.rgb = [[(0, 0, 0) for _ in range(8)] for _ in range(8)]
        art = pack_render(b, pf)
        self.assertGreaterEqual(len(art.used_colors), 1)
        pf_bad = dict(pf)
        pf_bad["palette"] = {**pf["palette"], "max_on_screen": 2,
                              "sets": [{"colors": ["#000000", "#ffffff"]}],
                              "free": 0}
        b2 = make_buffers(8, 8, fg=lambda x, y: True)
        b2.rgb = [[(0, 0, 0) if x < 4 else (255, 255, 255)
                   for x in range(8)] for _ in range(8)]
        # Both palette colours fit one set with max_on_screen == 2.
        pack_render(b2, pf_bad)

    def test_active_area_palette(self):
        pf = platform(palette={
            "source": "measured", "max_on_screen": 1, "tolerance": 0,
            "active_area": {"x": 0, "y": 0, "w": 8, "h": 8},
            "colors": ["#000000", "#555555", "#aaaaaa", "#ffffff"],
        })
        b = make_buffers(8, 8, fg=lambda x, y: True)
        b.rgb = [[(0, 0, 0) for _ in range(8)] for _ in range(8)]
        pack_render(b, pf)

    def test_invalid_symbol_prefix(self):
        with self.assertRaises(ValueError):
            pack_render(make_buffers(8, 8), platform(), symbol_prefix="1bad")


def c_header_array(header, ctype, name):
    """Parse a `static const <ctype> <name>[] = { ... };` block into ints."""
    marker = f"static const {ctype} {name}[] = {{"
    start = header.index(marker) + len(marker)
    end = header.index("};", start)
    body = header[start:end]
    return [int(v.strip().rstrip("Uu"), 16)
            for v in body.split(",") if v.strip().startswith("0x")]


class HeaderWordTests(unittest.TestCase):
    """ART-FORGE close-1: uint16_t arrays hold LE words, not individual bytes."""

    def test_snes_map_and_pal_are_le_words(self):
        pf = platform(ui="tilemap", art="snes-lorom")
        for tile_size in (8, 16):
            with self.subTest(tile_size=tile_size):
                art = pack_render(make_buffers(32, 32), pf,
                                  tile_size=tile_size)
                map_words = c_header_array(art.c_header, "uint16_t", "ART_MAP")
                pal_words = c_header_array(art.c_header, "uint16_t", "ART_PAL")
                self.assertEqual(len(map_words), len(art.tilemap_bytes) // 2)
                self.assertEqual(len(pal_words), len(art.palette_bytes) // 2)
                self.assertEqual(map_words, list(struct.unpack(
                    f"<{len(art.tilemap_bytes) // 2}H", art.tilemap_bytes)))
                self.assertEqual(pal_words, list(struct.unpack(
                    f"<{len(art.palette_bytes) // 2}H", art.palette_bytes)))
                self.assertEqual(len(map_words), len(art.tilemap_indices))

    def test_snes_map_subpalette_bits_stay_in_one_word(self):
        """idx | (sp << 10) must be a single uint16_t, never split in two."""
        from dmk.art.pack import _tiles_to_header
        tilemap = b"".join(struct.pack("<H", idx | (sp << 10))
                           for idx, sp in ((1, 3), (2, 7), (0x3FF, 1)))
        palette = struct.pack("<HH", 0x1062, 0x7FFF)
        header = _tiles_to_header("ART", "snes-4bpp", 8, 8, 1, b"\x00" * 32,
                                  tilemap, palette_bytes=palette)
        self.assertEqual(c_header_array(header, "uint16_t", "ART_MAP"),
                         [0x0C01, 0x1C02, 0x07FF])
        self.assertEqual(c_header_array(header, "uint16_t", "ART_PAL"),
                         [0x1062, 0x7FFF])
        self.assertIn("static const uint16_t ART_MAP[]", header)
        with self.assertRaises(ValueError):
            _tiles_to_header("ART", "gbc-2bpp", 8, 8, 1, b"\x00" * 16,
                             b"\x00", palette_bytes=b"\x01")

    def test_gbc_pal_is_le_words(self):
        pf = platform(ui="tilemap", art="gb-cgb")
        art = pack_render(make_buffers(32, 32, fg=lambda x, y: x % 16 < 8),
                          pf, tile_size=16)
        words = c_header_array(art.c_header, "uint16_t", "ART_PAL")
        self.assertEqual(len(words), len(art.palette_bytes) // 2)
        self.assertEqual(len(words), len(GBC_PALETTE.colors))
        self.assertEqual(words, list(struct.unpack(
            f"<{len(art.palette_bytes) // 2}H", art.palette_bytes)))

    def test_uint8_arrays_unchanged(self):
        pf = platform(ui="bitmap")
        art = pack_render(make_buffers(8, 8), pf)
        pixels = c_header_array(art.c_header, "uint8_t", "ART_PIXELS")
        self.assertEqual(pixels, list(art.chr_bytes))


if __name__ == "__main__":
    unittest.main()
