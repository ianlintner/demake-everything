"""Mesh Forge ticket 2: deterministic baker, hardware gates and SNES bridge."""
import importlib.util
import json
import math
import os
import struct
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from dmk import mesh as forge
from dmk.art.palettes import quantize_rgb_to_palette, rgb_to_bgr555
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


def tri_mesh(name="tri", texture=None, colors=None, positions=None):
    return MeshData(name, positions or [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)],
                    [(0., 1., 0.)] * 3, [(0., 0.), (1., 0.), (0., 1.)],
                    colors, [(0, 1, 2)], texture)

class TestHelpers(unittest.TestCase):
    def test_options_validation(self):
        good = MeshBakeOptions()
        self.assertEqual((good.preset, good.dither, good.symbol_prefix),                  ("ps1", "bayer4x4", "MESH"))
        for kwargs in ({"preset": "gb"}, {"dither": "none2"}, {"tex_size": 0},
                       {"max_colors": 1}, {"max_colors": 257}, {"max_tris": 0},
                       {"max_tex_bytes": 0}, {"vertex_snap_bits": 3},
                       {"vertex_snap_bits": 17}, {"light_dir": (0, 0, 0)},
                       {"symbol_prefix": "mesh"}, {"symbol_prefix": "1MESH"},
                       {"light_dir": (math.nan, 0, 0)}, {"light_dir": (math.inf, 0, 0)},
                       {"ambient_sky": (300, 0, 0)}, {"ambient_ground": (0, -1, 0)},
                       {"light_dir": (1, 0)}):
            with self.assertRaises(ValueError): MeshBakeOptions(**kwargs)
        self.assertEqual(MeshBakeOptions(tex_size=32, max_colors=16).tex_size, 32)
    def test_quantize_positions(self):
        pts = [(0., 0., 0.), (1., 2., 3.), (.5, -1., 2.)]
        for bits in (4, 8, 16):
            out = quantize_positions(pts, bits)
            self.assertEqual(out, quantize_positions(pts, bits))
            for p, q in zip(pts, out):
                self.assertLess(abs(p[0] - q[0]), .2)
        self.assertEqual(quantize_positions([], 8), [])
        with self.assertRaises(ValueError): quantize_positions(pts, 2)
        # Pin the exact spec formula: normalize into [-1, 1], level = round(
        # (v + 1) * 0.5 * steps), de-normalize back to world scale.
        sample = [(0., 0., 0.), (2., 0., 0.), (1., 3., 0.)]
        for bits in (4, 8, 16):
            steps = (1 << bits) - 1
            half, center = 1.5, (1., 1.5, 0.)
            expected = [tuple(v * half + c for v, c in zip(
                tuple(round(((v - c) / half + 1.) * .5 * steps) / steps * 2. - 1.
                      for v, c in zip(p, center)), center))
                      for p in sample]
            self.assertEqual(quantize_positions(sample, bits), expected)
        for actual, expected in zip(quantize_positions(sample, 4),
                                    ((0.1, 0.0, 0.1), (1.9, 0.0, 0.1),
                                     (1.1, 3.0, 0.1))):
            for a, e in zip(actual, expected):
                self.assertAlmostEqual(a, e, places=12)
    def test_gouraud_ao(self):
        positions = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)]
        normals = [(0., 1., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)]
        triangles = [(0, 1, 2), (0, 3, 1)]
        kw = dict(light_dir=(0., 1., 0.), ambient_sky=(200, 200, 200),
                  ambient_ground=(20, 20, 20))
        colors = bake_gouraud_ao(positions, normals, triangles, **kw)
        self.assertEqual(len(colors), 4)
        self.assertEqual(colors, bake_gouraud_ao(positions, normals, triangles, **kw))
        for color in colors:
            self.assertEqual(color[3], 255) ; self.assertTrue(all(c == forge.snap_rgb555_channel(c)
            for c in color[:3]))
        self.assertGreater(colors[0][1], colors[1][1])
        tinted = bake_gouraud_ao(positions, normals, triangles,
                                 base_colors=[(255, 0, 0, 255)] * 4, **kw)
        self.assertEqual(tinted[0][0], colors[0][0]) ; self.assertLess(tinted[0][1], colors[0][1])
    def test_median_cut_palette(self):
        self.assertEqual(build_median_cut_palette([], 8), [])
        with self.assertRaises(ValueError): build_median_cut_palette([(1, 2, 3)], 0)
        pixels = [(x, (x * 3) % 256, 255 - x)
        for x in range(0, 256, 4)]
        pal = build_median_cut_palette(pixels, 16)
        self.assertLessEqual(len(pal), 16) ; self.assertEqual(pal, build_median_cut_palette(pixels, 16))
        self.assertTrue(all(c == forge.snap_rgb555_channel(c)
        for rgb in pal for c in rgb))
        self.assertEqual(pal, sorted(pal, key=lambda c: (     .299 * c[0] + .587 * c[1] + .114 * c[2], c[0], c[1], c[2])))
        self.assertEqual(len(build_median_cut_palette([(7, 9, 11)] * 12, 8)), 1) # Weighted median in the final bin splits immediately before it.
        self.assertEqual(build_median_cut_palette(     [(0, 0, 0), (120, 0, 0)] + [(255, 0, 0)] * 9, 2),
            [(57, 0, 0), (255, 0, 0)])
    def test_quantize_texture_and_bayer(self):
        pixels = [[((x * 17 + y * 31) % 256, (x * 29 + y * 43) % 256,
                    (x * 53 + y * 11) % 256)
                    for x in range(8)] for y in range(8)]
        tex = TextureImage(8, 8, pixels)
        plain, _, _ = quantize_texture(tex, tex_size=8, max_colors=16, dither="none")
        dithered, _, _ = quantize_texture(tex, tex_size=8, max_colors=16,
                                          dither="bayer4x4")
        self.assertNotEqual(plain.pixels, dithered.pixels) ; self.assertEqual(BAYER_4X4[0], (0, 8, 2, 10))
        for mode, out in (("none", plain), ("bayer4x4", dithered)):
            result, palette, used = quantize_texture(tex, tex_size=8,
                                                     max_colors=16, dither=mode)
            self.assertEqual((result.width, result.height), (8, 8)) ; self.assertLessEqual(len(palette), 16)
            self.assertEqual(used, sorted({px for row in result.pixels for px in row}))
            self.assertTrue(all(px in palette for row in result.pixels for px in row))
        # Verify fractional Bayer offsets against the pinned formula on every pixel.
        full = build_median_cut_palette([px for row in pixels for px in row], 16)
        for y in range(8):
            for x in range(8):
                delta = ((BAYER_4X4[y & 3][x & 3] + .5) / 16. - .5) * 24.
                sample = tuple(int(max(0, min(255, round(c + delta))))
                               for c in pixels[y][x])
                expected = full[quantize_rgb_to_palette(sample, full)]
                self.assertEqual(dithered.pixels[y][x], expected, (x, y))
    def test_rasterizer_validation(self):
        mesh = forge.load_mesh("builtin:retro_totem")
        for kw in ({"angles": 4}, {"frame_size": 24}):
            with self.assertRaises(ValueError): render_dkc_spritesheet(mesh, **kw)
        for size in (32, 48, 64):
            view = render_dkc_spritesheet(mesh, frame_size=size)
            self.assertEqual((view.width, view.height), (size * 4, size * 2))
            self.assertEqual(view.foreground_count,
                             sum(p is not None for row in view.materials for p in row))
            self.assertEqual((view.dither_mode, view.sources), ("none", None))
            self.assertGreater(view.foreground_count, size * 4)
            for y in range(view.height):
                for x in range(view.width):
                    if view.materials[y][x] is None:
                        self.assertIsNone(view.normals[y][x]) ; self.assertIsNone(view.depth[y][x])
                        self.assertEqual((view.rgb[y][x], view.steps[y][x],                   view.grayscale[y][x]), ((0, 0, 0), 0, 0))
            self.assertTrue(all(view.materials[y][x] == "dkc_mesh" and                     abs(math.hypot(*view.normals[y][x]) - 1.) < 1e-5
                                for y in range(view.height)
                                for x in range(view.width)
                                if view.materials[y][x]))
            self.assertTrue(all(view.steps[y][x] <= 3 and view.grayscale[y][x] ==
                                round(.299 * view.rgb[y][x][0] + .587 * view.rgb[y][x][1]
                                      + .114 * view.rgb[y][x][2])
                                for y in range(view.height)
                                for x in range(view.width)
                                if view.materials[y][x]))
    def test_rasterizer_applies_vertex_color_to_textured_mesh(self):
        mesh = forge.load_mesh("builtin:retro_totem")
        self.assertIsNotNone(mesh.texture)
        colors = bake_gouraud_ao(mesh.positions, mesh.normals, mesh.indices,
                                 light_dir=(0.5, 0.8, 0.3),
                                 ambient_sky=(200, 210, 230),
                                 ambient_ground=(30, 30, 40))
        neutral = replace(mesh, colors=[(255, 255, 255, 255)] * mesh.vertex_count)
        plain = render_dkc_spritesheet(neutral)
        tinted = render_dkc_spritesheet(replace(mesh, colors=colors))
        self.assertEqual(tinted.foreground_count, plain.foreground_count)
        self.assertGreater(sum(tinted.rgb[y][x] != plain.rgb[y][x]
                               for y in range(tinted.height)
                               for x in range(tinted.width)), 32)
        untextured = replace(mesh, texture=None,
                             colors=[(255, 255, 255, 255)] * mesh.vertex_count)
        blue = render_dkc_spritesheet(replace(
            untextured, colors=[(16, 64, 240, 255)] * mesh.vertex_count))
        red = render_dkc_spritesheet(replace(
            untextured, colors=[(240, 64, 16, 255)] * mesh.vertex_count))
        self.assertGreater(blue.foreground_count, 0) ; self.assertEqual(blue.foreground_count, red.foreground_count)
        x, y = next((x, y) for y in range(blue.height) for x in range(blue.width)
                    if blue.materials[y][x] is not None)
        self.assertGreater(blue.rgb[y][x][2], blue.rgb[y][x][0])
        self.assertGreater(red.rgb[y][x][0], red.rgb[y][x][2])
    def test_malformed_geometry_rejected_at_public_boundaries(self):
        nan = [(math.nan, 0., 0.), (1., 0., 0.), (0., 1., 0.)]
        normals = [(0., 1., 0.)] * 3
        mesh = tri_mesh("nan", positions=nan, colors=[(255, 255, 255, 255)] * 3)
        for fn in (check_mesh, bake_mesh, render_dkc_spritesheet):
            try:
                fn(mesh, preset="ps1") if fn is check_mesh else fn(mesh)
                self.fail("expected rejection")
            except ValueError:
                pass
        for positions, tris in ((nan, [(0, 1, 2)]),
                                ([(0., 0., 0.), (1., 0., 0.)], [(0, 1, 5)])):
            with self.assertRaises(ValueError): bake_gouraud_ao(positions, normals[:len(positions)], tris,
                                light_dir=(0., 1., 0.), ambient_sky=(1, 1, 1),
                                ambient_ground=(0, 0, 0))
        with self.assertRaises(ValueError): render_dkc_spritesheet(MeshData("empty", [], [], [], [], []))
    def test_scale_invariance_and_rotated_normals(self):
        positions = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)]
        masks = []
        for scale in (1., 1e-7, 1000.):
            mesh = tri_mesh("s", positions=[(x * scale, y * scale, z * scale)
                                            for x, y, z in positions])
            b = render_dkc_spritesheet(mesh)
            self.assertEqual(b.foreground_count, 2278)
            masks.append(tuple(px is not None for px in b.materials))
        self.assertEqual(masks[0], masks[1]) ; self.assertEqual(masks[0], masks[2])
        face = MeshData("face", [(0, 0, 0), (0, 0, 1), (1, 0, 1)],
                        [(0, 0, 1)] * 3, [(0, 0), (1, 0), (0, 1)],
                        indices=[(0, 1, 2)])
        normals = []
        for k in (0, 1):
            b = render_dkc_spritesheet(face)
            x, y = next((x, y)
            for y in range(128)
                        for x in range(k * 64, k * 64 + 64)
                        if b.materials[y][x])
            normals.append(b.normals[y][x])
        self.assertGreater(sum(abs(a - b)
        for a, b in zip(*normals)), .1)

