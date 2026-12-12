"""Unit tests for Demake Everything deterministic schema & capability gate."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from dmk.cutsheet import render_cutsheet
from dmk.adapters.emu_qa import load_symbols, resolve_symbols
from dmk.validator import REPO_ROOT, validate_demake, verify_gb_rom, verify_snes_rom
from dmk.web import build_web_showcase

SHOWCASE = REPO_ROOT / "showcases" / "agent-chat-gb"


FIXTURES = REPO_ROOT / "tests" / "fixtures" / "v1"


class TestDemakeValidator(unittest.TestCase):
    def test_schema10_showcase_works_through_all_readers(self) -> None:
        # SPEC-V2 section 7: 1.0 files stay valid; the loader upgrades in memory.
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "agent-chat-gb"
            shutil.copytree(SHOWCASE, work, ignore=shutil.ignore_patterns("build", "qa"))
            shutil.copy(FIXTURES / "agent-chat-plan.yaml", work / "demake-plan.yaml")
            shutil.copy(FIXTURES / "agent-chat-source.yaml", work / "source-spec.yaml")
            for asset in (SHOWCASE / "build").glob("*.gb"):
                (work / "build").mkdir(exist_ok=True)
                shutil.copy(asset, work / "build" / asset.name)
            res = validate_demake(work)
            self.assertTrue(res.ok, res.errors)
            self.assertTrue(any("1.0" in w for w in res.warnings))
            md = render_cutsheet(work)
            self.assertIn("# Demake Cut Sheet", md)
            manifest = build_web_showcase(Path(tmp) / "site", showcases_dir=Path(tmp))
            self.assertIn("agent-chat-gb", [s["slug"] for s in manifest["showcases"]])

    def test_unknown_target_id_is_a_validation_error(self) -> None:
        for fixture, label in (("demake-plan.yaml", "v2"), ("agent-chat-plan.yaml", "v1")):
            with self.subTest(kind=label), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp) / "bad-target"
                shutil.copytree(SHOWCASE, work, ignore=shutil.ignore_patterns("build", "qa"))
                plan_path = work / "demake-plan.yaml"
                if fixture != "demake-plan.yaml":
                    shutil.copy(FIXTURES / fixture, plan_path)
                plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
                plan["target_id"] = "not-a-pack"
                plan_path.write_text(yaml.safe_dump(plan), encoding="utf-8")
                res = validate_demake(work)
                self.assertFalse(res.ok)
                self.assertTrue(any("not-a-pack" in err for err in res.errors))

    def test_agent_chat_gb_plan_passes(self) -> None:
        res = validate_demake(SHOWCASE)
        self.assertTrue(res.ok, f"Expected valid plan, got errors: {res.errors}")
        self.assertEqual(res.summary["target"], "Nintendo Game Boy (DMG-01)")
        self.assertGreaterEqual(res.summary["dispositions"]["drop"], 1)
        self.assertGreaterEqual(res.summary["dispositions"]["substitute"], 1)

    def test_illegal_network_keep_on_gameboy_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "bad-showcase"
            shutil.copytree(SHOWCASE, work, ignore=shutil.ignore_patterns("build", "qa"))
            plan_path = work / "demake-plan.yaml"
            plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            for d in plan["dispositions"]:
                if d["feature_id"] == "llm_gateway":
                    d["action"] = "keep"
            plan_path.write_text(yaml.safe_dump(plan), encoding="utf-8")

            res = validate_demake(work)
            self.assertFalse(res.ok)
            self.assertTrue(any("llm_gateway" in err and "network" in err for err in res.errors))

    def test_illegal_button_mapping_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "bad-btn"
            shutil.copytree(SHOWCASE, work, ignore=shutil.ignore_patterns("build", "qa"))
            plan_path = work / "demake-plan.yaml"
            plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            plan["controls"].append({"button": "RIGHT_CLICK", "action": "Open context menu"})
            plan_path.write_text(yaml.safe_dump(plan), encoding="utf-8")

            res = validate_demake(work)
            self.assertFalse(res.ok)
            self.assertTrue(any("RIGHT_CLICK" in err for err in res.errors))

    def test_missing_feature_disposition_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "missing-feat"
            shutil.copytree(SHOWCASE, work, ignore=shutil.ignore_patterns("build", "qa"))
            plan_path = work / "demake-plan.yaml"
            plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            plan["dispositions"] = plan["dispositions"][:-1]
            plan_path.write_text(yaml.safe_dump(plan), encoding="utf-8")

            res = validate_demake(work)
            self.assertFalse(res.ok)
            self.assertTrue(any("Unaccounted source features" in err for err in res.errors))

    def test_cutsheet_renders_all_sections(self) -> None:
        md = render_cutsheet(SHOWCASE)
        self.assertIn("# Demake Cut Sheet", md)
        self.assertIn("## Kept (Direct Port)", md)
        self.assertIn("## Substituted (Era-Authentic Replacement)", md)
        self.assertIn("## Dropped (Out-of-Era / Unsupported)", md)

    def test_built_gb_rom_verifies(self) -> None:
        for rom in [
            SHOWCASE / "build" / "agent-chat-89.gb",
            REPO_ROOT / "showcases" / "blockcraft-gb" / "build" / "blockcraft-89.gb",
        ]:
            if rom.is_file():
                errs = verify_gb_rom(rom, 32)
                self.assertEqual(errs, [], f"{rom}: {errs}")

    def test_blockcraft_3d_to_2d_plan_passes_and_rejects_gpu3d_keep(self) -> None:
        bc = REPO_ROOT / "showcases" / "blockcraft-gb"
        res = validate_demake(bc)
        self.assertTrue(res.ok, f"Expected valid blockcraft plan, got: {res.errors}")
        self.assertGreaterEqual(res.summary["dispositions"]["substitute"], 2)

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "bad-3d"
            shutil.copytree(bc, work, ignore=shutil.ignore_patterns("build", "qa"))
            plan_path = work / "demake-plan.yaml"
            plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            for d in plan["dispositions"]:
                if d["feature_id"] == "voxel_world_3d":
                    d["action"] = "keep"
            plan_path.write_text(yaml.safe_dump(plan), encoding="utf-8")
            bad = validate_demake(work)
            self.assertFalse(bad.ok)
            self.assertTrue(any("voxel_world_3d" in e and "gpu_3d" in e for e in bad.errors))

    def test_web_showcase_builds_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            manifest = build_web_showcase(out)
            slugs = [s["slug"] for s in manifest["showcases"]]
            self.assertIn("blockcraft-gb", slugs)
            self.assertIn("agent-chat-gb", slugs)
            self.assertIn("blockcraft-snes", slugs)
            self.assertTrue((out / "snes.js").is_file())
            self.assertFalse((out / "snes-player.html").exists())
            self.assertTrue((out / "vendor" / "lakesnes.wasm").is_file())
            self.assertTrue((out / "index.html").is_file())
            self.assertTrue((out / ".nojekyll").is_file())
            self.assertTrue((out / "vendor" / "binjgb.wasm").is_file())
            for sc in manifest["showcases"]:
                self.assertTrue((out / sc["rom_url"]).is_file())
                self.assertTrue((out / sc["contact_sheet_url"]).is_file())
            manifest_text = (out / "manifest.json").read_text(encoding="utf-8")
            self.assertNotIn("/home/", manifest_text)

    def test_snes_plan_and_rom(self) -> None:
        sn = REPO_ROOT / "showcases" / "blockcraft-snes"
        res = validate_demake(sn)
        self.assertTrue(res.ok, res.errors)
        self.assertEqual(res.summary["target"], "Super Nintendo Entertainment System (SNES / Super Famicom)")
        rom = sn / "build" / "blockcraft-93.sfc"
        if rom.is_file():
            self.assertEqual(verify_snes_rom(rom, 256), [])
            corrupt = bytearray(rom.read_bytes())
            corrupt[0x100] ^= 0xFF
            with tempfile.TemporaryDirectory() as tmp:
                bad = Path(tmp) / "bad.sfc"
                bad.write_bytes(bytes(corrupt))
                self.assertTrue(any("Checksum mismatch" in e for e in verify_snes_rom(bad, 256)))

    def test_snes_plan_rejects_gb_only_buttons_misuse(self) -> None:
        sn = REPO_ROOT / "showcases" / "blockcraft-gb"
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "gb-with-l"
            shutil.copytree(sn, work, ignore=shutil.ignore_patterns("build", "qa"))
            plan_path = work / "demake-plan.yaml"
            plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            plan["controls"].append({"button": "L/R", "action": "shoulder buttons do not exist on DMG"})
            plan_path.write_text(yaml.safe_dump(plan), encoding="utf-8")
            bad = validate_demake(work)
            self.assertFalse(bad.ok)
            self.assertTrue(any("'L/R'" in e for e in bad.errors))

    def test_qa_symbol_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sym = Path(tmp) / "game.sym"
            sym.write_text("; wla\n[labels]\n007e40c9 inv\n00:C0A0 _hp\n", encoding="utf-8")
            table = load_symbols(sym)
            self.assertEqual(table["inv"], 0x7E40C9)
            self.assertEqual(table["_hp"], 0xC0A0)
            steps = resolve_symbols(
                [{"read_ram": ["inv+1", "0x10"]}, {"assert_ram": {"addr": "_hp", "value": 3}}], table
            )
            self.assertEqual(steps[0]["read_ram"], ["0x7e40ca", "0x10"])
            self.assertEqual(steps[1]["assert_ram"]["addr"], "0xc0a0")
            self.assertEqual(steps[1]["assert_ram"]["label"], "_hp")
            with self.assertRaises(KeyError):
                resolve_symbols([{"read_ram": ["nope"]}], table)


if __name__ == "__main__":
    unittest.main()
