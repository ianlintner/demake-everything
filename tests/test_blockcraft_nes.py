"""BlockCraft NES (showcases/blockcraft-nes): IR, symbol-addressed QA, ROM, clip, cut sheet and hub entry."""
from __future__ import annotations

import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path

from dmk.adapters.emu_qa import load_symbols, resolve_symbols
from dmk.cutsheet import render_cutsheet
from dmk.validator import load_yaml, validate_demake
from dmk.verifiers import get_verifier
from dmk.web import build_web_showcase

ROOT = Path(__file__).resolve().parent.parent
SHOWCASES = ROOT / "showcases"
NES = SHOWCASES / "blockcraft-nes"
GBC = SHOWCASES / "blockcraft-gbc"
ROM = NES / "build" / "blockcraft-85.nes"
SYM = NES / "build" / "blockcraft-85.sym"


def ram_refs(plan: dict) -> list[tuple[str, object]]:
    """Every (kind, ref) RAM reference in the plan's qa_script."""
    refs: list[tuple[str, object]] = []
    for step in plan["qa_script"]:
        if "assert_ram" in step:
            refs.append(("assert_ram", step["assert_ram"]["addr"]))
        for ref in step.get("read_ram", []):
            refs.append(("read_ram", ref))
    return refs


class TestSymbolAddressedPlans(unittest.TestCase):
    """The GBC and NES showcases both address RAM by symbol, never by number."""

    def _check(self, showcase: Path, sym: Path) -> None:
        self.assertTrue(showcase.is_dir(), f"missing {showcase}")
        plan = load_yaml(showcase / "demake-plan.yaml")
        refs = ram_refs(plan)
        self.assertGreaterEqual(len(refs), 6, "qa_script should assert real game state")
        for kind, ref in refs:
            with self.subTest(kind=kind, ref=ref):
                self.assertIsInstance(ref, str, f"{kind} must name a symbol, got {ref!r}")
                self.assertFalse(str(ref).lower().startswith("0x"), f"{kind} uses a hex address: {ref}")
                self.assertFalse(str(ref).isdigit(), f"{kind} uses a numeric address: {ref}")
        for step in plan["qa_script"]:
            self.assertNotIn("probe", step, "showcase qa_script steps must not carry probe tags")
        self.assertTrue(sym.is_file(), f"missing {sym}")
        symbols = load_symbols(sym)
        self.assertTrue(symbols, "no symbols parsed")
        resolved = resolve_symbols(plan["qa_script"], symbols)  # KeyError on an unknown symbol
        for step in resolved:
            if "assert_ram" in step:
                self.assertTrue(step["assert_ram"]["addr"].startswith("0x"))

    def test_gbc_plan_uses_symbols_and_resolves(self) -> None:
        self._check(GBC, GBC / "build" / "blockcraft-98.sym")

    def test_nes_plan_uses_symbols_and_resolves(self) -> None:
        self._check(NES, SYM)


