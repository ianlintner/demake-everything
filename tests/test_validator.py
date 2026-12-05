"""Unit tests for Demake Everything deterministic schema & capability gate."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from dmk.cutsheet import render_cutsheet
from dmk.validator import REPO_ROOT, validate_demake, verify_gb_rom
from dmk.web import build_web_showcase

SHOWCASE = REPO_ROOT / "showcases" / "agent-chat-gb"


class TestDemakeValidator(unittest.TestCase):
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
            self.assertTrue((out / "index.html").is_file())
            self.assertTrue((out / ".nojekyll").is_file())
            self.assertTrue((out / "vendor" / "binjgb.wasm").is_file())
            for sc in manifest["showcases"]:
                self.assertTrue((out / sc["rom_url"]).is_file())
                self.assertTrue((out / sc["contact_sheet_url"]).is_file())
            manifest_text = (out / "manifest.json").read_text(encoding="utf-8")
            self.assertNotIn("/home/", manifest_text)


if __name__ == "__main__":
    unittest.main()
