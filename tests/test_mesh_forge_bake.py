"""Mesh Forge ticket 2: deterministic baker, hardware gates and SNES bridge."""
import importlib.util
import json
import math
import struct
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from dmk import mesh as forge
from dmk.art.palettes import rgb_to_bgr555
from dmk.mesh import (BakeResult, MeshBakeOptions, MeshBudgetError, MeshData,
                      TextureImage, bake_gouraud_ao, bake_mesh,
                      build_median_cut_palette, check_mesh, quantize_positions,
                      quantize_texture, read_glb, render_dkc_spritesheet, write_glb)
from dmk.mesh.bake import BAYER_4X4

REPO = Path(__file__).resolve().parent.parent
TOOL = REPO / "tools" / "blender_retro_bake.py"


def glb_json(blob):
    return json.loads(blob[20:20 + struct.unpack_from("<I", blob, 12)[0]])


def decode_4bpp(packed):
    """Independently decode CHR + 8x8 map + BGR555 palette to an indexed image."""
    width, height = packed.width, packed.height
    tiles = [packed.chr_bytes[i:i + 32] for i in range(0, len(packed.chr_bytes), 32)]
    grid = [[0] * width for _ in range(height)]
    for ty in range(height // 8):
        for tx in range(width // 8):
            entry = struct.unpack_from("<H", packed.tilemap_bytes, (ty * (width // 8) + tx) * 2)[0]
            tile = tiles[entry & 0x3FF]
            for y in range(8):
                for x in range(8):
                    bit = 7 - x
                    idx = ((tile[2 * y] >> bit) & 1 | ((tile[2 * y + 1] >> bit) & 1) << 1
                           | ((tile[16 + 2 * y] >> bit) & 1) << 2
                           | ((tile[17 + 2 * y] >> bit) & 1) << 3)
                    grid[ty * 8 + y][tx * 8 + x] = idx
    palette = []
    for i in range(0, len(packed.palette_bytes), 2):
        raw, = struct.unpack_from("<H", packed.palette_bytes, i)
        palette.append(((raw & 31) << 3 | (raw & 31) >> 2,
                        ((raw >> 5) & 31) << 3 | ((raw >> 5) & 31) >> 2,
                        ((raw >> 10) & 31) << 3 | ((raw >> 10) & 31) >> 2))
    return grid, palette


class TestHelpers(unittest.TestCase):
    def test_options_validation(self):
        good = MeshBakeOptions()
        self.assertEqual((good.preset, good.dither, good.symbol_prefix), ("ps1", "bayer4x4", "MESH"))
        for kwargs in ({"preset": "gb"}, {"dither": "none2"}, {"tex_size": 0},
                       {"max_colors": 1}, {"max_colors": 257}, {"max_tris": 0},
                       {"max_tex_bytes": 0}, {"vertex_snap_bits": 3},
                       {"vertex_snap_bits": 17}, {"light_dir": (0, 0, 0)},
                       {"symbol_prefix": "mesh"}, {"symbol_prefix": "1MESH"}):
            with self.assertRaises(ValueError):
                MeshBakeOptions(**kwargs)
        self.assertEqual(MeshBakeOptions(tex_size=32, max_colors=16).tex_size, 32)
        for kwargs in ({"light_dir": (math.nan, 0, 0)},
                       {"light_dir": (math.inf, 0, 0)},
                       {"ambient_sky": (300, 0, 0)},
                       {"ambient_ground": (0, -1, 0)},
                       {"light_dir": (1, 0)}):
            with self.assertRaises(ValueError):
                MeshBakeOptions(**kwargs)

    def test_quantize_positions(self):
        pts = [(0., 0., 0.), (1., 2., 3.), (.5, -1., 2.)]
        snap = quantize_positions(pts, 4)
        self.assertEqual(len(snap), len(pts))
        for bits in (4, 8, 16):
            out = quantize_positions(pts, bits)
            self.assertEqual(out, quantize_positions(pts, bits))
            for p, q in zip(pts, out):
                self.assertLess(abs(p[0] - q[0]), .2)
        self.assertEqual(quantize_positions([], 8), [])
        with self.assertRaises(ValueError):
            quantize_positions(pts, 2)
        # Pin the exact spec formula: normalize into [-1, 1], level = round(
        # (v + 1) * 0.5 * steps), de-normalize back to world scale.
        sample = [(0., 0., 0.), (2., 0., 0.), (1., 3., 0.)]
        for bits in (4, 8, 16):
            steps = (1 << bits) - 1
            half = 1.5  # max span 3 / 2
            center = (1., 1.5, 0.)
            expected = []
            for p in sample:
                snapped = tuple(round(((v - c) / half + 1.) * .5 * steps)
                                / steps * 2. - 1.
                                for v, c in zip(p, center))
                expected.append(tuple(v * half + c for v, c in zip(snapped, center)))
            self.assertEqual(quantize_positions(sample, bits), expected)
        exact = quantize_positions(sample, 4)
        for actual, expected in zip(exact, ((0.1, 0.0, 0.1), (1.9, 0.0, 0.1),
                                            (1.1, 3.0, 0.1))):
            for a, e in zip(actual, expected):
                self.assertAlmostEqual(a, e, places=12)

    def test_gouraud_ao(self):
        positions = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)]
        normals = [(0., 1., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)]
        triangles = [(0, 1, 2), (0, 3, 1)]
        colors = bake_gouraud_ao(positions, normals, triangles,
                                 light_dir=(0., 1., 0.), ambient_sky=(200, 200, 200),
                                 ambient_ground=(20, 20, 20))
        self.assertEqual(len(colors), 4)
        self.assertEqual(colors, bake_gouraud_ao(positions, normals, triangles,
                         light_dir=(0., 1., 0.), ambient_sky=(200, 200, 200),
                         ambient_ground=(20, 20, 20)))
        for color in colors:
            self.assertEqual(color[3], 255)
            self.assertTrue(all(c == forge.snap_rgb555_channel(c) for c in color[:3]))
        self.assertGreater(colors[0][1], colors[1][1])
        tinted = bake_gouraud_ao(positions, normals, triangles,
                                 light_dir=(0., 1., 0.), ambient_sky=(200, 200, 200),
                                 ambient_ground=(20, 20, 20),
                                 base_colors=[(255, 0, 0, 255)] * 4)
        self.assertEqual(tinted[0][0], colors[0][0])
        self.assertLess(tinted[0][1], colors[0][1])

    def test_median_cut_palette(self):
        self.assertEqual(build_median_cut_palette([], 8), [])
        with self.assertRaises(ValueError):
            build_median_cut_palette([(1, 2, 3)], 0)
        pixels = [(x, (x * 3) % 256, 255 - x) for x in range(0, 256, 4)]
        pal = build_median_cut_palette(pixels, 16)
        self.assertLessEqual(len(pal), 16)
        self.assertEqual(pal, build_median_cut_palette(pixels, 16))
        self.assertTrue(all(c == forge.snap_rgb555_channel(c) for rgb in pal for c in rgb))
        self.assertEqual(pal, sorted(pal, key=lambda c: (
            .299 * c[0] + .587 * c[1] + .114 * c[2], c[0], c[1], c[2])))
        self.assertEqual(len(build_median_cut_palette([(7, 9, 11)] * 12, 8)), 1)

    def test_quantize_texture_and_bayer(self):
        tex = TextureImage(8, 8, [[((x * 17 + y * 31) % 256, (x * 29 + y * 43) % 256,
                                    (x * 53 + y * 11) % 256) for x in range(8)]
                                  for y in range(8)])
        for mode in ("none", "bayer4x4"):
            out, palette, used = quantize_texture(tex, tex_size=8, max_colors=16, dither=mode)
            self.assertEqual((out.width, out.height), (8, 8))
            self.assertLessEqual(len(palette), 16)
            self.assertEqual(used, sorted({px for row in out.pixels for px in row}))
            for row in out.pixels:
                for px in row:
                    self.assertIn(px, palette)
        plain, _, _ = quantize_texture(tex, tex_size=8, max_colors=16, dither="none")
        dithered, _, _ = quantize_texture(tex, tex_size=8, max_colors=16, dither="bayer4x4")
        self.assertNotEqual(plain.pixels, dithered.pixels)
        self.assertEqual(BAYER_4X4[0], (0, 8, 2, 10))

    def test_rasterizer_validation(self):
        mesh = forge.load_mesh("builtin:retro_totem")
        with self.assertRaises(ValueError):
            render_dkc_spritesheet(mesh, angles=4)
        with self.assertRaises(ValueError):
            render_dkc_spritesheet(mesh, frame_size=24)
        for size in (32, 48, 64):
            view = render_dkc_spritesheet(mesh, frame_size=size)
            self.assertEqual((view.width, view.height), (size * 4, size * 2))
            self.assertEqual(view.foreground_count,
                             sum(p is not None for row in view.materials for p in row))
            self.assertEqual(view.dither_mode, "none")
            self.assertIsNone(view.sources)
            self.assertGreater(view.foreground_count, size * 4)
            for y in range(view.height):
                for x in range(view.width):
                    if view.materials[y][x] is None:
                        self.assertIsNone(view.normals[y][x])
                        self.assertIsNone(view.depth[y][x])
                        self.assertEqual((view.rgb[y][x], view.steps[y][x], view.grayscale[y][x]),
                                         ((0, 0, 0), 0, 0))
                    else:
                        self.assertEqual(view.materials[y][x], "dkc_mesh")
                        self.assertAlmostEqual(math.hypot(*view.normals[y][x]), 1., places=5)
                        self.assertLessEqual(view.steps[y][x], 3)
                        self.assertEqual(view.grayscale[y][x], round(
                            .299 * view.rgb[y][x][0] + .587 * view.rgb[y][x][1]
                            + .114 * view.rgb[y][x][2]))

    def test_rasterizer_applies_vertex_color_to_textured_mesh(self):
        mesh = forge.load_mesh("builtin:retro_totem")
        self.assertIsNotNone(mesh.texture)
        colors = forge.bake_gouraud_ao(
            mesh.positions, mesh.normals, mesh.indices,
            light_dir=(0.5, 0.8, 0.3), ambient_sky=(200, 210, 230),
            ambient_ground=(30, 30, 40))
        shaded = replace(mesh, colors=colors)
        self.assertIsNotNone(shaded.colors)
        neutral = replace(mesh, colors=[(255, 255, 255, 255)] * mesh.vertex_count)
        plain = render_dkc_spritesheet(neutral)
        tinted = render_dkc_spritesheet(shaded)
        self.assertEqual(tinted.foreground_count, plain.foreground_count)
        differing = sum(tinted.rgb[y][x] != plain.rgb[y][x]
                        for y in range(tinted.height) for x in range(tinted.width))
        self.assertGreater(differing, 32)
        neutral_colors = [(255, 255, 255, 255)] * mesh.vertex_count
        untextured = replace(mesh, texture=None, colors=neutral_colors)
        blue = render_dkc_spritesheet(replace(untextured,
                                              colors=[(16, 64, 240, 255)] * mesh.vertex_count))
        red = render_dkc_spritesheet(replace(untextured,
                                             colors=[(240, 64, 16, 255)] * mesh.vertex_count))
        self.assertGreater(blue.foreground_count, 0)
        self.assertEqual(blue.foreground_count, red.foreground_count)
        sample = next((x, y) for y in range(blue.height) for x in range(blue.width)
                      if blue.materials[y][x] is not None)
        self.assertGreater(blue.rgb[sample[1]][sample[0]][2],
                           blue.rgb[sample[1]][sample[0]][0])
        self.assertGreater(red.rgb[sample[1]][sample[0]][0],
                           red.rgb[sample[1]][sample[0]][2])


class TestBakes(unittest.TestCase):
    def check_snapped(self, mesh, mesh_after=None):
        for target in (mesh, mesh_after) if mesh_after is not None else (mesh,):
            assert target is not None
            for color in target.colors:
                for channel in color[:3]:
                    self.assertEqual(channel, forge.snap_rgb555_channel(channel))
            if target.texture is not None:
                for row in target.texture.pixels:
                    for px in row:
                        self.assertEqual(px, tuple(forge.snap_rgb555_channel(c) for c in px))

    def test_ps1_bakes_and_glb_wrap(self):
        for name in ("lowpoly_crate", "retro_totem"):
            result = bake_mesh(forge.load_mesh("builtin:" + name))
            self.assertIsInstance(result, BakeResult)
            self.assertTrue(result.report["ok"])
            self.assertEqual(result.report["error"], None)
            self.assertLessEqual(result.report["tris"], 800)
            self.assertLessEqual(result.report["used_colors"], 256)
            self.check_snapped(result.mesh)
            doc = glb_json(result.glb_bytes)
            extras = doc["meshes"][0]["extras"]["dmk_mesh"]
            self.assertIs(extras["affine_uv"], True)
            unpacked = read_glb(result.glb_bytes)
            self.assertIs(unpacked.extras["affine_uv"], True)
            self.assertEqual(unpacked.extras, result.mesh.extras)
            self.assertEqual(unpacked.indices, result.mesh.indices)
            self.assertEqual(unpacked.colors, result.mesh.colors)
            self.assertEqual(unpacked.texture.pixels, result.mesh.texture.pixels)
            verified = check_mesh(unpacked, preset="ps1")
            self.assertTrue(verified["ok"], verified["errors"])
            self.assertEqual(verified["tex_bytes"], result.report["tex_bytes"])
            self.assertIsNone(result.report["dkc_snes"])

    def test_ps1_small_texture_parity(self):
        opts = MeshBakeOptions(preset="ps1", tex_size=32, max_colors=32)
        result = bake_mesh(forge.load_mesh("builtin:retro_totem"), opts)
        self.assertEqual(result.mesh.texture.width, 32)
        self.assertLessEqual(result.report["used_colors"], 32)
        verified = check_mesh(read_glb(result.glb_bytes), preset="ps1",
                              max_colors=32)
        self.assertTrue(verified["ok"], verified["errors"])
        self.assertEqual(verified["tex_bytes"], result.report["tex_bytes"])

    def test_clut_billing_boundaries(self):
        from dmk.mesh import compute_texture_bytes
        cases = ((16, 4, 2080), (17, 8, 4608),
                 (16, 4, 8224), (17, 8, 16896), (256, 8, 16896))
        for count, bpp, total in cases:
            size = 64 if total < 8192 else 128
            self.assertEqual(compute_texture_bytes(size, size, count), (bpp, total))
        def ramp(count):
            colors = [((i // 64) * 8, ((i // 8) % 8) * 8, (i % 8) * 8)
                      for i in range(256)]
            self.assertEqual(len({forge.snap_rgb555(c) for c in colors[:count]}), count)
            return colors[:count]

        for count, bpp, total in ((16, 4, 2080), (17, 8, 4608)):
            palette = ramp(count)
            rows = [[palette[i % count] for i in range(y * 64, y * 64 + 64)]
                    for y in range(64)]
            mesh = MeshData("clut", [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                            [(0, 1, 0)] * 3, [(0, 0), (1, 0), (0, 1)],
                            [(255, 255, 255, 255)] * 3, [(0, 1, 2)],
                            TextureImage(64, 64, rows))
            verified = check_mesh(mesh, preset="n64", max_colors=256)
            self.assertEqual(verified["used_colors"], count)
            self.assertEqual((verified["tex_bpp"], verified["tex_bytes"]), (bpp, total))
            if count == 16:
                self.assertTrue(verified["ok"], verified["errors"])
            else:
                self.assertFalse(verified["ok"])
                self.assertTrue(any("exceeds limit" in e for e in verified["errors"]))
        for count, total in ((17, 16896), (256, 16896)):
            palette = ramp(count)
            rows = [[palette[i % count] for i in range(y * 128, y * 128 + 128)]
                    for y in range(128)]
            mesh = MeshData("clut128", [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                            [(0, 1, 0)] * 3, [(0, 0), (1, 0), (0, 1)],
                            [(255, 255, 255, 255)] * 3, [(0, 1, 2)],
                            TextureImage(128, 128, rows))
            verified = check_mesh(mesh, preset="ps1", max_colors=256)
            self.assertEqual(verified["used_colors"], count)
            self.assertEqual(verified["tex_bytes"], total)
            self.assertGreater(total, 16384)
            self.assertFalse(verified["ok"])

    def test_n64_tmem_and_vertex_lighting(self):
        result = bake_mesh(forge.load_mesh("builtin:retro_totem"),
                           MeshBakeOptions(preset="n64"))
        self.assertEqual(result.report["tex_bytes"], 2080)
        self.assertLessEqual(result.report["tex_bytes"], 4096)
        self.assertLessEqual(result.report["used_colors"], 16)
        self.assertEqual(result.mesh.extras["filter_mode"], "n64_3point")
        self.assertGreater(len({c[:3] for c in result.mesh.colors}), 1)
        self.check_snapped(result.mesh)
        self.assertTrue(check_mesh(read_glb(result.glb_bytes), preset="n64")["ok"])
        untextured = MeshData("flat", [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                              [(0, 1, 0)] * 3, [(0, 0), (1, 0), (0, 1)],
                              indices=[(0, 1, 2)])
        bare = bake_mesh(untextured, MeshBakeOptions(preset="n64"))
        self.assertEqual(bare.report["tex_bytes"], 0)
        self.assertTrue(bare.report["has_vertex_colors"])
        self.assertTrue(check_mesh(bare.mesh, preset="n64")["ok"])

    def test_strict_budget_gates(self):
        totem = forge.load_mesh("builtin:retro_totem")
        with self.assertRaises(MeshBudgetError):
            bake_mesh(totem, MeshBakeOptions(max_tris=4))
        for opts in (MeshBakeOptions(preset="n64", tex_size=64, max_colors=256),
                     MeshBakeOptions(preset="n64", tex_size=64, max_colors=256,
                                     max_tex_bytes=4608),
                     MeshBakeOptions(preset="n64", tex_size=128),
                     MeshBakeOptions(preset="ps1", tex_size=16)):
            with self.assertRaises(MeshBudgetError):
                bake_mesh(totem, opts)
        self.assertFalse(check_mesh(totem, preset="n64", max_tex_bytes=4608)["ok"])

    def make_mesh(self, width, height, name="rect"):
        rows = [[(x % 8 * 31, y % 8 * 29, 100) for x in range(width)]
                for y in range(height)]
        return MeshData(name, [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                        [(0, 1, 0)] * 3, [(0, 0), (1, 0), (0, 1)],
                        [(255, 255, 255, 255)] * 3, [(0, 1, 2)],
                        TextureImage(width, height, rows), {"fake": True})

    def test_check_mesh_reads_pixels_not_extras(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as folder:
            path = Path(folder) / "a.glb"
            path.write_bytes(write_glb(self.make_mesh(64, 32)))
            self.assertFalse(check_mesh(path, preset="n64")["ok"])
            path.write_bytes(write_glb(self.make_mesh(128, 128)))
            result = check_mesh(path, preset="n64")
            self.assertFalse(result["ok"])
            self.assertTrue(any("size" in e for e in result["errors"]))
        tampered = self.make_mesh(64, 64)
        tampered.extras = {"used_colors": 1, "max_tris": 100000, "has_vertex_colors": True}
        self.assertFalse(check_mesh(tampered, preset="n64", max_colors=4)["ok"])
        self.assertFalse(check_mesh(tampered, preset="n64", max_tris=0)["ok"])
        self.assertFalse(check_mesh(tampered, preset="n64")["ok"])

    def test_multi_primitive_rejected(self):
        original = write_glb(forge.load_mesh("builtin:lowpoly_crate"))
        json_len = struct.unpack_from("<I", original, 12)[0]
        doc = json.loads(original[20:20 + json_len])
        bin_chunk = original[20 + json_len:]
        first = doc["meshes"][0]["primitives"][0]
        doc["meshes"][0]["primitives"].append(json.loads(json.dumps(first)))
        raw = json.dumps(doc, separators=(",", ":")).encode()
        raw += b" " * (-len(raw) % 4)
        blob = (struct.pack("<4sIII4s", b"glTF", 2, 28 + len(raw) + len(bin_chunk),
                            len(raw), b"JSON") + raw + bin_chunk)
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as folder:
            path = Path(folder) / "multi.glb"
            path.write_bytes(blob)
            with self.assertRaises(ValueError):
                check_mesh(path, preset="ps1")

    def test_low_color_dkc_padding(self):
        mesh = MeshData("flat", [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                        [(0, 1, 0)] * 3, [(0, 0), (1, 0), (0, 1)],
                        indices=[(0, 1, 2)])
        result = bake_mesh(mesh, MeshBakeOptions(preset="dkc"))
        self.assertIsNotNone(result.dkc_packed)
        self.assertEqual(len(result.dkc_packed.used_colors), 16)
        self.assertEqual(len(result.dkc_buffers.materials), 128)


class TestDkcSnesBridge(unittest.TestCase):
    def verify_pack(self, result):
        packed = result.dkc_packed
        buffers = result.dkc_buffers
        assert packed is not None and buffers is not None
        report = result.report["dkc_snes"]
        self.assertIsNotNone(report)
        self.assertEqual(packed.format, "snes-4bpp")
        self.assertEqual((packed.width, packed.height), (256, 128))
        self.assertLessEqual(packed.report["used_color_count"], 16)
        self.assertLessEqual(packed.unique_tiles, 1024)
        self.assertGreaterEqual(packed.unique_tiles, 1)
        self.assertTrue(packed.chr_bytes)
        self.assertEqual(len(packed.chr_bytes) % 32, 0)
        self.assertEqual(len(packed.tilemap_bytes), 1024)
        self.assertEqual(len(packed.palette_bytes), 32)
        self.assertIn("#ifndef MESH_ASSETS_H", packed.c_header)
        self.assertIn("#endif", packed.c_header)
        self.assertTrue(result.dkc_sheet_png.startswith(b"\x89PNG"))
        self.assertEqual(report["angles"], 8)
        self.assertEqual(report["frame_size"], 64)
        grid, palette = decode_4bpp(packed)
        self.assertEqual(len(palette), 16)
        for y in range(128):
            for x in range(256):
                if buffers.materials[y][x] is None:
                    self.assertEqual(grid[y][x], 0, (x, y))
                    self.assertEqual(palette[0], (0, 0, 0))
                else:
                    self.assertNotEqual(grid[y][x], 0, (x, y))
                self.assertEqual(palette[grid[y][x]], packed.quantized_rgb[y][x], (x, y))
        for i, color in enumerate(palette):
            raw = (color[2] >> 3) << 10 | (color[1] >> 3) << 5 | (color[0] >> 3)
            self.assertEqual(rgb_to_bgr555(color), raw)
            self.assertEqual(struct.unpack_from("<H", packed.palette_bytes, 2 * i)[0], raw)

    def test_dkc_totem_views(self):
        result = bake_mesh(forge.load_mesh("builtin:retro_totem"),
                           MeshBakeOptions(preset="dkc"))
        self.verify_pack(result)
        buffers = result.dkc_buffers
        assert buffers is not None
        views = []
        for k in range(8):
            ox, oy = (k % 4) * 64, (k // 4) * 64
            cell = [[buffers.materials[oy + y][ox + x] is not None
                     for x in range(64)] for y in range(64)]
            self.assertIn(True, [p for row in cell for p in row], k)
            views.append(tuple(tuple(row) for row in cell))
        self.assertEqual(len(set(views)), 8)
        # All 8 cells survive the independent indexed decode too.
        grid, _ = decode_4bpp(result.dkc_packed)
        for k in range(8):
            ox, oy = (k % 4) * 64, (k // 4) * 64
            self.assertTrue(any(grid[oy + y][ox + x] != 0
                                for y in range(64) for x in range(64)), k)

    def test_dkc_low_color(self):
        mesh = MeshData("low", [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                        [(0, 1, 0)] * 3, [(0, 0), (1, 0), (0, 1)],
                        indices=[(0, 1, 2)])
        result = bake_mesh(mesh, MeshBakeOptions(preset="dkc"))
        self.verify_pack(result)
        self.assertEqual(len(result.dkc_packed.used_colors), 16)

    def test_dkc_dark_foreground_never_maps_to_transparent(self):
        totem = forge.load_mesh("builtin:retro_totem")
        dark = replace(totem, texture=None,
                       colors=[(1, 1, 1, 255)] * totem.vertex_count)
        result = bake_mesh(dark, MeshBakeOptions(preset="dkc", dither="none"))
        self.verify_pack(result)
        grid, palette = decode_4bpp(result.dkc_packed)
        self.assertEqual(palette[0], (0, 0, 0))
        self.assertTrue(all(color != (0, 0, 0) for color in palette[1:]))
        buffers = result.dkc_buffers
        assert buffers is not None
        self.assertTrue(any(buffers.materials[y][x] is not None
                            and grid[y][x] != 0
                            for y in range(128) for x in range(256)))


class TestBlenderAdapter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("blender_retro_bake", TOOL)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def test_command_without_bpy(self):
        import sys
        self.assertNotIn("bpy", sys.modules)
        command = self.module.build_blender_command("blender", Path("/tmp/in.glb"),
                                                     Path("/tmp/out.glb"), 800)
        self.assertEqual(command[:3], ["blender", "--background", "--python"])
        self.assertEqual(command[-6:], ["--in", "/tmp/in.glb", "--out",
                                        "/tmp/out.glb", "--max-tris", "800"])
        with self.assertRaises(ValueError):
            self.module.build_blender_command("blender", Path("i"), Path("o"), 0)

    def test_missing_binary(self):
        with self.assertRaisesRegex(RuntimeError, "Blender executable not found"):
            bake_mesh(forge.load_mesh("builtin:lowpoly_crate"),
                      MeshBakeOptions(use_blender=True,
                                      blender_bin="/nonexistent/blender-binary"))

    def test_nonexecutable_file_rejected(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as folder:
            fake = Path(folder) / "blender"
            fake.write_text("#!/bin/sh\nexit 0\n")
            fake.chmod(0o644)
            with self.assertRaisesRegex(RuntimeError, "Blender executable not found"):
                bake_mesh(forge.load_mesh("builtin:lowpoly_crate"),
                          MeshBakeOptions(use_blender=True, blender_bin=str(fake)))

    def test_production_uses_shared_command_builder_and_wraps_errors(self):
        from dmk.mesh import bake as bake_mod
        crate = forge.load_mesh("builtin:lowpoly_crate")
        with mock.patch.object(bake_mod, "_blender_command_builder",
                               return_value=self.module.build_blender_command) as builder, \
             mock.patch.object(bake_mod.shutil, "which", return_value="blender"), \
             mock.patch.object(bake_mod.subprocess, "run",
                               side_effect=bake_mod.subprocess.CalledProcessError(3, "blender")):
            with self.assertRaisesRegex(RuntimeError, "Blender bake failed"):
                bake_mesh(crate, MeshBakeOptions(use_blender=True,
                                                  blender_bin="blender", max_tris=12))
        builder.assert_called_once()
        command = builder.return_value
        self.assertIs(command, self.module.build_blender_command)
        with mock.patch.object(bake_mod, "_blender_command_builder",
                               return_value=self.module.build_blender_command), \
             mock.patch.object(bake_mod.shutil, "which", return_value="blender"), \
             mock.patch.object(bake_mod.subprocess, "run", side_effect=OSError("nope")):
            with self.assertRaisesRegex(RuntimeError, "Blender could not be executed"):
                bake_mesh(crate, MeshBakeOptions(use_blender=True, blender_bin="blender"))

    def test_main_parses_only_arguments_after_blender_delimiter(self):
        # Blender's own flags precede `--`; parse_args() over all of sys.argv
        # makes every valid bake_mesh(use_blender=True) call exit with code 2.
        captured = {}
        def fake_run(in_path, out_path, max_tris):
            captured.update(path=in_path, out=out_path, tris=max_tris)

        argv = ["blender", "--background", "--factory-startup", "--python",
                str(TOOL), "--", "--in", "/tmp/a.glb", "--out", "/tmp/b.glb",
                "--max-tris", "180"]
        with mock.patch.object(self.module, "_run_bpy", fake_run):
            with mock.patch.object(sys, "argv", argv):
                self.module.main()
        self.assertEqual(captured, {"path": Path("/tmp/a.glb"),
                                    "out": Path("/tmp/b.glb"), "tris": 180})
        # Plain argv (no delimiter) still works for direct invocation.
        with mock.patch.object(self.module, "_run_bpy", fake_run):
            self.module.main(["prog", "--in", "/tmp/c.glb", "--out",
                              "/tmp/d.glb", "--max-tris", "64"])
        self.assertEqual(captured["tris"], 64)

    def test_max_tris_validation_reaches_blender(self):
        # The option validator rejects non-positive budgets before any
        # subprocess is spawned, so no invalid argv can reach Blender.
        with self.assertRaises(ValueError):
            MeshBakeOptions(use_blender=True, blender_bin="blender", max_tris=0)


class TestDkcInnerMargin(unittest.TestCase):
    def test_all_poses_respect_4px_margin_at_every_frame_size(self):
        # Regression: pre-rotation max-axis extent let the 45-degree crate
        # silhouette touch all four cell edges (448/762 edge pixels at 64px).
        for name in ("builtin:lowpoly_crate", "builtin:retro_totem"):
            mesh = forge.load_mesh(name)
            for frame in (32, 48, 64):
                b = render_dkc_spritesheet(mesh, frame_size=frame)
                for k in range(8):
                    ox, oy = (k % 4) * frame, (k // 4) * frame
                    fg = [(x, y) for y in range(oy, oy + frame)
                          for x in range(ox, ox + frame)
                          if b.materials[y][x] is not None]
                    self.assertTrue(fg, f"empty view {name} {frame} {k}")
                    self.assertEqual(
                        sum(x - ox < 4 or x - ox >= frame - 4
                            or y - oy < 4 or y - oy >= frame - 4
                            for x, y in fg), 0,
                        f"margin violated by {name} frame={frame} view={k}")
                    # Constant scale: the same silhouette footprint rule holds
                    # on every axis without per-pose rescaling.
                    self.assertLessEqual(max(x - ox for x, _ in fg) - min(x - ox for x, _ in fg),
                                         frame - 8)
                    self.assertLessEqual(max(y - oy for _, y in fg) - min(y - oy for _, y in fg),
                                         frame - 8)
                # Decoded 4bpp map must preserve the same empty 4px border.
                packed = bake_mesh(mesh, MeshBakeOptions(preset="dkc")).dkc_packed
                indices, _palette = decode_4bpp(packed)
                for k in range(8):
                    ox, oy = (k % 4) * 64, (k // 4) * 64
                    self.assertEqual(
                        sum(indices[oy + dy][ox + dx] != 0
                            for dy in range(64) for dx in range(64)
                            if dx < 4 or dx >= 60 or dy < 4 or dy >= 60), 0,
                        f"4bpp margin violated by {name} view={k}")


if __name__ == "__main__":
    unittest.main()
