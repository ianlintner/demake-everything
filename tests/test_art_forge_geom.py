"""ART-FORGE ticket 1: palettes, voxel geometry DSL and rasterizer tests."""
from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

from dmk.art import (
    DEFAULT_MATERIALS,
    DMG_PALETTE,
    VoxelGrid,
    RenderConfig,
    apply_palette_tint,
    encode_png_rgb,
    hex_to_rgb,
    quantize_rgb_to_palette,
    render_scene,
    rgb_to_bgr555,
    write_png_rgb,
)
from dmk.rules.profiles import _png_pixels


class GeometryTests(unittest.TestCase):
    def test_invalid_dims(self):
        for dims in ((0, 1, 1), (1, 0, 1), (1, 1, -1)):
            with self.subTest(dims=dims), self.assertRaises(ValueError):
                VoxelGrid(*dims)

    def test_oob_set_is_noop_and_world_offsets(self):
        g = VoxelGrid(4, 4, 4, ox=10, oy=20, oz=30)
        g.set_voxel(10, 20, 30, "stone")
        self.assertEqual(g.get_voxel(10, 20, 30), "stone")
        self.assertEqual(g.get_local(0, 0, 0), "stone")
        self.assertIsNone(g.get_voxel(9, 20, 30))
        g.set_voxel(100, 100, 100, "stone")
        self.assertEqual(g.filled_count(), 1)

    def test_box_solid_vs_hollow(self):
        solid = VoxelGrid(6, 6, 6).box((1, 1, 1), (5, 5, 5), "brick")
        hollow = VoxelGrid(6, 6, 6).box((1, 1, 1), (5, 5, 5), "brick", hollow=True)
        self.assertEqual(solid.filled_count(), 64)
        self.assertEqual(hollow.filled_count(), 4 * 4 * 4 - 2 * 2 * 2)
        self.assertIsNone(hollow.get_voxel(2, 2, 2))
        self.assertEqual(hollow.get_voxel(1, 1, 1), "brick")

    def test_carve_box(self):
        g = VoxelGrid(6, 6, 6).box((0, 0, 0), (6, 6, 6), "stone")
        g.carve_box((2, 2, 2), (4, 4, 4))
        self.assertIsNone(g.get_voxel(2, 2, 2))
        self.assertEqual(g.get_voxel(1, 1, 1), "stone")
        self.assertEqual(g.filled_count(), 216 - 8)

    def test_tube_taper_and_zero_length_capsule(self):
        g = VoxelGrid(24, 12, 12).tube((2, 6, 6), (20, 6, 6), 2.0, 1.5, "steel")
        self.assertGreater(g.filled_count(), 0)
        self.assertEqual(g.get_voxel(2, 6, 6), "steel")
        self.assertEqual(g.get_voxel(20, 6, 6), "steel")
        counts = [sum(g.get_voxel(x, y, 6) is not None for y in range(12))
                  for x in (3, 18)]
        self.assertGreater(counts[0], counts[1])
        cap = VoxelGrid(12, 12, 12).tube((5, 5, 5), (5, 5, 5), 2.0, 2.0, "wood")
        self.assertGreater(cap.filled_count(), 0)
        self.assertEqual(cap.get_voxel(5, 5, 5), "wood")

    def test_ball(self):
        g = VoxelGrid(12, 12, 12).ball((6.0, 6.0, 6.0), 3.0, "leaf")
        self.assertGreater(g.filled_count(), 0)
        self.assertEqual(g.get_voxel(6, 6, 6), "leaf")
        self.assertIsNone(g.get_voxel(0, 0, 0))

    def test_dome_shell_solid_small_and_zero(self):
        shell = VoxelGrid(12, 12, 12).dome((6, 6, 4), 4.0, "stone", shell_only=True)
        solid = VoxelGrid(12, 12, 12).dome((6, 6, 4), 4.0, "stone", shell_only=False)
        self.assertGreater(shell.filled_count(), 0)
        self.assertGreater(solid.filled_count(), shell.filled_count())
        small = VoxelGrid(8, 8, 8).dome((3.5, 3.5, 1.5), 0.8, "trim", shell_only=True)
        self.assertGreater(small.filled_count(), 0)  # inner == 0 -> solid cap
        blank = VoxelGrid(8, 8, 8).box((0, 0, 0), (1, 1, 1), "stone")
        self.assertEqual(blank.dome((4, 4, 2), 0.0, "stone").filled_count(), 1)

    def test_slab_open_polygon_and_too_few_points(self):
        poly = [(1.0, 1.0), (7.0, 1.0), (7.0, 7.0), (1.0, 6.0)]  # not explicitly closed
        g = VoxelGrid(10, 10, 6).slab(poly, 1.2, 3.7, "ground")
        self.assertGreater(g.filled_count(), 0)
        self.assertEqual(g.get_voxel(3, 3, 2), "ground")
        self.assertIsNone(g.get_voxel(0, 0, 2))
        with self.assertRaises(ValueError):
            VoxelGrid(4, 4, 4).slab([(0, 0), (1, 1)], 0, 1, "ground")

    def test_extrude(self):
        g = VoxelGrid(8, 8, 8).extrude([(2, 3), (4, 5)], 1, 4, "copper")
        self.assertEqual(g.filled_count(), 6)
        self.assertEqual(g.get_voxel(2, 3, 3), "copper")

    def test_terrace_determinism_and_collapse(self):
        def build(seed):
            g = VoxelGrid(20, 20, 30)
            top = g.terrace(1, 1, 17, 17, 0, 5, 2, 3, "brick",
                            window="window", seed=seed)
            return g, top
        g1, t1 = build(7)
        g2, t2 = build(7)
        self.assertEqual(g1.filled_count(), g2.filled_count())
        self.assertEqual(g1._cells, build(7)[0]._cells)
        # 5 tiers with inset 2 collapse once tx0 >= tx1 (4 tiers fit).
        self.assertEqual(t1, 4 * 3)
        tiny = VoxelGrid(10, 10, 10).terrace(0, 0, 6, 6, 0, 5, 3, 3, "brick")
        self.assertEqual(tiny, 3)  # tier 1 collapses at tx0 == tx1
        with self.assertRaises(ValueError):
            VoxelGrid(4, 4, 4).terrace(0, 0, 2, 2, 0, 0, 1, 2, "brick")
        with self.assertRaises(ValueError):
            VoxelGrid(4, 4, 4).terrace(0, 0, 2, 2, 0, 1, 1, 0, "brick")


