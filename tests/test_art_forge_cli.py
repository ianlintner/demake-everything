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


if __name__ == "__main__":
    unittest.main()
