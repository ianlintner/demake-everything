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
    grid = [[0] * width for _ in range(height)]
    words = struct.iter_unpack("<H", packed.tilemap_bytes)
    for i, (word,) in enumerate(words):
        start = (word & 0x3ff) * 32
        ty, tx = divmod(i, width // 8)
        for y in range(8):
            planes = [packed.chr_bytes[start + 2 * y + p] for p in (0, 1, 16, 17)]
            for x in range(8):
                grid[ty * 8 + y][tx * 8 + x] = sum((v >> (7 - x) & 1) << k for k, v in enumerate(planes))
    def rgb5(value):
        return value << 3 | value >> 2
    palette = [tuple(rgb5((v >> shift) & 31) for shift in (0, 5, 10))
               for v, in struct.iter_unpack("<H", packed.palette_bytes)]
    return grid, palette


def tri_mesh(name="tri", texture=None, colors=None, positions=None):
    return MeshData(name, positions or [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)],
                    [(0., 1., 0.)] * 3, [(0., 0.), (1., 0.), (0., 1.)],
                    colors, [(0, 1, 2)], texture)

class TestHelpers(unittest.TestCase):
    def test_strict_integer_limits_everywhere(self):
        tex = TextureImage(8, 8, [[(0, 0, 0)] * 8] * 8)
        self.assertRaises(ValueError, quantize_positions, [(0., 0., 0.)], None)
        for v in (True, 2.5, -3, math.inf, math.nan, "8"):
            for name in ("tex_size", "max_tex_bytes"):
                self.assertRaises(ValueError, MeshBakeOptions, **{name: v})
            self.assertRaises(ValueError, quantize_texture, tex, tex_size=v, max_colors=4)
            self.assertRaises(ValueError, quantize_texture, tex, tex_size=8, max_colors=v)
            self.assertRaises(ValueError, build_median_cut_palette, [(1, 2, 3)], v)
            for name in ("max_colors", "max_tex_bytes"):
                self.assertRaises(ValueError, check_mesh, tri_mesh(), preset="ps1", **{name: v})
        for px in ((1, 2), (1, 2, -3)):
            self.assertRaises(ValueError, build_median_cut_palette, [px], 2)
        self.assertRaises(ValueError, quantize_positions, [(0, 0, 0, 1), (1, 0, 0), (0, 1, 0)], 8)
    def test_quantize_positions_finite_extreme_scales(self):
        for size in (1e308, 1e-300):
            pts = [(-size, 0., 0.), (size, 0., 0.), (0., min(1., size), 0.)]
            out = quantize_positions(pts, 8)
            self.assertTrue(len(out) == 3 and all(math.isfinite(v) for p in out for v in p))
    def test_culling_uses_geometric_winding_and_forward_normals(self):
        for sign in (1., -1.):
            b = render_dkc_spritesheet(replace(tri_mesh(), normals=[(0., 0., sign)] * 3))
            visible = {(y // 64) * 4 + x // 64 for y, row in enumerate(b.materials)
                       for x, value in enumerate(row) if value is not None}
            self.assertEqual(visible, {0, 1, 7})
            self.assertTrue(all(n[2] > 0 for row in b.normals for n in row if n is not None))
    def test_options_validation(self):
        good = MeshBakeOptions()
        self.assertEqual((good.preset, good.dither, good.symbol_prefix), ("ps1", "bayer4x4", "MESH"))
        for kwargs in ({"preset": "gb"}, {"dither": "none2"}, {"tex_size": 0},
                       {"max_colors": 1}, {"max_colors": 257}, {"max_tris": 0},
                       {"max_tex_bytes": 0}, {"vertex_snap_bits": 3},
                       {"vertex_snap_bits": 17}, {"light_dir": (0, 0, 0)},
                       {"symbol_prefix": "mesh"}, {"symbol_prefix": "1MESH"},
                       {"light_dir": (math.nan, 0, 0)}, {"light_dir": (math.inf, 0, 0)},
                       {"ambient_sky": (300, 0, 0)}, {"ambient_ground": (0, -1, 0)},
                       {"light_dir": (1, 0)}):
            self.assertRaises(ValueError, MeshBakeOptions, **kwargs)
        self.assertEqual(MeshBakeOptions(tex_size=32, max_colors=16).tex_size, 32)
    def test_quantize_positions(self):
        pts = [(0., 0., 0.), (1., 2., 3.), (.5, -1., 2.)]
        for bits in (4, 8, 16):
            out = quantize_positions(pts, bits)
            self.assertEqual(out, quantize_positions(pts, bits))
            for p, q in zip(pts, out):
                self.assertLess(abs(p[0] - q[0]), .2)
        self.assertEqual(quantize_positions([], 8), [])
        self.assertRaises(ValueError, quantize_positions, pts, 2)
        # Pin the exact spec formula around the centre of the bounding box.
        sample = [(0., 0., 0.), (2., 0., 0.), (1., 3., 0.)]
        for bits in (4, 8, 16):
            steps, center = (1 << bits) - 1, (1., 1.5, 0.)
            def snapped(v, c):
                return (round(((v - c) / 1.5 + 1.) * .5 * steps) / steps * 2. - 1.) * 1.5 + c
            expected = [tuple(snapped(v, c) for v, c in zip(p, center)) for p in sample]
            self.assertEqual(quantize_positions(sample, bits), expected)
        examples = ((.1, 0., .1), (1.9, 0., .1), (1.1, 3., .1))
        for actual, expected in zip(quantize_positions(sample, 4), examples):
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
            self.assertEqual(color, (*forge.snap_rgb555(color[:3]), 255))
        self.assertGreater(colors[0][1], colors[1][1])
        tinted = bake_gouraud_ao(positions, normals, triangles,
                                 base_colors=[(255, 0, 0, 255)] * 4, **kw)
        self.assertEqual(tinted[0][:3], (colors[0][0], 0, 0))
        self.assertLess(tinted[0][1], colors[0][1])
    def test_median_cut_palette(self):
        self.assertEqual(build_median_cut_palette([], 8), [])
        self.assertRaises(ValueError, build_median_cut_palette, [(1, 2, 3)], 0)
        pixels = [(x, x * 3 % 256, 255 - x) for x in range(0, 256, 4)]
        pal = build_median_cut_palette(pixels, 16)
        self.assertLessEqual(len(pal), 16)
        self.assertEqual(pal, build_median_cut_palette(pixels, 16))
        self.assertEqual(pal, [forge.snap_rgb555(c) for c in pal])
        self.assertEqual(pal, sorted(pal, key=lambda c: (.299*c[0] + .587*c[1] + .114*c[2], c)))
        self.assertEqual(len(build_median_cut_palette([(7, 9, 11)] * 12, 8)), 1)
        weighted = [(0, 0, 0), (120, 0, 0)] + [(255, 0, 0)] * 9
        self.assertEqual(build_median_cut_palette(weighted, 2), [(57, 0, 0), (255, 0, 0)])
    def test_quantize_texture_and_bayer(self):
        pixels = [[((x * 17 + y * 31) % 256, (x * 29 + y * 43) % 256,
                    (x * 53 + y * 11) % 256)
                    for x in range(8)] for y in range(8)]
        tex = TextureImage(8, 8, pixels)
        plain, _, _ = quantize_texture(tex, tex_size=8, max_colors=16, dither="none")
        dithered, _, _ = quantize_texture(tex, tex_size=8, max_colors=16, dither="bayer4x4")
        self.assertNotEqual(plain.pixels, dithered.pixels)
        self.assertEqual(BAYER_4X4[0], (0, 8, 2, 10))
        for mode, out in (("none", plain), ("bayer4x4", dithered)):
            result, palette, used = quantize_texture(tex, tex_size=8, max_colors=16, dither=mode)
            self.assertEqual(result.pixels, out.pixels)
            self.assertEqual((result.width, result.height), (8, 8))
            self.assertLessEqual(len(palette), 16)
            self.assertEqual(used, sorted({px for row in result.pixels for px in row}))
            self.assertTrue(all(px in palette for row in result.pixels for px in row))
        # Verify fractional Bayer offsets against the pinned formula on every pixel.
        full = build_median_cut_palette([px for row in pixels for px in row], 16)
        for y in range(8):
            for x in range(8):
                delta = ((BAYER_4X4[y & 3][x & 3] + .5) / 16. - .5) * 24.
                sample = tuple(max(0, min(255, c + delta)) for c in pixels[y][x])
                expected = full[quantize_rgb_to_palette(sample, full)]
                self.assertEqual(dithered.pixels[y][x], expected, (x, y))
        # (7,3) gives red 8 - 3.75 = 4.25. Rounding first makes it a false tie.
        red = [[(8 * ((x // 4 + y // 4) % 2), 0, 0) for x in range(8)] for y in range(8)]
        image, _, _ = quantize_texture(TextureImage(8, 8, red), tex_size=8, max_colors=16)
        self.assertEqual(image.pixels[3][7], (8, 0, 0))
    def test_rasterizer_validation(self):
        mesh = forge.load_mesh("builtin:retro_totem")
        for kw in ({"angles": 4}, {"frame_size": 24}, {"angles": 8.0}, {"frame_size": 64.0}):
            self.assertRaises(ValueError, render_dkc_spritesheet, mesh, **kw)
        for size in (32, 48, 64):
            view = render_dkc_spritesheet(mesh, frame_size=size)
            self.assertEqual((view.width, view.height), (size * 4, size * 2))
            self.assertEqual(view.foreground_count,
                             sum(p is not None for row in view.materials for p in row))
            self.assertEqual((view.dither_mode, view.sources), ("none", None))
            self.assertGreater(view.foreground_count, size * 4)
            for y, row in enumerate(view.materials):
                for x, value in enumerate(row):
                    rgb, level, gray = view.rgb[y][x], view.steps[y][x], view.grayscale[y][x]
                    if value is None:
                        self.assertEqual((view.normals[y][x], view.depth[y][x]), (None, None))
                        self.assertEqual((rgb, level, gray), ((0, 0, 0), 0, 0))
                    else:
                        self.assertEqual(value, "dkc_mesh")
                        self.assertAlmostEqual(math.hypot(*view.normals[y][x]), 1., delta=1e-5)
                        self.assertLessEqual(level, 3)
                        self.assertEqual(gray, round(.299 * rgb[0] + .587 * rgb[1] + .114 * rgb[2]))
    def test_rasterizer_applies_vertex_color_to_textured_mesh(self):
        mesh = forge.load_mesh("builtin:retro_totem")
        self.assertIsNotNone(mesh.texture)
        colors = bake_gouraud_ao(mesh.positions, mesh.normals, mesh.indices, light_dir=(.5, .8, .3),
                                 ambient_sky=(200, 210, 230), ambient_ground=(30, 30, 40))
        plain = render_dkc_spritesheet(replace(mesh, colors=[(255,) * 4] * mesh.vertex_count))
        tinted = render_dkc_spritesheet(replace(mesh, colors=colors))
        self.assertEqual(tinted.foreground_count, plain.foreground_count)
        self.assertGreater(sum(a != b for r, s in zip(tinted.rgb, plain.rgb) for a, b in zip(r, s)), 32)
        def solid(c):
            return render_dkc_spritesheet(replace(mesh, texture=None, colors=[c] * mesh.vertex_count))
        blue, red = solid((16, 64, 240, 255)), solid((240, 64, 16, 255))
        self.assertGreater(blue.foreground_count, 0)
        self.assertEqual(blue.foreground_count, red.foreground_count)
        y, x = next((y, x) for y, row in enumerate(blue.materials) for x, px in enumerate(row) if px is not None)
        self.assertGreater(blue.rgb[y][x][2], blue.rgb[y][x][0])
        self.assertGreater(red.rgb[y][x][0], red.rgb[y][x][2])
    def test_malformed_geometry_rejected_at_public_boundaries(self):
        nan = [(math.nan, 0., 0.), (1., 0., 0.), (0., 1., 0.)]
        normals = [(0., 1., 0.)] * 3
        mesh = tri_mesh("nan", positions=nan, colors=[(255, 255, 255, 255)] * 3)
        for fn in (check_mesh, bake_mesh, render_dkc_spritesheet):
            with self.assertRaises(ValueError):
                fn(mesh, preset="ps1") if fn is check_mesh else fn(mesh)
        points = tri_mesh().positions
        for positions, face in ((nan, (0, 1, 2)), (points, (0, 1, 5)),
                                (points, (0.0, 1, 2)), (points, (False, 1, 2))):
            with self.assertRaises(ValueError):
                bake_gouraud_ao(positions, normals, [face], light_dir=(0., 1., 0.),
                                ambient_sky=(1, 1, 1), ambient_ground=(0, 0, 0))
        point = tri_mesh(positions=[(1., 1., 1.)] * 3)
        self.assertRaises(ValueError, render_dkc_spritesheet, point)
        for preset in ("dkc", "ps1", "n64"):
            self.assertRaises(ValueError, bake_mesh, point, MeshBakeOptions(preset=preset))
        with self.assertRaises(ValueError):
            bake_mesh(tri_mesh(positions=[(x, 0., 0.) for x in range(3)]), MeshBakeOptions(preset="dkc"))
        self.assertRaises(ValueError, render_dkc_spritesheet, MeshData("empty", [], [], [], [], []))
    def test_scale_invariance_and_rotated_normals(self):
        masks = []
        for scale in (1., 1e-7, 1000.):
            mesh = tri_mesh("s", positions=[(0., 0., 0.), (scale, 0., 0.), (0., scale, 0.)])
            b = render_dkc_spritesheet(mesh)
            self.assertEqual(b.foreground_count, 2278)
            masks.append(tuple(px is not None for row in b.materials for px in row))
        self.assertEqual(masks, [masks[0]] * 3)
        pitch = math.radians(18)
        view = render_dkc_spritesheet(replace(tri_mesh(), normals=[(0., 0., 1.)] * 3))
        for k in (0, 1, 7):
            yaw, x, y = k * math.pi / 4, k % 4 * 64, k // 4 * 64
            want = (math.sin(yaw), -math.sin(pitch)*math.cos(yaw), math.cos(pitch)*math.cos(yaw))
            actual = [n for row in view.normals[y:y+64] for n in row[x:x+64] if n is not None]
            self.assertTrue(actual)
            self.assertLess(max(math.dist(n, want) for n in actual), 1e-6)

class TestBakes(unittest.TestCase):
    def test_max_colors_override_and_infinite_byte_budget(self):
        data = bake_mesh(forge.load_mesh("builtin:retro_totem"), MeshBakeOptions(preset="n64"))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "case.glb"
            path.write_bytes(data.glb_bytes)
            result = check_mesh(path, preset="n64", max_colors=4)
            self.assertFalse(result["ok"])
            self.assertIn("colour", " ".join(result["errors"]))
        self.assertRaises(ValueError, check_mesh, tri_mesh(), preset="ps1", max_tex_bytes=math.inf)
    def check_snapped(self, mesh):
        for c in mesh.colors or []:
            self.assertEqual(c[:3], tuple(forge.snap_rgb555_channel(v) for v in c[:3]))
        if mesh.texture:
            for row in mesh.texture.pixels:
                self.assertEqual(row, [forge.snap_rgb555(px) for px in row])
    def test_ps1_bakes_and_glb_wrap(self):
        for name in ("lowpoly_crate", "retro_totem"):
            result = bake_mesh(forge.load_mesh("builtin:" + name))
            self.assertIsInstance(result, BakeResult)
            self.assertEqual((result.report["ok"], result.report["error"]), (True, None))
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
        verified = check_mesh(read_glb(result.glb_bytes), preset="ps1", max_colors=32)
        self.assertTrue(verified["ok"], verified["errors"])
        self.assertEqual(verified["tex_bytes"], result.report["tex_bytes"])
    def test_clut_billing_boundaries(self):
        from dmk.mesh import compute_texture_bytes
        for count, bpp, total in ((16, 4, 2080), (17, 8, 4608),
                                  (16, 4, 8224), (17, 8, 16896), (256, 8, 16896)):
            size = 64 if total < 8192 else 128
            self.assertEqual(compute_texture_bytes(size, size, count), (bpp, total))
        ramp = [((i % 16) * 16, (i // 16) * 16, 0) for i in range(256)]
        for count, size, preset, total, expect_ok in (
                (16, 64, "n64", 2080, True), (17, 64, "n64", 4608, False),
                (17, 128, "ps1", 16896, False), (256, 128, "ps1", 16896, False)):
            colors = ramp[:count]
            self.assertEqual(len({forge.snap_rgb555(c) for c in colors}), count)
            rows = [[colors[(x + y * 7) % count] for x in range(size)] for y in range(size)]
            mesh = tri_mesh("clut", TextureImage(size, size, rows), [(255,) * 4] * 3)
            verified = check_mesh(mesh, preset=preset, max_colors=256)
            self.assertEqual(verified["used_colors"], count)
            self.assertEqual((verified["tex_bpp"], verified["tex_bytes"]),
                             (4 if count == 16 else 8, total))
            if size == 128:
                self.assertGreater(total, 16384)
            self.assertEqual(verified["ok"], expect_ok, verified["errors"])
    def test_n64_tmem_and_vertex_lighting(self):
        result = bake_mesh(forge.build_retro_totem(), MeshBakeOptions(preset="n64"))
        self.assertEqual((result.report["tex_bytes"], result.report["max_tex_bytes"]), (2080, 4096))
        self.assertLessEqual(result.report["used_colors"], 16)
        self.assertEqual(result.mesh.extras["filter_mode"], "n64_3point")
        self.assertGreater(len({c[:3] for c in result.mesh.colors}), 1)
        self.check_snapped(result.mesh)
        self.assertTrue(check_mesh(read_glb(result.glb_bytes), preset="n64")["ok"])
        bare = bake_mesh(tri_mesh("flat"), MeshBakeOptions(preset="n64"))
        self.assertEqual((bare.report["tex_bytes"], bare.report["has_vertex_colors"]), (0, True))
        self.assertTrue(check_mesh(bare.mesh, preset="n64")["ok"])
    def test_strict_budget_gates(self):
        totem = forge.load_mesh("builtin:retro_totem")
        for opts in (MeshBakeOptions(max_tris=4),
                     MeshBakeOptions(preset="n64", tex_size=64, max_colors=256),
                     MeshBakeOptions(preset="n64", tex_size=64, max_colors=256,
                                     max_tex_bytes=4608),
                     MeshBakeOptions(preset="n64", tex_size=128),
                     MeshBakeOptions(preset="ps1", tex_size=16)):
            self.assertRaises(MeshBudgetError, bake_mesh, totem, opts)
        self.assertFalse(check_mesh(totem, preset="n64", max_tex_bytes=4608)["ok"])
    def mapped(self, width, height, colors=16):
        row = [(8 * (x % colors), 17, 29) for x in range(width)]
        tex = TextureImage(width, height, [row] * height)
        mesh = tri_mesh("budget", tex, [(255,) * 4] * 3)
        return write_glb(replace(mesh, extras={"used_colors": 1, "tex_bytes": 1, "ok": True}))
    def test_on_disk_single_violation_controls(self):
        """Each on-disk GLB differs from a compliant baseline in one reason only."""
        base = bake_mesh(forge.build_retro_totem(), MeshBakeOptions(preset="n64")).glb_bytes
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as folder:
            path = Path(folder) / "case.glb"

            def checked(blob, **kw):
                path.write_bytes(blob)
                return check_mesh(path, preset="n64", **kw)

            self.assertTrue(checked(base)["ok"])
            model = read_glb(base)
            model.extras["used_colors"] = 1
            result = checked(write_glb(model))
            self.assertEqual((result["ok"], result["used_colors"]), (True, 16))
            cases = [("colour", self.mapped(32, 32, 17), {}),
                     ("size", self.mapped(64, 32), {}),
                     ("4608", self.mapped(64, 64, 17), {"max_colors": 17}),
                     ("texture", base, {"max_tex_bytes": 4608}),
                     ("vertex colour", write_glb(replace(model, colors=None)), {}),
                     ("triangle", base, {"max_tris": 2})]
            for reason, blob, kwargs in cases:
                result = checked(blob, **kwargs)
                self.assertFalse(result["ok"])
                self.assertEqual(len(result["errors"]), 1, result["errors"])
                self.assertIn(reason, result["errors"][0])
            self.assertIn("size", " ".join(checked(self.mapped(128, 128))["errors"]))
            for kwargs in ({"max_tris": 0}, {"max_colors": 1024}, {"max_tex_bytes": math.nan}):
                self.assertRaises(ValueError, checked, base, **kwargs)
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
            self.assertRaises(ValueError, check_mesh, path, preset="ps1")
    def test_low_color_dkc_padding(self):
        result = bake_mesh(tri_mesh("flat"), MeshBakeOptions(preset="dkc"))
        self.assertEqual(len(result.dkc_packed.used_colors), 16)
        self.assertEqual(len(result.dkc_buffers.materials), 128)

class TestDkcSnesBridge(unittest.TestCase):
    def verify_pack(self, result):
        packed, buffers = result.dkc_packed, result.dkc_buffers
        assert packed is not None and buffers is not None
        report = result.report["dkc_snes"]
        self.assertEqual(packed.format, "snes-4bpp")
        self.assertEqual((packed.width, packed.height), (256, 128))
        self.assertLessEqual(packed.report["used_color_count"], 16)
        self.assertTrue(1 <= packed.unique_tiles <= 1024)
        self.assertTrue(packed.chr_bytes and len(packed.chr_bytes) % 32 == 0)
        self.assertEqual((len(packed.tilemap_bytes), len(packed.palette_bytes)), (1024, 32))
        self.assertIn("#ifndef MESH_ASSETS_H", packed.c_header)
        self.assertIn("#endif", packed.c_header)
        self.assertTrue(result.dkc_sheet_png.startswith(b"\x89PNG"))
        self.assertIsNotNone(report)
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
        result = bake_mesh(forge.build_retro_totem(), MeshBakeOptions(preset="dkc"))
        self.verify_pack(result)
        buffers = result.dkc_buffers
        views = set()
        grid, _ = decode_4bpp(result.dkc_packed)
        for k in range(8):
            x, y = (k % 4) * 64, (k // 4) * 64
            cell = tuple(px is not None for row in buffers.materials[y:y+64] for px in row[x:x+64])
            self.assertTrue(any(cell), k)
            self.assertTrue(any(px for row in grid[y:y+64] for px in row[x:x+64]), k)
            views.add(cell)
        self.assertEqual(len(views), 8)
    def test_dkc_low_color(self):
        result = bake_mesh(tri_mesh("low"), MeshBakeOptions(preset="dkc"))
        self.verify_pack(result)
        self.assertEqual(len(result.dkc_packed.used_colors), 16)
    def test_dkc_dark_foreground_never_maps_to_transparent(self):
        totem = forge.load_mesh("builtin:retro_totem")
        dark = replace(totem, texture=None, colors=[(1, 1, 1, 255)] * totem.vertex_count)
        result = bake_mesh(dark, MeshBakeOptions(preset="dkc", dither="none"))
        self.verify_pack(result)
        _, palette = decode_4bpp(result.dkc_packed)
        self.assertEqual(palette[0], (0, 0, 0))
        self.assertNotIn((0, 0, 0), palette[1:])
        self.assertGreater(result.dkc_buffers.foreground_count, 0)  # verify_pack checked every palette index.

class TestBlenderAdapter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("blender_retro_bake", TOOL)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)
    def test_blender_script_requires_delimiter_for_extra_flags(self):
        with self.assertRaisesRegex(ValueError, "delimiter"):
            self.module.main(["blender", "--factory-startup", "--in", "a", "--out", "b", "--max-tris", "4"])
    def test_run_bpy_logic_with_fake_bpy(self):
        from types import SimpleNamespace as NS
        layer = NS(data=[NS(color=None) for _ in range(4)])
        mat = NS(diffuse_color=(.4, .6, .8, 1.), node_tree=None)
        faces = [NS(vertices=[0, 1, 2, 3], material_index=0)] * 6
        data = NS(polygons=faces, color_attributes=mock.Mock(), materials=mock.Mock())
        data.color_attributes.new.return_value = layer
        obj = mock.Mock(type="MESH", data=data, material_slots=[NS(material=mat)])
        obj.modifiers.new.side_effect = lambda name, kind: NS(name=name, type=kind)
        bpy = mock.Mock()
        bpy.context.scene.objects = [obj]
        def apply(modifier):
            if modifier == "RetroDecimate":
                data.polygons = faces[:4]
        bpy.ops.object.modifier_apply.side_effect = apply
        with mock.patch.dict(sys.modules, bpy=bpy), tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "test.obj"
            src.touch()
            self.module._run_bpy(src, src.with_suffix(".glb"), 4)
            bpy.ops.object.transform_apply.assert_called_once_with(location=True, rotation=True, scale=True)
            self.assertEqual([c.color[:3] for c in layer.data], [(.4, .6, .8)] * 4)
            exported = bpy.ops.export_scene.gltf.call_args.kwargs
            self.assertEqual((exported["export_yup"], exported["export_original_specular"]), (True, False))
            with self.assertRaisesRegex(ValueError, "limit 2"):
                self.module._run_bpy(src, src.with_suffix(".glb"), 2)
            bpy.ops.export_scene.gltf.assert_called_once()
    def test_command_without_bpy(self):
        self.assertNotIn("bpy", sys.modules)
        build = self.module.build_blender_command
        self.assertEqual(build("blender", Path("i"), Path("o"), 800), [
            "blender", "--background", "--python-exit-code", "1", "--python", str(TOOL),
            "--", "--in", "i", "--out", "o", "--max-tris", "800"])
        for invalid in (0, 2.5, True):
            self.assertRaises(ValueError, build, "blender", Path("i"), Path("o"), invalid)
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
        from dmk.mesh import bake as bm
        crate = forge.load_mesh("builtin:lowpoly_crate")
        opts = MeshBakeOptions(use_blender=True, blender_bin="blender", max_tris=12)
        for error, why in ((bm.subprocess.CalledProcessError(3, "blender"), "Blender bake failed"),
                           (OSError("nope"), "Blender could not be executed")):
            with (mock.patch.object(bm, "_build_blender_command", wraps=bm._build_blender_command) as builder,
                  mock.patch.object(bm.shutil, "which", return_value="blender"),
                  mock.patch.object(bm.subprocess, "run", side_effect=error) as run,
                  self.assertRaisesRegex(RuntimeError, why)):
                bake_mesh(crate, opts)
            builder.assert_called_once()
            self.assertEqual(run.call_args.args[0], self.module.build_blender_command(*builder.call_args.args))
    def test_main_parses_only_arguments_after_blender_delimiter(self):
        cmd = ["--in", "a.glb", "--out", "b.glb", "--max-tris", "180"]
        args = ["blender", "--background", "--factory-startup", "--python", str(TOOL), "--", *cmd]
        with mock.patch.object(self.module, "_run_bpy") as run, mock.patch.object(sys, "argv", args):
            self.module.main()
            run.assert_called_once_with(Path("a.glb").resolve(), Path("b.glb").resolve(), 180)
            self.module.main(["prog", *cmd[:-1], "64"])
            self.assertEqual(run.call_args.args[-1], 64)
    def test_max_tris_validation_reaches_blender(self):
        self.assertRaises(ValueError, MeshBakeOptions, use_blender=True, blender_bin="blender", max_tris=0)

    @unittest.skipUnless(os.environ.get("DMK_TEST_BLENDER"), "needs local Blender binary")
    def test_real_blender_direct_obj_adapter(self):
        """Real Blender: fail loudly on invalid input and retain OBJ material data."""
        import subprocess
        binary = os.environ["DMK_TEST_BLENDER"]
        with tempfile.TemporaryDirectory(prefix="dmk-blender-obj-") as folder:
            tmp = Path(folder)
            (tmp / "q.mtl").write_text("newmtl wood\nKd 0.4 0.6 0.8\n")
            obj = tmp / "q.obj"
            obj.write_text("mtllib q.mtl\nusemtl wood\nv 0 0 0\nv 1 0 0\n"
                           "v 1 0 1\nv 0 0 1\nvt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                           "f 1/1 2/2 3/3 4/4\n")

            def run(max_tris, out, src=obj):
                return subprocess.run(self.module.build_blender_command(binary, src, out, max_tris),
                                      capture_output=True, text=True)

            self.assertNotEqual(run(1, tmp / "small.glb").returncode, 0)
            self.assertFalse((tmp / "small.glb").exists())
            good = tmp / "ok.glb"
            self.assertEqual(run(2, good).returncode, 0)
            m = read_glb(good)
            self.assertEqual((m.triangle_count, m.colors[0][:3]), (2, (102, 153, 204)))
            grid = [[(10 + x, 100 + y, 157) for x in range(8)] for y in range(8)]
            (tmp / "chip.png").write_bytes(TextureImage(8, 8, grid).to_png_bytes())
            (tmp / "q.mtl").write_text("newmtl wood\nKd 0.4 0.6 0.8\nmap_Kd chip.png\n")
            self.assertEqual(run(2, tmp / "tex.glb").returncode, 0)
            tex = read_glb(tmp / "tex.glb")
            self.assertEqual(set(tex.uvs), {(0, 0), (1, 0), (0, 1), (1, 1)})
            self.assertEqual(tex.texture.pixels, grid)
            self.assertEqual(tex.colors[0][:3], (102, 153, 204))
            self.assertNotEqual(run(2, tmp / "no.glb", tmp / "missing.obj").returncode, 0)

class TestDkcInnerMargin(unittest.TestCase):
    def check_margin(self, mask, size, name):
        for k in range(8):
            l, t = k % 4 * size, k // 4 * size
            pixels = [(x, y) for y, row in enumerate(mask[t:t+size])
                      for x, val in enumerate(row[l:l+size]) if val]
            self.assertTrue(pixels, (name, size, k))
            for axis in zip(*pixels):
                self.assertTrue(4 <= min(axis) <= max(axis) < size - 4, (name, size, k))
                self.assertLessEqual(max(axis) - min(axis), size - 8)
    def test_all_poses_respect_4px_margin_at_every_frame_size(self):
        # Regression: pre-rotation max-axis extent let 45-degree crate edges
        # touch cell borders (448/762 pixels at 64px); fit one constant scale.
        for name in ("builtin:lowpoly_crate", "builtin:retro_totem"):
            mesh = forge.load_mesh(name)
            for size in (32, 48, 64):
                self.check_margin(render_dkc_spritesheet(mesh, frame_size=size).materials, size, name)
            packed = bake_mesh(mesh, MeshBakeOptions(preset="dkc")).dkc_packed
            indices, _ = decode_4bpp(packed)
            mask = [[v != 0 for v in row] for row in indices]
            self.check_margin(mask, 64, name + " 4bpp")

if __name__ == "__main__":
    unittest.main()
