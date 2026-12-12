"""Tests for SPEC-V2 ticket 1: input model, artifact kinds, timing, migration.

Written before the implementation; see tests/test_v2_schema.py for the
verifier/migration tests and tests/test_rom_fixity.py for the ROM pins.
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from dmk.cutsheet import render_cutsheet
from dmk.validator import REPO_ROOT, validate_demake

SHOWCASES = REPO_ROOT / "showcases"
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "v1"


def copy_showcase(name: str, dest: Path) -> Path:
    work = dest / name
    shutil.copytree(SHOWCASES / name, work, ignore=shutil.ignore_patterns("build", "qa"))
    return work


def rewrite_plan(work: Path, mutate) -> None:
    path = work / "demake-plan.yaml"
    plan = yaml.safe_load(path.read_text(encoding="utf-8"))
    mutate(plan)
    path.write_text(yaml.safe_dump(plan, sort_keys=False), encoding="utf-8")


def rewrite_platform(target: str, dest: Path, mutate) -> None:
    src = REPO_ROOT / "targets" / target / "platform.yaml"
    tgt = dest / "targets" / target / "platform.yaml"
    tgt.parent.mkdir(parents=True)
    shutil.copy2(src, tgt)
    plat = yaml.safe_load(tgt.read_text(encoding="utf-8"))
    mutate(plat)
    tgt.write_text(yaml.safe_dump(plat, sort_keys=False), encoding="utf-8")


class TestV2Rejections(unittest.TestCase):
    def test_keyboard_control_not_on_target_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = copy_showcase("agent-chat-gb", Path(tmp))
            rewrite_plan(work, lambda p: p["controls"].append({"key": "F11", "action": "Restart"}))
            res = validate_demake(work)
            self.assertFalse(res.ok)
            self.assertTrue(
                any(e == "controls[6].key: 'F11' is not a key on gameboy" for e in res.errors), res.errors
            )

    def test_artifact_over_budget_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = copy_showcase("blockcraft-gb", Path(tmp))
            rewrite_plan(work, lambda p: p["artifacts"][0].update(budget={"max_kb": 64}))
            res = validate_demake(work)
            self.assertFalse(res.ok)
            self.assertTrue(
                any("artifacts[0].budget.max_kb" in e and "limit" in e for e in res.errors),
                res.errors,
            )

    def test_wrong_timing_type_is_rejected_naming_field(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = copy_showcase("agent-chat-gb", root)
            rewrite_platform(
                "gameboy", root,
                lambda p: p["timing"].update(chars_per_second="ten"),
            )
            res = validate_demake(work, targets_dir=root / "targets")
            self.assertFalse(res.ok)
            self.assertTrue(
                any("timing.chars_per_second" in e and "'ten'" in e for e in res.errors),
                res.errors,
            )

    def test_v1_files_are_accepted_with_deprecation_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = copy_showcase("agent-chat-gb", root)
            for p, fixture in (
                (work / "source-spec.yaml", "agent-chat-source.yaml"),
                (work / "demake-plan.yaml", "agent-chat-plan.yaml"),
            ):
                shutil.copy2(FIXTURES / fixture, p)
            plat = root / "targets" / "gameboy" / "platform.yaml"
            plat.parent.mkdir(parents=True)
            shutil.copy2(REPO_ROOT / "tests" / "fixtures" / "v1" / "gameboy-platform.yaml", plat)
            res = validate_demake(work, targets_dir=root / "targets")
            self.assertTrue(res.ok, res.errors)
            self.assertGreaterEqual(
                len([w for w in res.warnings if "schema 1.0 is deprecated" in w]), 3
            )

    def test_cutsheets_byte_identical(self) -> None:
        for name in ("agent-chat-gb", "blockcraft-gb", "blockcraft-snes"):
            with self.subTest(showcase=name):
                expected = (SHOWCASES / name / "CUTSHEET.md").read_bytes()
                self.assertEqual(render_cutsheet(SHOWCASES / name).encode("utf-8"), expected)


if __name__ == "__main__":
    unittest.main()