class TestBlockCraftNes(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(NES.is_dir(), f"missing {NES}")
        self.plan = load_yaml(NES / "demake-plan.yaml")

    def test_plan_identity(self) -> None:
        self.assertEqual(self.plan["id"], "blockcraft-nes")
        self.assertEqual(self.plan["title"], "BlockCraft '85 (2D NES Demake)")
        self.assertEqual(self.plan["source_id"], "voxel-sandbox-3d")
        self.assertEqual(self.plan["target_id"], "nes")
        self.assertEqual(
            self.plan["artifacts"],
            [{"kind": "rom", "format": "nes-ines", "path": "build/blockcraft-85.nes", "budget": {"max_kb": 64}}],
        )

    def test_check_passes(self) -> None:
        res = validate_demake(NES, targets_dir=ROOT / "targets")
        self.assertTrue(res.ok, res.errors)

    def test_qa_script_has_four_captures(self) -> None:
        captures = [s for s in self.plan["qa_script"] if "capture" in s]
        self.assertGreaterEqual(len(captures), 4, "emu-qa returns an invalid clip for fewer captures")

    def test_rom_verifies_and_fits_budget(self) -> None:
        self.assertTrue(ROM.is_file(), f"missing {ROM}")
        result = get_verifier("nes_ines").verify(ROM, {"max_kb": 64}, {})
        self.assertEqual(result.errors, [], result.errors)
        self.assertLessEqual(ROM.stat().st_size, 64 * 1024)

    def test_rom_and_sym_are_present(self) -> None:
        self.assertTrue(ROM.is_file())
        self.assertTrue(SYM.is_file())

    def test_qa_report_records_asserts_and_clip(self) -> None:
        report = json.loads((NES / "qa" / "qa-report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertTrue(report["all_asserts_ok"])
        self.assertTrue(report["any_non_blank"])
        self.assertTrue(report["any_motion"])
        self.assertEqual(report["local_clip"], "qa-clip.mp4")
        self.assertTrue((NES / "qa" / "qa-contact-sheet.png").is_file())
        clip = NES / "qa" / "qa-clip.mp4"
        self.assertTrue(clip.is_file(), f"missing {clip}")
        self.assertEqual(clip.read_bytes()[4:8], b"ftyp", "qa-clip.mp4 is not an MP4 (no ftyp box)")

    def test_cutsheet_has_no_drift(self) -> None:
        committed = (NES / "CUTSHEET.md").read_text(encoding="utf-8")
        self.assertEqual(committed, render_cutsheet(NES, targets_dir=ROOT / "targets"))

    def test_hub_lists_five_showcases_with_download_and_clip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            manifest = build_web_showcase(site, showcases_dir=SHOWCASES, targets_dir=ROOT / "targets")
            self.assertEqual(len(manifest["showcases"]), 5, [s["slug"] for s in manifest["showcases"]])
            sc = next(s for s in manifest["showcases"] if s["slug"] == "blockcraft-nes")
            self.assertEqual(sc["player"], "none")
            self.assertEqual(sc["rom_ext"], ".nes")
            self.assertTrue(sc["rom_url"])
            self.assertTrue(sc["clip_url"])
            self.assertTrue((site / sc["clip_url"]).is_file(), "clip not copied into the bundle")
            self.assertTrue((site / sc["rom_url"]).is_file(), "ROM not copied into the bundle")


def gbdk_upload(data: list[int]) -> list[str]:
    """Pixels the PPU shows for one tile sent through GBDK's set_bkg_data / set_sprite_data.

    The mos6502 uploader (set_data.s) writes source bytes 0,2,..14 to pattern plane 0 and
    bytes 1,3,..15 to plane 1. This models that routine, not our encoder.
    """
    pattern = data[0:16:2] + data[1:16:2]
    return [
        "".join(str((pattern[y] >> (7 - x) & 1) | (pattern[y + 8] >> (7 - x) & 1) << 1) for x in range(8))
        for y in range(8)
    ]


def c_array(path: Path, name: str) -> list[int]:
    """Bytes of a `uint8_t NAME[..] = {...};` initialiser."""
    match = re.search(rf"\b{name}(?:\[\d*\])+\s*=\s*\{{(.*?)\}};", path.read_text(encoding="utf-8"), re.S)
    assert match, f"{name} not found in {path.name}"
    body = re.sub(r"/\*.*?\*/", "", match.group(1), flags=re.S)
    return [int(value, 16) for value in re.findall(r"0x[0-9A-Fa-f]+", body)]


class TestNesTileUpload(unittest.TestCase):
    def test_encoder_rows_survive_the_gbdk_uploader(self) -> None:
        spec = importlib.util.spec_from_file_location("nes_gen_tiles", NES / "tools" / "gen_tiles.py")
        assert spec and spec.loader
        gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gen)
        rows = ["1.......", ".2......", "..3.....", "11......", "222.....", "3333....", "123.....", ".......1"]
        self.assertEqual(gbdk_upload(gen.encode_tile(rows)), [row.replace(".", "0") for row in rows])

    def test_committed_font_glyph_uploads_legibly(self) -> None:
        tiles = c_array(NES / "src" / "tiles.h", "BG_TILES")
        offset = ord("F") * 16
        self.assertEqual(
            gbdk_upload(tiles[offset:offset + 16]),
            ["33333333", "31111133", "31333333", "31333333", "31111333", "31333333", "31333333", "31333333"],
        )

    def test_committed_sprite_uploads_with_its_colour_indices(self) -> None:
        tiles = c_array(NES / "src" / "tiles.h", "SPR_TILES")
        offset = 4 * 16  # SPR_SLIME0
        self.assertEqual(
            gbdk_upload(tiles[offset:offset + 16]),
            ["00000000", "00001111", "00112222", "01222222", "12212222", "12222222", "12222222", "03333333"],
        )


class TestNesPalettes(unittest.TestCase):
    """The bulk setters read four groups of four; the library owns the packed shadow behind them."""

    MAIN = NES / "src" / "main.c"

    def test_palettes_go_through_the_public_bulk_setters(self) -> None:
        source = self.MAIN.read_text(encoding="utf-8")
        self.assertNotIn("_crt0_paletteShadow", source)
        self.assertRegex(source, r"set_bkg_palette\(0, 4, BG_PAL\[day_phase\]\);")
        self.assertRegex(source, r"set_sprite_palette\(0, 4, SPR_PAL\);")

    def test_sprite_palettes_have_a_stride_of_four(self) -> None:
        colours = c_array(self.MAIN, "SPR_PAL")
        self.assertEqual(len(colours), 16)
        self.assertEqual(
            [colours[group * 4 + 1:group * 4 + 4] for group in range(4)],
            [[0x0F, 0x12, 0x36], [0x28, 0x28, 0x28], [0x3A, 0x2A, 0x0A], [0x06, 0x16, 0x0F]],
        )


if __name__ == "__main__":
    unittest.main()
