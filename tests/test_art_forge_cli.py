"""ART-FORGE ticket 3: CLI, pure-stdlib contact sheet, scene loader."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from dmk.art import (BUILTIN_SCENES, PackBudgets, PackedArtifact,
                     RenderBuffers, build_martian_compound, load_scene,
                     pack_render, render_contact_sheet, render_scene)
from dmk.art import preview as preview_mod
from dmk.art.render import RenderConfig
from dmk.cli import main
from dmk.rules.profiles import _png_pixels

ROOT = Path(__file__).resolve().parent.parent
SCENE_FILE = """\
from dmk.art import VoxelGrid, RenderConfig

def build_scene():
    g = VoxelGrid(4, 4, 4, 0, 0, 0)
    g.box((0, 0, 0), (2, 2, 2), "stone")
    return g, RenderConfig(width=16, height=16)
"""


def _buffers(width: int = 16, height: int = 16) -> RenderBuffers:
    cfg = RenderConfig(width=width, height=height)
    from dmk.art.geom import VoxelGrid
    g = VoxelGrid(width, height, 2, 0, 0, 0)
    g.box((0, 0, 0), (width // 2, height // 2, 1), "stone")
    return render_scene(g, cfg)


def _packed(buffers: RenderBuffers, fmt: str = "snes-4bpp",
            *, cols: int = 4, rows: int = 4) -> PackedArtifact:
    platform = {"id": "test", "display": {"ui_paradigm": "tilemap",
                                          "width": 256, "height": 224,
                                          "max_colors": 16}}
    if fmt == "bitmap":
        platform["display"] = {"ui_paradigm": "bitmap", "width": 256,
                               "height": 224, "max_colors": 16}
    if fmt == "text_grid":
        platform["display"] = {"ui_paradigm": "text_grid", "columns": cols,
                               "rows": rows, "charset": "cp437"}
    return pack_render(buffers, platform, fmt=fmt)


class TestLoadScene(unittest.TestCase):
    def test_builtin(self):
        self.assertIn("martian_compound", BUILTIN_SCENES)
        grid, cfg = load_scene("builtin:martian_compound")
        self.assertEqual((cfg.width, cfg.height, cfg.projection), (128, 96, "iso"))
        self.assertGreater(grid.filled_count(), 1000)

    def test_unknown_builtin(self):
        with self.assertRaises(ValueError):
            load_scene("builtin:not_a_scene")

    def test_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            load_scene("/nonexistent/does-not-exist.py")

    def test_non_py_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "scene.txt"
            path.write_text(SCENE_FILE)
            with self.assertRaises(FileNotFoundError):
                load_scene(str(path))

    def test_missing_build_scene(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "scene.py"
            path.write_text("x = 1\n")
            with self.assertRaises(ValueError):
                load_scene(str(path))

    def test_custom_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "scene.py"
            path.write_text(SCENE_FILE)
            grid, cfg = load_scene(str(path))
            self.assertGreater(grid.filled_count(), 0)
            self.assertEqual((cfg.width, cfg.height), (16, 16))


class TestContactSheet(unittest.TestCase):
    def test_png_decodes_and_dimensions(self):
        with tempfile.TemporaryDirectory() as td:
            b = _buffers()
            out = Path(td) / "preview.png"
            result = render_contact_sheet(b, _packed(b), out, scale=2)
            self.assertEqual(result, out)
            pixels, w, h = _png_pixels(out)
            pw, ph = 32, 32
            self.assertEqual(w, 2 * pw + 3 * 12)
            self.assertEqual(h, 3 * (ph + 16) + 4 * 12)
            self.assertEqual(len(pixels), w * h)
            self.assertIn((232, 237, 242), pixels)  # label glyph pixels

    def test_large_frame_clamped(self):
        with tempfile.TemporaryDirectory() as td:
            b = _buffers(256, 224)
            out = Path(td) / "preview.png"
            render_contact_sheet(b, _packed(b), out, scale=8)
            pixels, w, h = _png_pixels(out)
            self.assertLessEqual(w, 1365)
            self.assertLessEqual(h, 4096)
            self.assertEqual(len(pixels), w * h)

    def test_too_large_raises(self):
        b = _buffers()
        b.width = 1000
        with self.assertRaises(ValueError):
            render_contact_sheet(b, _packed(_buffers()), Path("ignored.png"))

    def test_text_grid_40x25(self):
        with tempfile.TemporaryDirectory() as td:
            b = _buffers(128, 96)
            out = Path(td) / "preview.png"
            render_contact_sheet(b, _packed(b, "text_grid", cols=40, rows=25), out)
            pixels, w, h = _png_pixels(out)
            self.assertEqual(len(pixels), w * h)

    def test_text_grid_80x25_small_frame(self):
        with tempfile.TemporaryDirectory() as td:
            b = _buffers(64, 48)
            out = Path(td) / "preview.png"
            render_contact_sheet(b, _packed(b, "text_grid", cols=80, rows=25), out,
                                 scale=1)
            pixels, w, h = _png_pixels(out)
            self.assertEqual(len(pixels), w * h)
            self.assertIn((56, 210, 230), pixels)

    def test_bitmap_and_greyscale(self):
        with tempfile.TemporaryDirectory() as td:
            b = _buffers()
            out = Path(td) / "preview.png"
            render_contact_sheet(b, _packed(b, "bitmap"), out)
            pixels, _w, _h = _png_pixels(out)
            self.assertTrue(any(p != (14, 17, 23) for p in pixels))


class TestArtCLI(unittest.TestCase):
    def _run(self, *argv):
        return main(["art", *argv])

    def test_snes_and_gameboy(self):
        for target, fmt, color_max in (("snes", "snes-4bpp", 16),
                                       ("gameboy", "gb-2bpp", 4)):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as td:
                out = Path(td) / "out"
                code = self._run("builtin:martian_compound", "--target", target,
                                 "-o", str(out), "--preview", "--json")
                self.assertEqual(code, 0)
                report = json.loads((out / "art_report.json").read_text())
                self.assertTrue(report["ok"])
                self.assertEqual(report["format"], fmt)
                self.assertLessEqual(report["used_color_count"], color_max)
                for name in ("art_assets.h", "art_report.json", "palette.pal",
                             "tiles.chr", "tilemap.bin", "preview.png"):
                    self.assertIn(name, report["files"])
                    self.assertTrue((out / name).is_file(), name)
                self.assertLessEqual(report["unique_tiles"], 128)
                self.assertEqual(report["preview_png"], "preview.png")
                self.assertIsNone(report["encoding"])
                self.assertLessEqual(_png_pixels(out / "preview.png")[1], 1365)

    def test_tile_size_16(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            code = self._run("builtin:martian_compound", "--target", "snes",
                             "--tile-size", "16", "-o", str(out), "--json")
            self.assertEqual(code, 0)
            r = json.loads((out / "art_report.json").read_text())
            self.assertEqual(r["total_cells"], (128 // 16) * (96 // 16))
            self.assertEqual(r["tilemap_bytes"], 4 * r["total_cells"] * 2)
            self.assertEqual((out / "tilemap.bin").stat().st_size,
                             r["tilemap_bytes"])

    def test_budget_failure(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            code = self._run("builtin:martian_compound", "--target", "snes",
                             "--max-tiles", "1", "-o", str(out), "--json")
            self.assertEqual(code, 1)
            r = json.loads((out / "art_report.json").read_text())
            self.assertFalse(r["ok"])
            self.assertIn("error", r)
            self.assertEqual(r["target_id"], "snes")

    def test_profile_error(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            code = self._run("builtin:martian_compound", "--target", "snes",
                             "--profile", "nope", "-o", str(out), "--json")
            self.assertEqual(code, 1)
            self.assertFalse(json.loads((out / "art_report.json").read_text())["ok"])

    def test_fixture_profiles(self):
        with tempfile.TemporaryDirectory() as td:
            packs = Path(td) / "packs"
            packs.mkdir()
            shutil.copytree(ROOT / "tests/fixtures/profiles/fixture-pc",
                            packs / "fixture-pc")
            out = Path(td) / "colour"
            code = self._run("builtin:martian_compound", "--target", "fixture-pc",
                             "--targets-dir", str(packs), "-o", str(out), "--json")
            self.assertEqual(code, 0)
            r = json.loads((out / "art_report.json").read_text())
            self.assertEqual(r["profile"], "fixture-colour")
            self.assertEqual(r["format"], "bitmap")
            self.assertLessEqual(r["used_color_count"], 4)
            self.assertIsNone(r["encoding"])

            mono = Path(td) / "mono"
            code = self._run("builtin:martian_compound", "--target", "fixture-pc",
                             "--profile", "fixture-mono", "--targets-dir", str(packs),
                             "-o", str(mono), "--preview", "--json")
            self.assertEqual(code, 0)
            r = json.loads((mono / "art_report.json").read_text())
            self.assertEqual(r["profile"], "fixture-mono")
            self.assertEqual(r["format"], "text_grid")
            self.assertEqual((r["width"], r["height"]), (80, 25))
            self.assertEqual(r["encoding"], "cp437")
            self.assertIn("preview.png", r["files"])
            pixels, _w, _h = _png_pixels(mono / "preview.png")
            self.assertTrue(pixels)

    def test_arbitrary_scene_exceptions_report_json(self):
        """Every exception from author-supplied scene code honours the CLI contract."""
        cases = {
            "NameError": "def build_scene():\n    return undefined_name\n",
            "RuntimeError": "def build_scene():\n    raise RuntimeError('boom')\n",
            "TypeError": "def build_scene():\n    return 1 + 'two'\n",
            "KeyError": "def build_scene():\n    return {}['missing']\n",
            "ZeroDivisionError": "def build_scene():\n    return 1 / 0\n",
        }
        for expected, source in cases.items():
            with self.subTest(exception=expected), tempfile.TemporaryDirectory() as td:
                scene = Path(td) / "broken.py"
                scene.write_text(source)
                out = Path(td) / "out"
                code = self._run(str(scene), "--target", "snes",
                                 "-o", str(out), "--json")
                self.assertEqual(code, 1)
                report_path = out / "art_report.json"
                self.assertTrue(report_path.is_file())
                report = json.loads(report_path.read_text())
                self.assertFalse(report["ok"])
                self.assertTrue(report["error"])
                self.assertEqual(report["target_id"], "snes")
                self.assertIsNone(report["profile"])

    def test_scene_exception_without_json_flag(self):
        with tempfile.TemporaryDirectory() as td:
            scene = Path(td) / "broken.py"
            scene.write_text("def build_scene():\n    raise RuntimeError('boom')\n")
            out = Path(td) / "out"
            code = self._run(str(scene), "--target", "snes", "-o", str(out))
            self.assertEqual(code, 1)
            self.assertFalse(json.loads((out / "art_report.json").read_text())["ok"])

    def test_missing_default_profile(self):
        with tempfile.TemporaryDirectory() as td:
            packs = Path(td) / "packs"
            packs.mkdir()
            shutil.copytree(ROOT / "tests/fixtures/profiles/fixture-pc",
                            packs / "fixture-pc")
            platform = packs / "fixture-pc/platform.yaml"
            platform.write_text(platform.read_text().replace(
                "default_profile: fixture-colour", "default_profile: missing"))
            out = Path(td) / "out"
            code = self._run("builtin:martian_compound", "--target", "fixture-pc",
                             "--targets-dir", str(packs), "-o", str(out), "--json")
            self.assertEqual(code, 1)
            self.assertFalse(json.loads((out / "art_report.json").read_text())["ok"])


class TestPreviewPixelFidelity(unittest.TestCase):
    """ART-FORGE close-1: nearest-neighbour upscaling, no aliasing, glyph bounds."""

    def _assert_nearest_neighbour(self, panel, source, scale=2):
        self.assertEqual((len(panel), len(panel[0])),
                         (scale * len(source), scale * len(source[0])))
        for y, row in enumerate(source):
            for x, pixel in enumerate(row):
                for dy in range(scale):
                    for dx in range(scale):
                        self.assertEqual(panel[y * scale + dy][x * scale + dx],
                                         pixel, (x, y, dx, dy))

    def test_simple_panel_nearest_neighbour(self):
        b = _buffers()
        panel = preview_mod._simple_panel(b.rgb, 2)
        self._assert_nearest_neighbour(panel, b.rgb)
        self.assertIsNot(panel[0], panel[1])

    def test_normals_panel_nearest_neighbour(self):
        b = _buffers()
        panel = preview_mod._normals_panel(b, 2)
        expected = [[preview_mod.EMPTY if n is None else
                     tuple(preview_mod._clamp((v * 0.5 + 0.5) * 255) for v in n)
                     for n in row] for row in b.normals]
        self._assert_nearest_neighbour(panel, expected)
        self.assertIsNot(panel[0], panel[1])

    def test_depth_panel_nearest_neighbour(self):
        b = _buffers()
        panel = preview_mod._depth_panel(b, 2)
        depths = [d for row in b.depth for d in row if d is not None]
        lo, hi = (min(depths), max(depths)) if depths else (0.0, 0.0)
        span = hi - lo
        expected = [[preview_mod.EMPTY if d is None else
                     (preview_mod._clamp((d - lo) * 255 / span),) * 3
                     for d in row] for row in b.depth]
        self._assert_nearest_neighbour(panel, expected)
        self.assertIsNot(panel[0], panel[1])

    def test_contact_sheet_scene_is_not_tiled(self):
        """Panel 2 of the real PNG holds one crisp 2x scene, not two copies."""
        with tempfile.TemporaryDirectory() as td:
            b = _buffers()
            out = Path(td) / "preview.png"
            render_contact_sheet(b, _packed(b), out, scale=2)
            pixels, w, _h = _png_pixels(out)
            pad, label_h = preview_mod.PAD, preview_mod.LABEL_H
            pw, ph = 32, 32
            px0, py0 = pad + (pw + pad), pad  # panel 2 (0-indexed i=1)
            for y, row in enumerate(b.rgb):
                for x, pixel in enumerate(row):
                    for dy in range(2):
                        for dx in range(2):
                            self.assertEqual(pixels[(py0 + 2 * y + dy) * w
                                                    + px0 + 2 * x + dx], pixel)

    def test_tilemap_border_is_one_source_pixel_thick(self):
        b = _buffers(16, 16)
        panel = preview_mod._reuse_panel(b, _packed(b), 2)
        # 8*scale > 2, so the top border must be exactly one output scanline.
        x_mid = 4 * 2 + 1
        self.assertEqual(panel[0][x_mid], preview_mod.CYAN)
        self.assertNotEqual(panel[1][x_mid], preview_mod.CYAN)
        self.assertEqual(panel[15][x_mid], preview_mod.CYAN)

    def test_bitmap_foreground_is_single_pass_blend(self):
        b = _buffers()
        panel = preview_mod._reuse_panel(b, _packed(b, "bitmap"), 2)
        # Use a material-bearing source pixel so the 50/50 blend applies.
        sx, sy = next((x, y) for y in range(b.height) for x in range(b.width)
                      if b.materials[y][x] is not None)
        qx, qy, qz = _packed(b, "bitmap").quantized_rgb[sy][sx]
        expected = preview_mod._mix((qx // 3, qy // 3, qz // 3),
                                    preview_mod.CYAN, 0.5)
        self.assertEqual(panel[2 * sy][2 * sx], expected)
        self.assertEqual(panel[2 * sy + 1][2 * sx + 1], expected)

    def test_draw_glyph_stays_inside_cell(self):
        rows = [[(0, 0, 0)] * 12 for _ in range(16)]
        preview_mod._draw_glyph(rows, "█", 2, 1, 6, 8, preview_mod.CYAN, 12, 16)
        for y in range(16):
            for x in range(12):
                inside = 2 <= x < 8 and 1 <= y < 9
                if inside:
                    self.assertEqual(rows[y][x], preview_mod.CYAN)
                else:
                    self.assertEqual(rows[y][x], (0, 0, 0), (x, y))
        # A sparse glyph paints strictly fewer pixels than a full one.
        sparse = [[(0, 0, 0)] * 12 for _ in range(16)]
        preview_mod._draw_glyph(sparse, ".", 2, 1, 6, 8,
                                preview_mod.CYAN, 12, 16)
        self.assertEqual(sum(p == preview_mod.CYAN
                             for row in sparse for p in row), 2)
        self.assertLess(sum(p == preview_mod.CYAN for row in sparse for p in row),
                        sum(p == preview_mod.CYAN for row in rows for p in row))

    def test_text_packed_panel_bounds(self):
        pf = {"id": "test", "display": {"ui_paradigm": "text_grid",
                                        "columns": 4, "rows": 4,
                                        "charset": "cp437"}}
        b = _buffers(16, 16)
        art = pack_render(b, pf)
        panel = preview_mod._text_packed_panel(art, 32, 32)
        cw, ch_h, ox, oy, _lines = preview_mod._text_layout(art, 32, 32)
        self.assertGreaterEqual(cw, 5)
        self.assertGreaterEqual(ch_h, 7)
        cells = [(ox + cx * cw, oy + cy * ch_h, cw, ch_h)
                 for cy in range(len(_lines))
                 for cx in range(len(_lines[cy]))]
        for y, row in enumerate(panel):
            for x, p in enumerate(row):
                if p != preview_mod.GREEN:
                    continue
                self.assertTrue(any(x0 <= x < x0 + cw and y0 <= y < y0 + ch_h
                                    for x0, y0, cw, ch_h in cells), (x, y))


if __name__ == "__main__":
    unittest.main()
