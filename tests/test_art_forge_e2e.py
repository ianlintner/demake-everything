"""ART-FORGE ticket 4: builtin dungeon_keep and hardware encoder parity proof."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from dmk.art import build_dungeon_keep, load_scene, render_scene
from dmk.art.pack import encode_tile_2bpp, encode_tile_4bpp
from dmk.art.palettes import rgb_to_bgr555
from dmk.cli import main
from dmk.rules.profiles import _png_pixels, frame_colours_legal

ROOT = Path(__file__).resolve().parent.parent


def _load_tool(path: Path, name: str):
    """Import a showcase build tool without touching its shipped ROM output."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GB_TOOL = _load_tool(ROOT / "showcases/blockcraft-gb/tools/gen_tiles.py",
                     "dmk_e2e_gen_tiles")
SNES_TOOL = _load_tool(ROOT / "showcases/blockcraft-snes/tools/gen_assets.py",
                       "dmk_e2e_gen_assets")


def _synthetic_pack(root: Path, pack_id: str, *, ui: str, width: int = 320,
                    height: int = 200, charset: str | None = None,
                    palette: bool = False) -> Path:
    """Write a minimal target pack into a temp dir for bitmap/text_grid runs."""
    pack = root / pack_id
    pack.mkdir(parents=True)
    if ui == "text_grid":
        display = (f"display: {{ui_paradigm: text_grid, columns: {width}, "
                   f"rows: {height}, charset: {charset or 'cp437'}}}")
    else:
        display = (f"display: {{ui_paradigm: bitmap, width: {width}, "
                   f"height: {height}, max_colors: 16}}")
    pal = ""
    if palette:
        pal = ("\npalette:\n  colors: ['#000000', '#ffffff', '#808080', "
               "'#ff0000']\n  max_on_screen: 4\n")
    (pack / "platform.yaml").write_text(
        'schema_version: "2.0"\n'
        f'id: {pack_id}\n'
        f'name: "Synthetic {pack_id}"\n'
        'era: "test"\n'
        'hardware: {cpu: "test", ram_kb: 1, audio_channels: 1}\n'
        f'{display}\n'
        'input: {keyboard: {layout: pc-83, keys: [A], aliases: {}, case: mixed}}\n'
        'capabilities: {network: none, auth: none, pointer: none, '
        'keyboard_full: full, filesystem: none, database: none, '
        'realtime_clock: none, gpu_3d: none, high_res_text: full, '
        'audio_voice: none, multitasking: none, browser_dom: none}\n'
        'timing: {boot_seconds: 1, frame_rate_hz: 60}\n'
        f'artifacts: [{{kind: executable, format: bin, ext: .bin, '
        f'verifier: size_only, limits: {{max_kb: 64}}}}]\n'
        'toolchain: {name: "test", build_script: build.sh}\n'
        'emulator: {adapter: test, core: "test"}\n' + pal,
        encoding="utf-8")
    return pack


