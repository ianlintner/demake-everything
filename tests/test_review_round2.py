"""Regression tests for review round 2 findings on PR #6 (SPEC-V2 sections 1, 3, 4, 7)."""
from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

import yaml

import dmk.cli as cli
import dmk.validator as validator
from dmk.cutsheet import render_cutsheet
from dmk.migrate import upgrade
from dmk.verifiers import get_verifier

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "v1"
SHOWCASE = REPO_ROOT / "showcases" / "agent-chat-gb"
ROM = SHOWCASE / "build" / "agent-chat-89.gb"


def _v1_showcase(tmp: Path) -> Path:
    """A valid 1.0 showcase: v1 source/plan plus a copied ROM and pack."""
    root = tmp / "showcase"
    root.mkdir()
    for name in ("agent-chat-source.yaml", "agent-chat-plan.yaml"):
        shutil.copy2(FIXTURES / name, root / ("source-spec.yaml" if "source" in name else "demake-plan.yaml"))
    build = root / "build"
    build.mkdir()
    shutil.copy2(ROM, build / ROM.name)
    targets = tmp / "targets"
    (targets / "gameboy").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "targets" / "gameboy" / "platform.yaml",
                 targets / "gameboy" / "platform.yaml")
    return root


class TestCutSheetV2Controls(unittest.TestCase):
    def test_key_control_and_empty_budget_render(self) -> None:
        """A key-only control and an artifact with no explicit budget must render."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "showcase"
            shutil.copytree(SHOWCASE, root, ignore=shutil.ignore_patterns("qa"))
            plan_path = root / "demake-plan.yaml"
            plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            plan["controls"] = [{"key": "F10", "action": "Open help"}, *plan["controls"]]
            plan["artifacts"][0].pop("budget", None)
            plan_path.write_text(yaml.safe_dump(plan, sort_keys=False), encoding="utf-8")
            md = render_cutsheet(root)
            self.assertIn("`F10` (key): Open help", md)
            self.assertIn("max 32 KB ROM", md)


class TestTranscriptBudgetEnforcement(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _pack(self, *, cps: float | None, baud: int | None = None, bits: int | None = None) -> dict:
        v1 = yaml.safe_load((FIXTURES / "snes-platform.yaml").read_text(encoding="utf-8"))
        platform = upgrade(v1)
        platform["display"] = {"ui_paradigm": "line_printer", "columns": 80, "charset": "ascii"}
        timing = {"boot_seconds": 1}
        if cps is not None:
            timing["chars_per_second"] = cps
        if baud is not None:
            timing["baud"] = baud
        if bits is not None:
            timing["bits_per_char"] = bits
        platform["timing"] = timing
        platform["artifacts"] = [{
            "kind": "transcript", "format": "tty-text", "ext": ".txt",
            "verifier": "transcript_text", "limits": {"max_lines": 100, "max_columns": 80},
        }]
        return platform

    def test_verifier_uses_derived_cps_and_own_charset(self) -> None:
        transcript = self.root / "out.txt"
        transcript.write_text("X" * 20, encoding="utf-8")
        # baud/bits derive 10 char/s: 20 chars in 2s exceeds a 1s budget.
        platform = self._pack(cps=None, baud=110, bits=11)
        platform["display"]["charset"] = "cp437"
        result = get_verifier("transcript_text").verify(
            transcript, {"max_seconds": 1, "charset": "cp437"}, platform)
        self.assertTrue(any("max_seconds" in e for e in result.errors), result)
        self.assertIsNotNone(result.facts.get("printing_seconds"))

    def test_unsupported_charset_still_checks_characters(self) -> None:
        transcript = self.root / "emoji.txt"
        transcript.write_text("HELLO 😀\n", encoding="utf-8")
        platform = self._pack(cps=10)
        result = get_verifier("transcript_text").verify(
            transcript, {"max_seconds": 100, "charset": "cp437"}, platform)
        self.assertTrue(any("charset" in e for e in result.errors), result)

    def test_build_fails_when_transcript_exceeds_max_session_seconds(self) -> None:
        targets = self.root / "targets"
        pack_dir = targets / "snes"
        pack_dir.mkdir(parents=True)
        platform = self._pack(cps=10)
        (pack_dir / "platform.yaml").write_text(yaml.safe_dump(platform, sort_keys=False), encoding="utf-8")
        (pack_dir / "build.sh").write_text("#!/usr/bin/env bash\nprintf 'X%.0s' {1..20} > \"$2\"\n", encoding="utf-8")
        (pack_dir / "build.sh").chmod(0o755)

        showcase = self.root / "showcase"
        shutil.copytree(SHOWCASE, showcase, ignore=shutil.ignore_patterns("qa", "build"))
        plan_path = showcase / "demake-plan.yaml"
        plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
        plan["target_id"] = "snes"
        plan["artifacts"] = [{"kind": "transcript", "format": "tty-text",
                              "path": "build/out.txt", "budget": {"max_seconds": 60}}]
        plan["timing_budget"] = {"max_session_seconds": 1}
        # A line_printer plan uses transcript steps only (SPEC-V2 section 4).
        plan["qa_script"] = [
            {"expect": "READY", "within_s": 1, "probe": "boots"},
            {"type": "X"},
            {"expect": "X", "within_s": 1, "probe": "input"},
            {"expect": "DRAWN", "probe": "draws"},
            {"expect_bell": True, "probe": "sound"},
            {"type": "SAVE"},
            {"reset": True},
            {"expect": "42", "probe": "save"},
        ]
        plan_path.write_text(yaml.safe_dump(plan, sort_keys=False), encoding="utf-8")
        source_path = showcase / "source-spec.yaml"
        source = yaml.safe_load(source_path.read_text(encoding="utf-8"))
        source["id"] = plan["source_id"]
        source_path.write_text(yaml.safe_dump(source, sort_keys=False), encoding="utf-8")

        old_v = validator.TARGETS_DIR
        old_c = cli.TARGETS_DIR
        out = io.StringIO()
        try:
            validator.TARGETS_DIR = targets
            cli.TARGETS_DIR = targets
            err = io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(["build", str(showcase)])
            combined = out.getvalue() + err.getvalue()
            self.assertNotEqual(code, 0, combined)
            self.assertIn("max_session_seconds", combined)
        finally:
            validator.TARGETS_DIR = old_v
            cli.TARGETS_DIR = old_c


class TestV1PackCapabilities(unittest.TestCase):
    def test_v1_keyboard_boolean_survives_upgrade_and_check(self) -> None:
        v1 = yaml.safe_load((FIXTURES / "gameboy-platform.yaml").read_text(encoding="utf-8"))
        v1["input"]["keyboard"] = True
        v1["input"]["pointer"] = True
        v1["capabilities"]["keyboard_full"] = "full"
        v1["capabilities"]["pointer"] = "mouse"
        out = upgrade(v1)
        self.assertEqual(out["capabilities"]["keyboard_full"], "full")
        self.assertEqual(out["capabilities"]["pointer"], "mouse")
        res = validator.validate_schema(out, "platform-spec", "platform.yaml")
        self.assertEqual(res, [], res)
        from dmk.rules.input import validate_controls
        self.assertEqual(validate_controls([], out), [], out)
        # Once the v1 booleans are removed, the capability must not point at a missing device.
        self.assertEqual(out["capabilities"], v1["capabilities"])


class TestBuildPathConfinement(unittest.TestCase):
    def test_artifact_path_cannot_escape_showcase(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets = root / "targets"
            (targets / "gameboy").mkdir(parents=True)
            shutil.copy2(REPO_ROOT / "targets" / "gameboy" / "platform.yaml",
                         targets / "gameboy" / "platform.yaml")
            showcase = root / "showcase"
            shutil.copytree(SHOWCASE, showcase, ignore=shutil.ignore_patterns("qa", "build"))
            plan_path = showcase / "demake-plan.yaml"
            plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            plan["artifacts"][0]["path"] = "../../escaped.gb"
            plan_path.write_text(yaml.safe_dump(plan, sort_keys=False), encoding="utf-8")
            old_v, old_c = validator.TARGETS_DIR, cli.TARGETS_DIR
            try:
                validator.TARGETS_DIR = cli.TARGETS_DIR = targets
                err = io.StringIO()
                with redirect_stdout(io.StringIO()), redirect_stderr(err):
                    code = cli.main(["build", str(showcase)])
            finally:
                validator.TARGETS_DIR, cli.TARGETS_DIR = old_v, old_c
            self.assertNotEqual(code, 0)
            self.assertIn("escapes the showcase directory", err.getvalue())
            self.assertFalse((root / "escaped.gb").exists())


class TestV1MalformedPlanDiagnostic(unittest.TestCase):
    def test_missing_artifact_is_a_validation_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _v1_showcase(Path(tmp))
            plan_path = root / "demake-plan.yaml"
            plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            plan.pop("artifact")
            plan_path.write_text(yaml.safe_dump(plan, sort_keys=False), encoding="utf-8")
            old = validator.TARGETS_DIR
            try:
                validator.TARGETS_DIR = Path(tmp) / "targets"
                res = validator.validate_demake(root)
            finally:
                validator.TARGETS_DIR = old
            self.assertFalse(res.ok)
            self.assertTrue(any("artifact" in e for e in res.errors), res.errors)


if __name__ == "__main__":
    unittest.main()
