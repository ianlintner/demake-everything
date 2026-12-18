"""BlockCraft Color (showcases/blockcraft-gbc): IR, symbol-addressed QA, ROM and cut sheet."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from dmk.adapters.emu_qa import load_symbols, resolve_symbols
from dmk.cutsheet import render_cutsheet
from dmk.validator import load_yaml, validate_demake
from dmk.verifiers import get_verifier

ROOT = Path(__file__).resolve().parent.parent
SHOWCASE = ROOT / "showcases" / "blockcraft-gbc"
ROM = SHOWCASE / "build" / "blockcraft-98.gbc"
SYM = SHOWCASE / "build" / "blockcraft-98.sym"


def ram_refs(plan: dict) -> list[tuple[str, object]]:
    """Every (kind, ref) RAM reference in the plan's qa_script."""
    refs: list[tuple[str, object]] = []
    for step in plan["qa_script"]:
        if "assert_ram" in step:
            refs.append(("assert_ram", step["assert_ram"]["addr"]))
        for ref in step.get("read_ram", []):
            refs.append(("read_ram", ref))
    return refs


class TestBlockCraftGbc(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(SHOWCASE.is_dir(), f"missing {SHOWCASE}")
        self.plan = load_yaml(SHOWCASE / "demake-plan.yaml")

    def test_plan_identity(self) -> None:
        self.assertEqual(self.plan["id"], "blockcraft-gbc")
        self.assertEqual(self.plan["title"], "BlockCraft '98 (2D Game Boy Color Demake)")
        self.assertEqual(self.plan["source_id"], "voxel-sandbox-3d")
        self.assertEqual(self.plan["target_id"], "gbc")
        self.assertEqual(
            self.plan["artifacts"],
            [{"kind": "rom", "format": "gb-cgb", "path": "build/blockcraft-98.gbc", "budget": {"max_kb": 32}}],
        )

    def test_check_passes(self) -> None:
        res = validate_demake(SHOWCASE, targets_dir=ROOT / "targets")
        self.assertTrue(res.ok, res.errors)

    def test_ram_steps_use_symbol_names_and_resolve(self) -> None:
        refs = ram_refs(self.plan)
        self.assertGreaterEqual(len(refs), 6, "qa_script should assert real game state")
        for kind, ref in refs:
            with self.subTest(kind=kind, ref=ref):
                assert isinstance(ref, str)
                self.assertFalse(ref.lower().startswith("0x"), f"{kind} uses a hex address: {ref}")
                self.assertFalse(ref.isdigit(), f"{kind} uses a numeric address: {ref}")
        for step in self.plan["qa_script"]:
            self.assertNotIn("probe", step, "showcase qa_script steps must not carry probe tags")
        self.assertTrue(SYM.is_file(), f"missing {SYM}")
        symbols = load_symbols(SYM)
        self.assertTrue(symbols, "no symbols parsed")
        resolved = resolve_symbols(self.plan["qa_script"], symbols)  # KeyError on unknown symbol
        for step in resolved:
            if "assert_ram" in step:
                self.assertTrue(step["assert_ram"]["addr"].startswith("0x"))

    def test_rom_is_color_only_and_verifies(self) -> None:
        self.assertTrue(ROM.is_file(), f"missing {ROM}")
        data = ROM.read_bytes()
        self.assertEqual(data[0x0143], 0xC0)
        result = get_verifier("gb_cgb").verify(ROM, {"max_kb": 32}, {})
        self.assertEqual(result.errors, [], result.errors)
        self.assertLessEqual(ROM.stat().st_size, 32 * 1024)

    def test_no_stray_build_files(self) -> None:
        build = SHOWCASE / "build"
        self.assertEqual(sorted(p.name for p in build.iterdir()),
                         ["blockcraft-98.gbc", "blockcraft-98.sym"])

    def test_qa_report_records_colour_and_asserts(self) -> None:
        report = json.loads((SHOWCASE / "qa" / "qa-report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertTrue(report["all_asserts_ok"])
        self.assertTrue(report["any_non_blank"])
        self.assertTrue(report["any_motion"])
        colours = [c.get("unique_colors", 0) for c in report.get("frames", [])]
        self.assertTrue(any(n > 4 for n in colours), f"unique_colors per capture: {colours}")
        self.assertTrue((SHOWCASE / "qa" / "qa-contact-sheet.png").is_file())

    def test_cutsheet_has_no_drift(self) -> None:
        committed = (SHOWCASE / "CUTSHEET.md").read_text(encoding="utf-8")
        self.assertEqual(committed, render_cutsheet(SHOWCASE, targets_dir=ROOT / "targets"))


if __name__ == "__main__":
    unittest.main()