class TestDungeonKeep(unittest.TestCase):
    def test_scene_shape_and_materials(self):
        grid, cfg = build_dungeon_keep()
        self.assertEqual((grid.nx, grid.ny, grid.nz), (60, 60, 44))
        self.assertEqual((grid.ox, grid.oy, grid.oz), (-30, -30, -2))
        self.assertEqual((cfg.width, cfg.height, cfg.projection),
                         (128, 96, "iso"))
        self.assertGreater(grid.filled_count(), 5000)
        self.assertIn("dungeon_keep", load_scene.__globals__["BUILTIN_SCENES"])
        loaded_grid, loaded_cfg = load_scene("builtin:dungeon_keep")
        self.assertEqual(loaded_grid.filled_count(), grid.filled_count())
        self.assertEqual(loaded_cfg.width, 128)

    def test_cli_all_targets(self):
        for target, fmt in (("snes", "snes-4bpp"), ("gameboy", "gb-2bpp"),
                            ("gbc", "gbc-2bpp")):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as td:
                out = Path(td) / "out"
                code = main(["art", "builtin:dungeon_keep", "--target", target,
                             "--out", str(out), "--preview", "--json"])
                self.assertEqual(code, 0)
                r = json.loads((out / "art_report.json").read_text())
                self.assertTrue(r["ok"])
                self.assertEqual(r["format"], fmt)
                self.assertEqual(r["width"], 128)
                self.assertEqual(r["height"], 96)
                self.assertLessEqual(r["used_color_count"], 16)
                if target == "snes":
                    self.assertLessEqual(r["unique_tiles"], 128)
                if target == "gameboy":
                    self.assertEqual(r["palette_bytes"], 1)
                    self.assertEqual((out / "palette.pal").read_bytes(), b"\xe4")
                for name in ("art_assets.h", "art_report.json", "tiles.chr",
                             "tilemap.bin", "palette.pal", "preview.png"):
                    self.assertTrue((out / name).is_file(), name)
                pixels, w, h = _png_pixels(out / "preview.png")
                self.assertTrue(pixels)
                self.assertEqual(len(pixels), w * h)
                header = (out / "art_assets.h").read_text()
                for token in ("#ifndef", "#define", "#include <stdint.h>",
                              "static const", "#endif"):
                    self.assertIn(token, header)

    def test_martian_compound_existing_targets(self):
        for target in ("snes", "gameboy", "gbc"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as td:
                out = Path(td) / "out"
                code = main(["art", "builtin:martian_compound", "--target",
                             target, "--out", str(out), "--preview", "--json"])
                self.assertEqual(code, 0)
                r = json.loads((out / "art_report.json").read_text())
                self.assertTrue(r["ok"])
                if target == "snes":
                    self.assertLessEqual(r["unique_tiles"], 128)
                if target == "gameboy":
                    self.assertEqual(r["palette_bytes"], 1)
                    self.assertEqual((out / "palette.pal").read_bytes(), b"\xe4")
                self.assertTrue(_png_pixels(out / "preview.png")[0])

    def test_budget_failure_json_contract(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            code = main(["art", "builtin:dungeon_keep", "--target", "snes",
                         "--max-tiles", "1", "--out", str(out), "--json"])
            self.assertEqual(code, 1)
            r = json.loads((out / "art_report.json").read_text())
            self.assertFalse(r["ok"])
            self.assertTrue(r["error"])


class TestSyntheticPacks(unittest.TestCase):
    def test_bitmap_320x200(self):
        with tempfile.TemporaryDirectory() as td:
            packs = Path(td) / "packs"
            packs.mkdir()
            _synthetic_pack(packs, "synth-bitmap", ui="bitmap")
            out = Path(td) / "out"
            code = main(["art", "builtin:dungeon_keep", "--target",
                         "synth-bitmap", "--targets-dir", str(packs),
                         "--out", str(out), "--preview", "--json"])
            self.assertEqual(code, 0)
            r = json.loads((out / "art_report.json").read_text())
            self.assertTrue(r["ok"])
            self.assertEqual(r["format"], "bitmap")
            self.assertEqual((r["width"], r["height"]), (128, 96))
            self.assertEqual((out / "frame.bin").stat().st_size, 128 * 96)
            self.assertTrue(_png_pixels(out / "preview.png")[0])

    def test_text_grid_cp437(self):
        with tempfile.TemporaryDirectory() as td:
            packs = Path(td) / "packs"
            packs.mkdir()
            _synthetic_pack(packs, "synth-text", ui="text_grid", width=40,
                            height=25, charset="cp437")
            out = Path(td) / "out"
            code = main(["art", "builtin:dungeon_keep", "--target",
                         "synth-text", "--targets-dir", str(packs),
                         "--out", str(out), "--preview", "--json"])
            self.assertEqual(code, 0)
            r = json.loads((out / "art_report.json").read_text())
            self.assertTrue(r["ok"])
            self.assertEqual(r["format"], "text_grid")
            self.assertEqual(r["encoding"], "cp437")
            self.assertEqual((r["width"], r["height"]), (40, 25))
            self.assertEqual((out / "screen.bin").stat().st_size, 1000)
            self.assertTrue(_png_pixels(out / "preview.png")[0])

    def test_palette_block_frame_colours(self):
        with tempfile.TemporaryDirectory() as td:
            packs = Path(td) / "packs"
            packs.mkdir()
            _synthetic_pack(packs, "synth-pal", ui="bitmap", palette=True)
            out = Path(td) / "out"
            code = main(["art", "builtin:dungeon_keep", "--target",
                         "synth-pal", "--targets-dir", str(packs),
                         "--out", str(out), "--json"])
            self.assertEqual(code, 0)
            r = json.loads((out / "art_report.json").read_text())
            self.assertTrue(r["ok"])
            self.assertEqual((r["width"], r["height"]), (128, 96))
            self.assertEqual(r["palette_bytes"], 12)

            # The same profile checker used by pack_render, exercised directly:
            # a dark PNG passes the four-entry palette, pure green fails it.
            from dmk.art.render import write_png_rgb
            import yaml
            profile = yaml.safe_load((packs / "synth-pal" / "platform.yaml")
                                     .read_text())
            dark = write_png_rgb(
                Path(td) / "dark.png",
                [[(0, 0, 0)] * 8 for _ in range(8)])
            ok, reasons = frame_colours_legal(dark, profile)
            self.assertTrue(ok, reasons)
            reds = write_png_rgb(
                Path(td) / "red.png",
                [[(0xFF, 0x00, 0x00)] * 8 for _ in range(8)])
            ok2, reasons2 = frame_colours_legal(reds, profile)
            self.assertTrue(ok2, reasons2)
            greens = write_png_rgb(
                Path(td) / "green.png",
                [[(0x00, 0xFF, 0x00)] * 8 for _ in range(8)])
            ok3, reasons3 = frame_colours_legal(greens, profile)
            self.assertFalse(ok3)
            self.assertTrue(reasons3)


class TestHardwareEncoderParity(unittest.TestCase):
    """Byte-for-byte equality with the pinned clean-room showcase encoders."""

    def setUp(self):
        self.rows = [[(x * 3 + y * 5) % 4 for x in range(8)] for y in range(8)]

    def test_gb_ascii_rows_match_2bpp(self):
        chars = ".12#"
        ascii_rows = ["".join(chars[v] for v in row) for row in self.rows]
        expected = bytes(GB_TOOL.encode_tile(ascii_rows))
        self.assertEqual(expected, encode_tile_2bpp(self.rows))

    def test_enc2_matches_2bpp(self):
        self.assertEqual(SNES_TOOL.enc2(self.rows), encode_tile_2bpp(self.rows))

    def test_enc4_matches_4bpp(self):
        rows4 = [[(x * 3 + y * 5) % 16 for x in range(8)] for y in range(8)]
        self.assertEqual(SNES_TOOL.enc4(rows4), encode_tile_4bpp(rows4))

    def test_bgr555_matches(self):
        for rgb in ((0, 0, 0), (255, 255, 255), (18, 52, 86),
                    (0xF8, 0x00, 0x18), (1, 2, 3)):
            with self.subTest(rgb=rgb):
                self.assertEqual(SNES_TOOL.bgr555(rgb), rgb_to_bgr555(rgb))


if __name__ == "__main__":
    unittest.main()
