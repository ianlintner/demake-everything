"""TTY-CORE :1 contract repairs: scaffold, probe tags and line_printer rules.

Every test here drives the real validator (not a YAML parse) so the failures
it reports are the same ones `dmk check` reports.
"""
from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import yaml

import dmk.cli as cli
from dmk.rules.artifacts import validate_artifacts
from dmk.rules.conformance import validate_conformance_plan
from dmk.scaffold import _PARADIGMS
from dmk.validator import validate_demake, validate_schema
from dmk.verifiers import get_verifier
from tests.spec_examples import example_83

REPO_ROOT = Path(__file__).resolve().parent.parent
SHOWCASES = REPO_ROOT / "showcases"
TARGETS = REPO_ROOT / "targets"


def run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


def write_yaml(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")


class TestLinePrinterScaffold(unittest.TestCase):
    """R1: the scaffolded pack must pass `dmk check` unedited."""

    def test_line_printer_default_artifact_is_a_transcript(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, _, err = run_cli("new-target", "lp-def", "--paradigm", "line_printer", "--into", tmp)
            self.assertEqual(rc, 0, err)
            pack = Path(tmp) / "lp-def"
            platform = yaml.safe_load((pack / "platform.yaml").read_text())
            artifact = platform["artifacts"][0]
            self.assertEqual(artifact["kind"], "transcript")
            self.assertEqual(artifact["format"], "tty-text")
            self.assertEqual(artifact["ext"], ".txt")
            self.assertEqual(artifact["verifier"], "transcript_text")
            display = platform["display"]
            self.assertEqual(artifact["limits"]["max_columns"], display["columns"])
            self.assertEqual(artifact["limits"]["charset"], display["charset"])
            self.assertIn("chars_per_second", platform["timing"])
            sources = (pack / "SOURCES.md").read_text()
            self.assertIn("chars_per_second", sources)
            self.assertIn("TODO", sources)
            plan = yaml.safe_load((pack / "conformance" / "demake-plan.yaml").read_text())
            self.assertEqual(plan["artifacts"][0]["path"], "build/conformance.txt")
            res = validate_demake(pack / "conformance", targets_dir=Path(tmp))
            self.assertTrue(res.ok, res.errors)

    def test_line_printer_refuses_a_non_transcript_artifact_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, _, err = run_cli("new-target", "lp-bad", "--paradigm", "line_printer",
                                 "--artifact", "rom:rom-image", "--into", tmp)
            self.assertNotEqual(rc, 0)
            self.assertIn("transcript", err.lower())
            self.assertFalse((Path(tmp) / "lp-bad").exists())

    def test_every_paradigm_scaffolds_valid_packs_with_profiles(self) -> None:
        """The {profile} placeholder must be inserted for any artifact path."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for paradigm in sorted(_PARADIGMS):
                with self.subTest(paradigm=paradigm):
                    target_id = "pr-" + paradigm.replace("_", "-")
                    rc, _, err = run_cli("new-target", target_id, "--paradigm", paradigm,
                                         "--profiles", "p1,p2", "--into", tmp)
                    self.assertEqual(rc, 0, err)
                    res = validate_demake(root / target_id / "conformance", targets_dir=root)
                    self.assertTrue(res.ok, res.errors)

    def test_every_paradigm_scaffolds_a_transcript_artifact_validly(self) -> None:
        """Transcript limits must come from the paradigm's own display."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for paradigm in sorted(_PARADIGMS):
                with self.subTest(paradigm=paradigm):
                    target_id = "t-" + paradigm.replace("_", "-")
                    rc, _, err = run_cli("new-target", target_id, "--paradigm", paradigm,
                                         "--artifact", "transcript:tty-text", "--into", tmp)
                    self.assertEqual(rc, 0, err)
                    res = validate_demake(root / target_id / "conformance", targets_dir=root)
                    self.assertTrue(res.ok, res.errors)

    def test_every_offered_paradigm_scaffolds_a_valid_pack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for paradigm in sorted(_PARADIGMS):
                with self.subTest(paradigm=paradigm):
                    target_id = "p-" + paradigm.replace("_", "-")
                    rc, _, err = run_cli("new-target", target_id, "--paradigm", paradigm,
                                         "--into", tmp)
                    self.assertEqual(rc, 0, err)
                    res = validate_demake(root / target_id / "conformance", targets_dir=root)
                    self.assertTrue(res.ok, res.errors)


class TestProbeTagsOutsideConformance(unittest.TestCase):
    """R2: six probes only in conformance plans; tags always need evidence."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _showcase_83(self) -> tuple[Path, Path]:
        platform, plan = example_83()
        targets = self.root / "targets"
        pack = targets / "tty-asr33"
        write_yaml(pack / "platform.yaml", platform)
        (pack / "build.sh").write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
        showcase = self.root / "showcase-tty"
        shutil.copytree(SHOWCASES / "agent-chat-gb", showcase,
                        ignore=shutil.ignore_patterns("build", "qa"))
        source = yaml.safe_load((SHOWCASES / "agent-chat-gb" / "source-spec.yaml").read_text())
        gb_plan = yaml.safe_load((SHOWCASES / "agent-chat-gb" / "demake-plan.yaml").read_text())
        write_yaml(showcase / "source-spec.yaml", source)
        plan["dispositions"] = gb_plan["dispositions"]
        write_yaml(showcase / "demake-plan.yaml", plan)
        return showcase, targets

    def test_spec_83_example_passes_the_real_validator(self) -> None:
        showcase, targets = self._showcase_83()
        # A non-conformance plan with two probe tags must not demand six probes.
        plan = yaml.safe_load((showcase / "demake-plan.yaml").read_text())
        self.assertEqual([s.get("probe") for s in plan["qa_script"] if "probe" in s],
                         ["boots", "input"])
        res = validate_demake(showcase, targets_dir=targets)
        self.assertTrue(res.ok, res.errors)

    def test_missing_sound_probe_fails_a_real_conformance_plan(self) -> None:
        """A copy of the Game Boy conformance plan without `sound` must fail."""
        pack = self.root / "targets" / "gameboy"
        shutil.copytree(TARGETS / "gameboy", pack)
        plan_path = pack / "conformance" / "demake-plan.yaml"
        plan = yaml.safe_load(plan_path.read_text())
        plan["qa_script"] = [s for s in plan["qa_script"] if s.get("probe") != "sound"]
        write_yaml(plan_path, plan)
        res = validate_demake(pack / "conformance", targets_dir=self.root / "targets")
        self.assertFalse(res.ok)
        self.assertTrue(any("sound" in e and "no step" in e for e in res.errors), res.errors)

    def test_sound_tag_without_evidence_fails_in_a_showcase(self) -> None:
        showcase, targets = self._showcase_83()
        plan_path = showcase / "demake-plan.yaml"
        plan = yaml.safe_load(plan_path.read_text())
        plan["qa_script"].append({"type": "HELLO", "probe": "sound"})
        write_yaml(plan_path, plan)
        res = validate_demake(showcase, targets_dir=targets)
        self.assertFalse(res.ok)
        self.assertTrue(any("sound" in e and "assertion" in e for e in res.errors), res.errors)

    def test_committed_showcases_and_conformance_plans_pass(self) -> None:
        for name in ("agent-chat-gb", "blockcraft-gb", "blockcraft-snes"):
            with self.subTest(showcase=name):
                res = validate_demake(SHOWCASES / name)
                self.assertTrue(res.ok, res.errors)
        for name in ("gameboy", "gbc", "snes"):
            with self.subTest(pack=name):
                res = validate_demake(TARGETS / name / "conformance")
                self.assertTrue(res.ok, res.errors)

    def test_conformance_command_treats_its_plan_as_conformance(self) -> None:
        # `dmk conformance` must cover six probes even when the YAML has no
        # not_applicable marker; the CLI seam is checked here.
        from dmk.conformance import run_conformance
        from dmk import conformance as conf
        pack = self.root / "targets" / "demo"
        rc, _, err = run_cli("new-target", "demo", "--into", str(self.root / "targets"))
        self.assertEqual(rc, 0, err)
        plan_path = pack / "conformance" / "demake-plan.yaml"
        plan = yaml.safe_load(plan_path.read_text())
        plan.pop("not_applicable", None)
        plan["qa_script"] = [s for s in plan["qa_script"] if s.get("probe") != "sound"]
        plan["source_id"] = "other-source"
        write_yaml(plan_path, plan)
        # A conformance command must treat the plan as one even when the YAML
        # carries no source_id/not_applicable marker at all.
        source_path = pack / "conformance" / "source-spec.yaml"
        source = yaml.safe_load(source_path.read_text())
        source["id"] = "other-source"
        write_yaml(source_path, source)
        platform_path = pack / "platform.yaml"
        platform = yaml.safe_load(platform_path.read_text())
        platform["toolchain"].update({
            "version": "1.0.0", "source": {"url": "https://example.org/a.tgz", "sha256": "a" * 64},
        })
        write_yaml(platform_path, platform)
        original = conf.validate_demake
        seen: list[bool] = []

        def spy(*args, **kwargs):
            res = original(*args, **kwargs)
            seen.append(res.ok)
            return res

        try:
            conf.validate_demake = spy
            with self.assertRaises(ValueError) as raised:
                run_conformance(pack, qa=lambda *a, **k: {}, build=lambda *a, **k: 0)
        finally:
            conf.validate_demake = original
        self.assertFalse(seen[0])
        self.assertIn("sound", str(raised.exception))


class TestLinePrinterRules(unittest.TestCase):
    """R3: static rules for line_printer plans in `dmk check`."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.showcase, self.targets = self._showcase()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _showcase(self) -> tuple[Path, Path]:
        platform, plan = example_83()
        targets = self.root / "targets"
        write_yaml(targets / "tty-asr33" / "platform.yaml", platform)
        (targets / "tty-asr33" / "build.sh").write_text("#!/usr/bin/env bash\nexit 1\n",
                                                       encoding="utf-8")
        showcase = self.root / "showcase"
        shutil.copytree(SHOWCASES / "agent-chat-gb", showcase,
                        ignore=shutil.ignore_patterns("build", "qa"))
        source = yaml.safe_load((SHOWCASES / "agent-chat-gb" / "source-spec.yaml").read_text())
        gb_plan = yaml.safe_load((SHOWCASES / "agent-chat-gb" / "demake-plan.yaml").read_text())
        write_yaml(showcase / "source-spec.yaml", source)
        plan["dispositions"] = gb_plan["dispositions"]
        write_yaml(showcase / "demake-plan.yaml", plan)
        return showcase, targets

    def _plan(self) -> dict:
        return yaml.safe_load((self.showcase / "demake-plan.yaml").read_text())

    def _save(self, plan: dict) -> None:
        write_yaml(self.showcase / "demake-plan.yaml", plan)

    def _check(self, plan: dict):
        self._save(plan)
        return validate_demake(self.showcase, targets_dir=self.targets)

    def test_transcript_artifact_required(self) -> None:
        plan = self._plan()
        plan["artifacts"] = [{"kind": "rom", "format": "gb-dmg", "path": "build/x.gb"}]
        platform = yaml.safe_load((self.targets / "tty-asr33" / "platform.yaml").read_text())
        platform["artifacts"].append({"kind": "rom", "format": "gb-dmg", "ext": ".gb",
                                      "verifier": "size_only", "limits": {"max_kb": 32}})
        write_yaml(self.targets / "tty-asr33" / "platform.yaml", platform)
        res = self._check(plan)
        self.assertFalse(res.ok)
        self.assertTrue(any("transcript" in e for e in res.errors), res.errors)

    def test_frame_steps_are_rejected(self) -> None:
        for key, value in (("capture", "01_screen"), ("frames", 4), ("hold", ["a"]),
                           ("press", ["a"]), ("assert_ram", {"addr": "x", "op": "==", "value": 1})):
            with self.subTest(key=key):
                plan = self._plan()
                plan["qa_script"].append({key: value})
                res = self._check(plan)
                self.assertFalse(res.ok)
                self.assertTrue(any(key in e and "line_printer" in e for e in res.errors),
                                res.errors)

    def test_transcript_steps_and_reset_are_accepted(self) -> None:
        plan = self._plan()
        plan["qa_script"] = [
            {"expect": "READY", "within_s": 30, "probe": "boots"},
            {"type": "HELLO\r"},
            {"expect": "HELLO", "within_s": 5, "probe": "input"},
            {"expect_bell": True, "probe": "sound"},
            {"type": "SAVE\r"},
            {"reset": True},
            {"expect": "42", "probe": "save"},
            {"expect": "DRAWN", "probe": "draws"},
        ]
        res = self._check(plan)
        self.assertTrue(res.ok, res.errors)

    def test_sound_evidence_requires_expect_bell(self) -> None:
        plan = self._plan()
        plan["qa_script"].append({"expect": "RING", "probe": "sound"})
        res = self._check(plan)
        self.assertFalse(res.ok)
        self.assertTrue(any("sound" in e and "expect_bell" in e for e in res.errors), res.errors)

    def test_draws_evidence_requires_expect(self) -> None:
        plan = self._plan()
        plan["qa_script"].append({"type": "X", "probe": "draws"})
        res = self._check(plan)
        self.assertFalse(res.ok)
        self.assertTrue(any("draws" in e and "expect" in e for e in res.errors), res.errors)

    def test_input_evidence_requires_expect(self) -> None:
        plan = self._plan()
        plan["qa_script"].append({"type": "X", "probe": "input"})
        res = self._check(plan)
        self.assertFalse(res.ok)
        self.assertTrue(any("input" in e and "expect" in e for e in res.errors), res.errors)

    def test_boots_needs_within_s_under_boot_seconds(self) -> None:
        plan = self._plan()
        plan["qa_script"][0] = {"expect": "READY", "probe": "boots"}
        res = self._check(plan)
        self.assertFalse(res.ok)
        self.assertTrue(any("boots" in e and "within_s" in e for e in res.errors), res.errors)
        platform = yaml.safe_load((self.targets / "tty-asr33" / "platform.yaml").read_text())
        platform["timing"]["boot_seconds"] = 10
        write_yaml(self.targets / "tty-asr33" / "platform.yaml", platform)
        plan = self._plan()
        plan["qa_script"][0] = {"expect": "READY", "within_s": 30, "probe": "boots"}
        res = self._check(plan)
        self.assertFalse(res.ok)
        self.assertTrue(any("boot_seconds" in e for e in res.errors), res.errors)

    def test_save_needs_type_then_reset_then_expect(self) -> None:
        for script in (
            [{"expect": "42", "probe": "save"}],
            [{"type": "SAVE\r"}, {"expect": "42", "probe": "save"}],
            [{"type": "SAVE\r"}, {"reset": True}, {"type": "X", "probe": "save"}],
        ):
            with self.subTest(script=script):
                plan = self._plan()
                plan["qa_script"] = script
                res = self._check(plan)
                self.assertFalse(res.ok)
                self.assertTrue(any("save" in e for e in res.errors), res.errors)

    def test_hidden_probe_tag_outside_conformance_still_needs_evidence(self) -> None:
        plan = self._plan()
        plan["qa_script"].append({"type": "X", "probe": "sound"})
        res = self._check(plan)
        self.assertFalse(res.ok)
        self.assertTrue(any("sound" in e for e in res.errors), res.errors)

    def test_schema_reserves_transcript_step_keys(self) -> None:
        from dmk.validator import load_schema
        schema = load_schema("demake-plan")
        step = schema["properties"]["qa_script"]["items"]
        if "properties" not in step:
            self.fail("qa_script step schema must reserve the transcript step keys")
        for key in ("type", "expect", "expect_bell", "within_s", "probe", "reset"):
            self.assertIn(key, step["properties"], key)


class TestAsciiUpperVerifier(unittest.TestCase):
    """R4: ascii-upper is ASCII 32..95 plus CR and LF; nothing old is rejected."""

    def test_ascii_upper_edges(self) -> None:
        verifier = get_verifier("transcript_text")
        platform = {"timing": {"chars_per_second": 1000}}
        for text in ("/", "@", "_", " ", "A", "Z", "0", "9", "\r", "\n",
                     "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .,:;-!?\r\n"):
            with self.subTest(text=text):
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "t.txt"
                    path.write_text(text, encoding="utf-8")
                    self.assertEqual(
                        verifier.verify(path, {"charset": "ascii-upper"}, platform).errors, [])

    def test_outside_charset_rejected(self) -> None:
        verifier = get_verifier("transcript_text")
        for bad in ("a", "`", "{", "~", "\t"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "t.txt"
                path.write_text(bad, encoding="utf-8")
                res = verifier.verify(path, {"charset": "ascii-upper"},
                                      {"timing": {"chars_per_second": 1000}})
                self.assertTrue(any("charset" in e for e in res.errors), res.errors)


if __name__ == "__main__":
    unittest.main()