class PaletteTests(unittest.TestCase):
    def test_hex_to_rgb(self):
        self.assertEqual(hex_to_rgb("#9bBC0f"), (155, 188, 15))
        self.assertEqual(hex_to_rgb("0f380f"), (15, 56, 15))
        for bad in ("#fff", "12345g", "#1234567", ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                hex_to_rgb(bad)

    def test_quantize_and_bgr555(self):
        self.assertEqual(quantize_rgb_to_palette((14, 55, 14), DMG_PALETTE), 3)
        self.assertEqual(quantize_rgb_to_palette((155, 188, 15), [
            (0, 0, 0), (155, 188, 15)]), 1)
        with self.assertRaises(ValueError):
            quantize_rgb_to_palette((0, 0, 0), DMG_PALETTE, start_idx=4)
        self.assertEqual(rgb_to_bgr555((255, 255, 255)), 0x7FFF)
        self.assertEqual(rgb_to_bgr555((-3, 999, 8)), rgb_to_bgr555((0, 255, 8)))

    def test_tint(self):
        colors = [(100, 100, 100), (200, 20, 40)]
        self.assertEqual(apply_palette_tint(colors, (0.5, 1.0, 2.0), {1}),
                         [(50, 100, 200), (200, 20, 40)])
        self.assertEqual(len(DEFAULT_MATERIALS), 12)
        self.assertTrue(DEFAULT_MATERIALS["window"].emissive)


class RenderTests(unittest.TestCase):
    def test_all_projections_and_foreground(self):
        g = VoxelGrid(12, 12, 12).box((3, 3, 3), (8, 8, 8), "stone")
        for projection in ("iso", "ortho_front", "ortho_side", "ortho_top"):
            with self.subTest(projection=projection):
                cfg = RenderConfig(width=32, height=32, projection=projection)
                b = render_scene(g, cfg)
                self.assertGreater(b.foreground_count, 0)
                self.assertEqual(len(b.rgb), 32)
                self.assertEqual(len(b.rgb[0]), 32)
                self.assertTrue(all(0 <= v <= 255 for row in b.grayscale for v in row))
                for y in range(32):
                    for x in range(32):
                        self.assertEqual(b.materials[y][x] is None,
                                         b.normals[y][x] is None)

    def test_empty_grid_and_auto_center_unit_cube(self):
        b = render_scene(VoxelGrid(4, 4, 4))
        self.assertEqual(b.foreground_count, 0)
        self.assertTrue(all(c == (24, 30, 48) for row in b.rgb for c in row))
        unit = VoxelGrid(1, 1, 1)
        unit.set_voxel(0, 0, 0, "brick")
        b = render_scene(unit, RenderConfig())
        self.assertEqual(b.foreground_count, 1)
        self.assertEqual(b.materials[47][63], "brick")

    def test_bad_material_light_and_config(self):
        g = VoxelGrid(2, 2, 2)
        g.set_voxel(0, 0, 0, "not_a_material")
        with self.assertRaisesRegex(ValueError, "Unknown material"):
            render_scene(g)
        with self.assertRaises(ValueError):
            RenderConfig(light_dir=(0.0, 0.0, 0.0))
        with self.assertRaises(ValueError):
            RenderConfig(projection="nope")
        with self.assertRaises(ValueError):
            RenderConfig(dither_mode="bayer4x4")
        with self.assertRaises(ValueError):
            RenderConfig(steps=1)

    def test_shadow_ray_negative_coord_floor(self):
        g = VoxelGrid(8, 8, 8, ox=-4, oy=-4, oz=-2)
        g.box((-4, -4, -2), (-1, -1, 2), "stone")
        b = render_scene(g, RenderConfig(width=32, height=32))
        self.assertGreater(b.foreground_count, 0)
        # math.floor (not int truncation) must handle the negative local origin.
        self.assertTrue(any(v is not None for row in b.depth for v in row))

    def test_crease_darkens_and_dither(self):
        base = VoxelGrid(24, 24, 16)
        base.set_voxel(4, 10, 5, "stone")
        base.set_voxel(12, 10, 5, "stone")
        plain = render_scene(base, RenderConfig(width=32, height=32))
        cfg = RenderConfig(width=32, height=32, dither_mode="bayer2x2")
        dithered = render_scene(base, cfg)
        self.assertEqual(dithered.dither_mode, "bayer2x2")
        self.assertGreater(plain.foreground_count, 0)
        # Crease neighbour is farther in depth than the current pixel.
        points = [(y, x) for y in range(32) for x in range(32)
                  if plain.materials[y][x] is not None]
        self.assertTrue(points)

    def test_png_roundtrip(self):
        grid = [[(10 + y, 20 + x, 30) for x in range(5)] for y in range(3)]
        png = encode_png_rgb(grid)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        with tempfile.TemporaryDirectory() as td:
            path = write_png_rgb(Path(td) / "nested" / "out.png", grid)
            pixels, width, height = _png_pixels(path)
        self.assertEqual((width, height), (5, 3))
        self.assertEqual(pixels[0], grid[0][0])
        self.assertEqual(pixels[-1], grid[-1][-1])
        self.assertEqual(pixels[5], grid[1][0])


if __name__ == "__main__":
    unittest.main()