class TestBakes(unittest.TestCase):
    def check_snapped(self, mesh):
        for color in mesh.colors or []:
            self.assertTrue(all(c == forge.snap_rgb555_channel(c)
            for c in color[:3]))
        if mesh.texture is not None:
            for row in mesh.texture.pixels:
                for px in row:
                    self.assertEqual(px, tuple(forge.snap_rgb555_channel(c)
                    for c in px))
    def test_ps1_bakes_and_glb_wrap(self):
        for name in ("lowpoly_crate", "retro_totem"):
            result = bake_mesh(forge.load_mesh("builtin:" + name))
            self.assertIsInstance(result, BakeResult) ; self.assertTrue(result.report["ok"])
            self.assertIsNone(result.report["error"]) ; self.assertLessEqual(result.report["tris"], 800)
            self.assertLessEqual(result.report["used_colors"], 256)
            self.check_snapped(result.mesh)
            doc = glb_json(result.glb_bytes)
            extras = doc["meshes"][0]["extras"]["dmk_mesh"]
            self.assertIs(extras["affine_uv"], True)
            unpacked = read_glb(result.glb_bytes)
            self.assertIs(unpacked.extras["affine_uv"], True) ; self.assertEqual(unpacked.extras, result.mesh.extras)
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
        self.assertEqual(result.mesh.texture.width, 32) ; self.assertLessEqual(result.report["used_colors"], 32)
        verified = check_mesh(read_glb(result.glb_bytes), preset="ps1", max_colors=32)
        self.assertTrue(verified["ok"], verified["errors"])
        self.assertEqual(verified["tex_bytes"], result.report["tex_bytes"])
    def test_clut_billing_boundaries(self):
        from dmk.mesh import compute_texture_bytes
        for count, bpp, total in ((16, 4, 2080), (17, 8, 4608),
                                  (16, 4, 8224), (17, 8, 16896), (256, 8, 16896)):
            size = 64 if total < 8192 else 128
            self.assertEqual(compute_texture_bytes(size, size, count), (bpp, total))
        ramp = [((i % 16) * 16, (i // 16) * 16, 0)
        for i in range(256)]
        for count, size, preset, total, expect_ok in (
                (16, 64, "n64", 2080, True), (17, 64, "n64", 4608, False),
                (17, 128, "ps1", 16896, False), (256, 128, "ps1", 16896, False)):
            colors = ramp[:count]
            self.assertEqual(len({forge.snap_rgb555(c)
            for c in colors}), count)
            rows = [[colors[(x + y * 7) % count] for x in range(size)]
                    for y in range(size)]
            mesh = tri_mesh("clut", TextureImage(size, size, rows),
                            [(255, 255, 255, 255)] * 3)
            verified = check_mesh(mesh, preset=preset, max_colors=256)
            self.assertEqual(verified["used_colors"], count)
            self.assertEqual((verified["tex_bpp"], verified["tex_bytes"]),
                             (4 if count == 16 else 8, total))
            if size == 128:
                self.assertGreater(total, 16384)
            self.assertEqual(verified["ok"], expect_ok, verified["errors"])
    def test_n64_tmem_and_vertex_lighting(self):
        result = bake_mesh(forge.load_mesh("builtin:retro_totem"),
                           MeshBakeOptions(preset="n64"))
        self.assertEqual(result.report["tex_bytes"], 2080) ; self.assertLessEqual(result.report["tex_bytes"], 4096)
        self.assertLessEqual(result.report["used_colors"], 16)
        self.assertEqual(result.mesh.extras["filter_mode"], "n64_3point")
        self.assertGreater(len({c[:3] for c in result.mesh.colors}), 1)
        self.check_snapped(result.mesh)
        self.assertTrue(check_mesh(read_glb(result.glb_bytes), preset="n64")["ok"])
        bare = bake_mesh(tri_mesh("flat"), MeshBakeOptions(preset="n64"))
        self.assertEqual(bare.report["tex_bytes"], 0) ; self.assertTrue(bare.report["has_vertex_colors"])
        self.assertTrue(check_mesh(bare.mesh, preset="n64")["ok"])
    def test_strict_budget_gates(self):
        totem = forge.load_mesh("builtin:retro_totem")
        for opts in (MeshBakeOptions(max_tris=4),
                     MeshBakeOptions(preset="n64", tex_size=64, max_colors=256),
                     MeshBakeOptions(preset="n64", tex_size=64, max_colors=256,
                                     max_tex_bytes=4608),
                     MeshBakeOptions(preset="n64", tex_size=128),
                     MeshBakeOptions(preset="ps1", tex_size=16)):
            with self.assertRaises(MeshBudgetError): bake_mesh(totem, opts)
        self.assertFalse(check_mesh(totem, preset="n64", max_tex_bytes=4608)["ok"])
    def make_mesh(self, width, height):
        rows = [[(x % 8 * 31, y % 8 * 29, 100)
        for x in range(width)]
                for y in range(height)]
        return MeshData("rect", [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                        [(0, 1, 0)] * 3, [(0, 0), (1, 0), (0, 1)],
                        [(255, 255, 255, 255)] * 3, [(0, 1, 2)],
                        TextureImage(width, height, rows), {"fake": True})
    def test_on_disk_single_violation_controls(self):
        """Each on-disk GLB differs from a compliant baseline in one reason only."""
        base = bake_mesh(forge.load_mesh("builtin:retro_totem"),
                         MeshBakeOptions(preset="n64")).glb_bytes
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as folder:
            path = Path(folder) / "case.glb"

            def checked(blob, **kw):
                path.write_bytes(blob)
                return check_mesh(path, preset="n64", **kw)

            self.assertTrue(checked(base)["ok"]) # Tampered metadata on otherwise compliant bytes must NOT certify.
            tampered = read_glb(base)
            tampered.extras["used_colors"] = 1
            result = checked(write_glb(tampered))
            self.assertTrue(result["ok"]) ; self.assertEqual(result["used_colors"], 16)
            # Real pixel colours above the cap, with valid size and COLOR_0.
            result = checked(write_glb(self.make_mesh(64, 64)))
            self.assertFalse(result["ok"]) ; self.assertIn("colour", " ".join(result["errors"]))
            # Wrong dimensions alone; hard TMEM override alone.
            result = checked(write_glb(self.make_mesh(64, 32)))
            self.assertFalse(result["ok"]) ; self.assertTrue(any("size" in e for e in result["errors"]))
            result = checked(base, max_tex_bytes=4608)
            self.assertFalse(result["ok"]) ; self.assertTrue(any("texture" in e for e in result["errors"]))
            # Missing COLOR_0 attribute alone.
            result = checked(write_glb(replace(read_glb(base), colors=None)))
            self.assertFalse(result["ok"]) ; self.assertTrue(any("vertex colour" in e for e in result["errors"]))
            # Invalid overrides are rejected instead of silently defaulting.
            for kwargs in ({"max_tris": 0}, {"max_colors": 1024},
                           {"max_tex_bytes": math.nan}):
                with self.assertRaises(ValueError): checked(base, **kwargs)
            # Real triangle-cap violation from disk, all other fields valid.
            ras = self.make_mesh(64, 64)
            ras.indices = [(i % 3, (i + 1) % 3, (i + 2) % 3)
            for i in range(6)]
            result = checked(write_glb(ras), max_tris=2)
            self.assertFalse(result["ok"]) ; self.assertTrue(any("triangle" in e for e in result["errors"]))
    def test_multi_primitive_rejected(self):
        original = write_glb(forge.load_mesh("builtin:lowpoly_crate"))
        json_len = struct.unpack_from("<I", original, 12)[0]
        doc = json.loads(original[20:20 + json_len])
        first = doc["meshes"][0]["primitives"][0]
        doc["meshes"][0]["primitives"].append(json.loads(json.dumps(first)))
        raw = json.dumps(doc, separators=(",", ":")).encode()
        raw += b" " * (-len(raw) % 4)
        blob = (struct.pack("<4sIII4s", b"glTF", 2,
                            28 + len(raw) + len(original[20 + json_len:]),
                            len(raw), b"JSON") + raw + original[20 + json_len:])
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as folder:
            path = Path(folder) / "multi.glb"
            path.write_bytes(blob)
            with self.assertRaises(ValueError): check_mesh(path, preset="ps1")
    def test_low_color_dkc_padding(self):
        result = bake_mesh(tri_mesh("flat"), MeshBakeOptions(preset="dkc"))
        self.assertEqual(len(result.dkc_packed.used_colors), 16)
        self.assertEqual(len(result.dkc_buffers.materials), 128)

class TestDkcSnesBridge(unittest.TestCase):
    def verify_pack(self, result):
        packed, buffers = result.dkc_packed, result.dkc_buffers
        assert packed is not None and buffers is not None
        report = result.report["dkc_snes"]
        self.assertIsNotNone(report) ; self.assertEqual(packed.format, "snes-4bpp")
        self.assertEqual((packed.width, packed.height), (256, 128))
        self.assertLessEqual(packed.report["used_color_count"], 16)
        self.assertTrue(1 <= packed.unique_tiles <= 1024)
        self.assertTrue(packed.chr_bytes and len(packed.chr_bytes) % 32 == 0)
        self.assertEqual((len(packed.tilemap_bytes), len(packed.palette_bytes)), (1024, 32))
        self.assertIn("#ifndef MESH_ASSETS_H", packed.c_header) ; self.assertIn("#endif", packed.c_header)
        self.assertTrue(result.dkc_sheet_png.startswith(b"\x89PNG"))
        self.assertEqual((report["angles"], report["frame_size"]), (8, 64))
        grid, palette = decode_4bpp(packed)
        self.assertEqual(len(palette), 16)
        for y in range(128):
            for x in range(256):
                if buffers.materials[y][x] is None:
                    self.assertEqual((grid[y][x], palette[0]), (0, (0, 0, 0)))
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
        views = []
        for k in range(8):
            ox, oy = (k % 4) * 64, (k // 4) * 64
            cell = tuple(tuple(buffers.materials[oy + y][ox + x] is not None
                               for x in range(64))
                               for y in range(64))
            self.assertIn(True, [p for row in cell for p in row], k)
            views.append(cell)
        self.assertEqual(len(set(views)), 8)
        grid, _ = decode_4bpp(result.dkc_packed)
        for k in range(8):
            ox, oy = (k % 4) * 64, (k // 4) * 64
            self.assertTrue(any(grid[oy + y][ox + x] != 0                     for y in range(64)
            for x in range(64)), k)
    def test_dkc_low_color(self):
        result = bake_mesh(tri_mesh("low"), MeshBakeOptions(preset="dkc"))
        self.verify_pack(result)
        self.assertEqual(len(result.dkc_packed.used_colors), 16)
    def test_dkc_dark_foreground_never_maps_to_transparent(self):
        totem = forge.load_mesh("builtin:retro_totem")
        dark = replace(totem, texture=None, colors=[(1, 1, 1, 255)] * totem.vertex_count)
        result = bake_mesh(dark, MeshBakeOptions(preset="dkc", dither="none"))
        self.verify_pack(result)
        grid, palette = decode_4bpp(result.dkc_packed)
        self.assertEqual(palette[0], (0, 0, 0)) ; self.assertTrue(all(color != (0, 0, 0)
        for color in palette[1:]))
        self.assertTrue(any(result.dkc_buffers.materials[y][x] is not None
                            and grid[y][x] != 0 for y in range(128)
                            for x in range(256)))

class TestBlenderAdapter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("blender_retro_bake", TOOL)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)
    def test_command_without_bpy(self):
        self.assertNotIn("bpy", sys.modules)
        command = self.module.build_blender_command("blender", Path("/tmp/in.glb"),
                                                    Path("/tmp/out.glb"), 800)
        self.assertEqual(command[:4], ["blender", "--background",                                "--python-exit-code", "1"])
        self.assertEqual(command[4:6], ["--python", str(TOOL)])
        self.assertEqual(command[-6:], ["--in", "/tmp/in.glb", "--out",
                                        "/tmp/out.glb", "--max-tris", "800"])
        with self.assertRaises(ValueError): self.module.build_blender_command("blender", Path("i"), Path("o"), 0)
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
        self.assertIs(builder.return_value, self.module.build_blender_command)
        with mock.patch.object(bake_mod, "_blender_command_builder",
                               return_value=self.module.build_blender_command), \
             mock.patch.object(bake_mod.shutil, "which", return_value="blender"), \
             mock.patch.object(bake_mod.subprocess, "run", side_effect=OSError("nope")):
            with self.assertRaisesRegex(RuntimeError, "Blender could not be executed"):
                bake_mesh(crate, MeshBakeOptions(use_blender=True,
                                                 blender_bin="blender"))
    def test_main_parses_only_arguments_after_blender_delimiter(self):
        # Blender's own flags precede `--`; parse_args() over all of sys.argv
        # makes every valid bake_mesh(use_blender=True) call exit with code 2.
        captured = {}
        def fake_run(in_path, out_path, max_tris):
            captured.update(path=in_path, out=out_path, tris=max_tris)

        argv = ["blender", "--background", "--factory-startup", "--python",
                str(TOOL), "--", "--in", "/tmp/a.glb", "--out", "/tmp/b.glb",
                "--max-tris", "180"]
        with mock.patch.object(self.module, "_run_bpy", fake_run), \
             mock.patch.object(sys, "argv", argv):
            self.module.main()
        self.assertEqual(captured, {"path": Path("/tmp/a.glb"),                             "out": Path("/tmp/b.glb"), "tris": 180})
        with mock.patch.object(self.module, "_run_bpy", fake_run):
            self.module.main(["prog", "--in", "/tmp/c.glb", "--out",                   "/tmp/d.glb", "--max-tris", "64"])
        self.assertEqual(captured["tris"], 64)
    def test_max_tris_validation_reaches_blender(self):
        with self.assertRaises(ValueError): MeshBakeOptions(use_blender=True, blender_bin="blender", max_tris=0)

    @unittest.skipUnless(os.environ.get("DMK_TEST_BLENDER"), "needs local Blender binary")
    def test_real_blender_direct_obj_adapter(self):
        """Lane-box QA only: direct calls must fail loudly and stay budget-compliant."""
        import subprocess
        binary = os.environ["DMK_TEST_BLENDER"]
        spec = importlib.util.spec_from_file_location("blender_retro_bake", TOOL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory(prefix="dmk-blender-obj-") as folder:
            tmp = Path(folder)
            (tmp / "q.mtl").write_text("newmtl wood\nKd 0.4 0.6 0.8\n")
            obj = tmp / "q.obj"
            obj.write_text("mtllib q.mtl\nusemtl wood\nv 0 0 0\nv 1 0 0\n"
                           "v 1 0 1\nv 0 0 1\nvt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                           "f 1/1 2/2 3/3 4/4\n")

            def run(max_tris, out, src=obj):
                return subprocess.run(mod.build_blender_command(binary, src, out, max_tris),
                                      capture_output=True, text=True)

            self.assertNotEqual(run(1, tmp / "small.glb").returncode, 0)
            self.assertFalse((tmp / "small.glb").exists())
            good = tmp / "ok.glb"
            self.assertEqual(run(2, good).returncode, 0)
            m = read_glb(good)
            self.assertEqual(m.triangle_count, 2) ; self.assertEqual(m.colors[0][:3], (102, 153, 204))
            self.assertNotEqual(run(2, tmp / "no.glb", tmp / "missing.obj").returncode, 0)

class TestDkcInnerMargin(unittest.TestCase):
    def check_margin(self, mask, size, name):
        for k in range(8):
            ox, oy = (k % 4) * size, (k // 4) * size
            fg = [(x, y)
            for y in range(oy, oy + size)
                  for x in range(ox, ox + size)
                  if mask[y][x]]
            self.assertTrue(fg, f"empty view {name} {size} {k}")
            edge = sum(x - ox < 4 or x - ox >= size - 4 or y - oy < 4
                       or y - oy >= size - 4 for x, y in fg)
            self.assertEqual(edge, 0, f"margin: {name} {size} view={k}")
            xs, ys = [x - ox for x, _ in fg], [y - oy for _, y in fg]
            self.assertLessEqual(max(xs) - min(xs), size - 8) ; self.assertLessEqual(max(ys) - min(ys), size - 8)
    def test_all_poses_respect_4px_margin_at_every_frame_size(self):
        # Regression: pre-rotation max-axis extent let 45-degree crate edges
        # touch cell borders (448/762 pixels at 64px); fit one constant scale.
        for name in ("builtin:lowpoly_crate", "builtin:retro_totem"):
            mesh = forge.load_mesh(name)
            for size in (32, 48, 64):
                self.check_margin(render_dkc_spritesheet(     mesh, frame_size=size).materials, size, name)
            packed = bake_mesh(mesh, MeshBakeOptions(preset="dkc")).dkc_packed
            indices, _ = decode_4bpp(packed)
            mask = [[v != 0 for v in row] for row in indices]
            self.check_margin(mask, 64, name + " 4bpp")

if __name__ == "__main__":
    unittest.main()