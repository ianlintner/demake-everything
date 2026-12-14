"""Scaffolder and conformance kit (SPEC-V2 section 5)."""
from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import yaml

import dmk.cli as cli
from dmk.validator import load_yaml, validate_demake, validate_schema

REPO_ROOT = Path(__file__).resolve().parent.parent


def run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


class TestNewTarget(unittest.TestCase):
    def test_new_target_writes_schema_valid_pack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, _, err = run_cli("new-target", "demo", "--into", tmp)
            self.assertEqual(rc, 0, err)
            pack = Path(tmp) / "demo"
            for rel in ("platform.yaml", "build.sh", "SOURCES.md",
                        "conformance/source-spec.yaml", "conformance/demake-plan.yaml",
                        "conformance/src/README.md"):
                self.assertTrue((pack / rel).is_file(), rel)
            platform = load_yaml(pack / "platform.yaml")
            self.assertEqual(platform["id"], "demo")
            self.assertEqual(validate_schema(platform, "platform-spec", "platform.yaml"), [])
            res = validate_demake(pack / "conformance", targets_dir=Path(tmp))
            self.assertTrue(res.ok, res.errors)

    def test_new_target_refuses_to_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run_cli("new-target", "demo", "--into", tmp)[0], 0)
            marker = Path(tmp) / "demo" / "platform.yaml"
            before = marker.read_text()
            rc, _, err = run_cli("new-target", "demo", "--into", tmp)
            self.assertEqual(rc, 1)
            self.assertIn("already exists", err)
            self.assertEqual(marker.read_text(), before)

    def test_new_target_rejects_bad_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, _, err = run_cli("new-target", "../evil", "--into", tmp)
            self.assertEqual(rc, 1)
            self.assertIn("id", err)

    def test_scaffold_build_script_is_not_implemented(self) -> None:
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            run_cli("new-target", "demo", "--into", tmp)
            proc = subprocess.run(["bash", str(Path(tmp) / "demo" / "build.sh"), "a", "b"],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("not implemented", proc.stderr)

    def test_profiles_option_writes_valid_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, _, err = run_cli("new-target", "demo", "--into", tmp, "--profiles", "a1,b2",
                                 "--paradigm", "text_grid", "--artifact", "executable:demo-exe")
            self.assertEqual(rc, 0, err)
            pack = Path(tmp) / "demo"
            self.assertTrue((pack / "profiles" / "a1.yaml").is_file())
            self.assertTrue((pack / "profiles" / "b2.yaml").is_file())
            self.assertEqual(load_yaml(pack / "platform.yaml")["profiles"], ["a1", "b2"])
            res = validate_demake(pack / "conformance", targets_dir=Path(tmp))
            self.assertTrue(res.ok, res.errors)


if __name__ == "__main__":
    unittest.main()


from dmk.rules.conformance import validate_conformance_plan  # noqa: E402

GOOD_SCRIPT = [
    {"wait": 30, "assert_ram": {"addr": "booted", "op": "==", "value": 1}, "probe": "boots"},
    {"wait": 1, "capture": "01_drawn", "probe": "draws"},
    {"hold": ["a"], "frames": 4},
    {"wait": 2, "assert_ram": {"addr": "presses", "op": "==", "value": 1}, "probe": "input"},
    {"wait": 2, "assert_ram": {"addr": "sound_writes", "op": ">=", "value": 1}, "probe": "sound"},
    {"hold": ["start"], "frames": 4},
    {"reset": True},
    {"wait": 30, "assert_ram": {"addr": "saved_value", "op": "==", "value": 42}, "probe": "save"},
]
PLATFORM = {"hardware": {"audio_channels": 4}, "capabilities": {"filesystem": "sram"}}


def plan_with(script=None, not_applicable=None) -> dict:
    return {"qa_script": GOOD_SCRIPT if script is None else script,
            "not_applicable": not_applicable or {}}


class TestConformancePlanRules(unittest.TestCase):
    def test_complete_plan_passes(self) -> None:
        self.assertEqual(validate_conformance_plan(plan_with(), PLATFORM), [])

    def test_missing_probe_is_an_error(self) -> None:
        script = [s for s in GOOD_SCRIPT if s.get("probe") != "input"]
        errors = validate_conformance_plan(plan_with(script), PLATFORM)
        self.assertTrue(any("input" in e and "no step" in e for e in errors), errors)

    def test_probe_step_needs_an_assertion(self) -> None:
        script = [dict(s) for s in GOOD_SCRIPT]
        del script[0]["assert_ram"]
        errors = validate_conformance_plan(plan_with(script), PLATFORM)
        self.assertTrue(any("boots" in e and "assertion" in e for e in errors), errors)

    def test_save_probe_needs_a_reset_before_it(self) -> None:
        script = [s for s in GOOD_SCRIPT if "reset" not in s]
        errors = validate_conformance_plan(plan_with(script), PLATFORM)
        self.assertTrue(any("save" in e and "reset" in e for e in errors), errors)

    def test_not_applicable_rejected_when_condition_false(self) -> None:
        script = [s for s in GOOD_SCRIPT if s.get("probe") != "save"]
        errors = validate_conformance_plan(
            plan_with(script, {"save": "filesystem: none"}), PLATFORM)
        self.assertTrue(any("not_applicable.save" in e for e in errors), errors)

    def test_not_applicable_accepted_when_condition_true(self) -> None:
        script = [s for s in GOOD_SCRIPT if s.get("probe") != "save"]
        platform = {"hardware": {"audio_channels": 4}, "capabilities": {"filesystem": "none"}}
        self.assertEqual(validate_conformance_plan(
            plan_with(script, {"save": "filesystem: none"}), platform), [])

    def test_not_applicable_reason_must_quote_the_rule(self) -> None:
        script = [s for s in GOOD_SCRIPT if s.get("probe") != "save"]
        platform = {"hardware": {"audio_channels": 4}, "capabilities": {"filesystem": "none"}}
        errors = validate_conformance_plan(plan_with(script, {"save": "no storage"}), platform)
        self.assertTrue(any("quote" in e for e in errors), errors)

    def test_hard_probes_can_never_be_not_applicable(self) -> None:
        errors = validate_conformance_plan(plan_with(None, {"boots": "boots: never"}), PLATFORM)
        self.assertTrue(any("not_applicable.boots" in e for e in errors), errors)

    def test_sound_not_applicable_needs_no_audio_and_no_bell(self) -> None:
        script = [s for s in GOOD_SCRIPT if s.get("probe") != "sound"]
        na = {"sound": "hardware.audio_channels: 0 and hardware.bell: false"}
        silent = {"hardware": {"audio_channels": 0}, "capabilities": {"filesystem": "sram"}}
        self.assertEqual(validate_conformance_plan(plan_with(script, na), silent), [])
        belled = {"hardware": {"audio_channels": 0, "bell": True}, "capabilities": {"filesystem": "sram"}}
        errors = validate_conformance_plan(plan_with(script, na), belled)
        self.assertTrue(any("not_applicable.sound" in e for e in errors), errors)

    def test_unknown_probe_tag_rejected(self) -> None:
        script = GOOD_SCRIPT + [{"wait": 1, "probe": "telepathy"}]
        errors = validate_conformance_plan(plan_with(script), PLATFORM)
        self.assertTrue(any("telepathy" in e for e in errors), errors)


import hashlib  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402

from dmk.conformance import pack_status  # noqa: E402


def make_pack(root: Path, with_result: bool = True, ok: bool = True, sha: str | None = None,
              probes: dict | None = None) -> Path:
    run_cli("new-target", "demo", "--into", str(root))
    pack = root / "demo"
    # The section 6 listing rule requires a pin; conformance tests focus on
    # results, so give the scaffold a pin before exercising pack_status.
    platform_path = pack / "platform.yaml"
    platform = yaml.safe_load(platform_path.read_text(encoding="utf-8"))
    platform["toolchain"].update({
        "version": "1.0.0", "home_env": "DMK_TEST_HOME",
        "probe": {"command": ["bin/fake", "-v"], "version_regex": "v([0-9.]+)"},
        "source": {"url": "https://example.org/fake-1.0.0.tar.gz", "sha256": "a" * 64},
    })
    platform_path.write_text(yaml.safe_dump(platform, sort_keys=False), encoding="utf-8")
    art = pack / "conformance" / "build" / "conformance.bin"
    art.write_bytes(b"skeleton")
    if with_result:
        result = {"schema_version": "2.0", "target": "demo", "profile": None, "ok": ok,
                  "artifact_sha256": sha or hashlib.sha256(b"skeleton").hexdigest(),
                  "qa_run_id": "abc", "adapter": "emu_qa",
                  "probes": probes or {"builds": "pass", "boots": "pass", "input": "pass",
                                       "draws": "pass", "sound": "weak", "save": "pass"}}
        (pack / "conformance" / "results" / "default.json").write_text(json.dumps(result))
    return pack


class TestListingRule(unittest.TestCase):
    def status(self, **kw) -> tuple[bool, str]:
        with tempfile.TemporaryDirectory() as tmp:
            pack = make_pack(Path(tmp), **kw)
            return pack_status(pack)

    def test_listed_with_matching_passing_result(self) -> None:
        self.assertEqual(self.status(), (True, "conformant"))

    def test_missing_result_is_unlisted(self) -> None:
        listed, reason = self.status(with_result=False)
        self.assertFalse(listed)
        self.assertIn("no result", reason)

    def test_stale_hash_is_unlisted(self) -> None:
        listed, reason = self.status(sha="0" * 64)
        self.assertFalse(listed)
        self.assertIn("artifact_sha256", reason)

    def test_failed_result_is_unlisted(self) -> None:
        listed, _ = self.status(ok=False)
        self.assertFalse(listed)

    def test_ok_true_with_a_failed_probe_is_unlisted(self) -> None:
        listed, reason = self.status(probes={"builds": "pass", "boots": "fail"})
        self.assertFalse(listed)
        self.assertIn("boots", reason)

    def test_every_profile_needs_a_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_cli("new-target", "demo", "--into", tmp, "--profiles", "a1,b2")
            pack = Path(tmp) / "demo"
            platform_path = pack / "platform.yaml"
            platform = yaml.safe_load(platform_path.read_text(encoding="utf-8"))
            platform["toolchain"].update({
                "version": "1.0.0", "home_env": "DMK_TEST_HOME",
                "probe": {"command": ["bin/fake", "-v"], "version_regex": "v([0-9.]+)"},
                "source": {"url": "https://example.org/fake-1.0.0.tar.gz", "sha256": "a" * 64},
            })
            platform_path.write_text(yaml.safe_dump(platform, sort_keys=False), encoding="utf-8")
            (pack / "conformance" / "build" / "conformance.bin").write_bytes(b"x")
            listed, reason = pack_status(pack)
            self.assertFalse(listed)
            self.assertIn("a1", reason)


class TestTargetsListing(unittest.TestCase):
    def test_targets_hides_unlisted_and_all_shows_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_pack(root)                                 # demo: listed
            run_cli("new-target", "broken", "--into", tmp)  # broken: unlisted
            rc, out, _ = run_cli("targets", "--targets-dir", tmp)
            self.assertEqual(rc, 0)
            self.assertIn("demo", out)
            self.assertNotIn("broken", out)
            rc, out, _ = run_cli("targets", "--all", "--targets-dir", tmp)
            self.assertIn("broken", out)
            self.assertIn("unlisted", out)
            self.assertIn("conformant", out)

    def test_plan_rules_run_inside_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_cli("new-target", "demo", "--into", tmp)
            plan = Path(tmp) / "demo" / "conformance" / "demake-plan.yaml"
            text = plan.read_text().replace("probe: save", "probe: nothing")
            plan.write_text(text)
            res = validate_demake(plan.parent, targets_dir=Path(tmp))
            self.assertFalse(res.ok)
            self.assertTrue(any("nothing" in e for e in res.errors), res.errors)


from dmk.web import build_web_showcase  # noqa: E402


class TestWebSkipsUnlisted(unittest.TestCase):
    def test_showcase_on_unlisted_pack_is_skipped_with_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets = root / "targets"
            shutil.copytree(REPO_ROOT / "targets" / "gameboy", targets / "gameboy",
                            ignore=shutil.ignore_patterns("conformance"))
            shows = root / "showcases"
            shutil.copytree(REPO_ROOT / "showcases" / "agent-chat-gb", shows / "agent-chat-gb")
            err = io.StringIO()
            with redirect_stderr(err):
                manifest = build_web_showcase(root / "site", showcases_dir=shows,
                                              targets_dir=targets)
            self.assertEqual(manifest["showcases"], [])
            self.assertIn("agent-chat-gb", err.getvalue())
            self.assertIn("unlisted", err.getvalue())


from dmk.adapters.emu_qa import resolve_symbols  # noqa: E402
from dmk.conformance import evaluate_probes, label_steps, run_conformance  # noqa: E402


class TestSymbolFallback(unittest.TestCase):
    def test_c_symbols_with_leading_underscore_resolve(self) -> None:
        steps = [{"assert_ram": {"addr": "booted", "op": "==", "value": 1}}]
        out = resolve_symbols(steps, {"_booted": 0xC0B1})
        self.assertEqual(out[0]["assert_ram"]["addr"], "0xc0b1")

    def test_exact_name_wins_over_underscore(self) -> None:
        steps = [{"assert_ram": {"addr": "state", "op": "==", "value": 1}}]
        out = resolve_symbols(steps, {"state": 5, "_state": 9})
        self.assertEqual(out[0]["assert_ram"]["addr"], "0x5")


def report(passed=None, resets=None, ratio=0.5) -> dict:
    """A fabricated emu-qa response for GOOD_SCRIPT."""
    passed = passed or {}
    labels = {"boots": 0, "input": 0, "sound": 0, "save": 1}
    assertions = [{"label": "probe:input:presses", "passed": passed.get("input", True), "segment": 0,
                   "actual": 0, "expected": 0, "op": "=="}]
    assertions += [{"label": f"probe:{p}:{a}", "passed": passed.get(p, True), "segment": seg,
                   "actual": 1, "expected": 1, "op": "=="}
                  for (p, seg), a in zip(labels.items(), ["booted", "presses", "sound_writes", "saved_value"])]
    return {"run_id": "run_x", "ok": True, "assertions": assertions,
            "frames": [{"label": "01_drawn", "non_blank_ratio": ratio}],
            "resets": [{"frame_counter_reset": True, "sram_preserved": True}] if resets is None else resets,
            "ram_reads": [{"frame": 5, "segment": 1, "addr": "0xc003", "value": 1}]}


class TestProbeEvaluation(unittest.TestCase):
    def evaluate(self, rep, script=None, na=None):
        script = script or GOOD_SCRIPT
        return evaluate_probes(plan_with(script, na), rep)

    def test_label_steps_tags_assertions_and_strips_probe_key(self) -> None:
        steps = label_steps(GOOD_SCRIPT)
        self.assertEqual(steps[0]["assert_ram"]["label"], "probe:boots:booted")
        self.assertTrue(all("probe" not in s for s in steps))
        self.assertEqual(GOOD_SCRIPT[0]["probe"], "boots")  # input not mutated

    def test_all_pass_sound_is_weak(self) -> None:
        probes = self.evaluate(report())
        self.assertEqual(probes, {"boots": "pass", "input": "pass", "draws": "pass",
                                  "sound": "weak", "save": "pass"})

    def test_failed_assertion_fails_probe(self) -> None:
        self.assertEqual(self.evaluate(report(passed={"input": False}))["input"], "fail")

    def test_blank_capture_fails_draws(self) -> None:
        self.assertEqual(self.evaluate(report(ratio=0.0))["draws"], "fail")

    def test_save_fails_without_reset_evidence(self) -> None:
        self.assertEqual(self.evaluate(report(resets=[]))["save"], "fail")

    def test_save_fails_when_sram_not_preserved(self) -> None:
        bad = [{"frame_counter_reset": True, "sram_preserved": False}]
        self.assertEqual(self.evaluate(report(resets=bad))["save"], "fail")

    def test_save_fails_when_frame_counter_not_reset(self) -> None:
        bad = [{"frame_counter_reset": False, "sram_preserved": True}]
        self.assertEqual(self.evaluate(report(resets=bad))["save"], "fail")

    def test_save_readback_must_be_after_the_reset(self) -> None:
        rep = report()
        for a in rep["assertions"]:
            a["segment"] = 0
        self.assertEqual(self.evaluate(rep)["save"], "fail")

    def test_missing_assertion_in_report_fails(self) -> None:
        rep = report()
        rep["assertions"] = [a for a in rep["assertions"] if ":boots:" not in a["label"]]
        self.assertEqual(self.evaluate(rep)["boots"], "fail")

    def test_not_applicable_probe_is_na(self) -> None:
        script = [s for s in GOOD_SCRIPT if s.get("probe") != "save"]
        rep = report(resets=[])
        rep["assertions"] = [a for a in rep["assertions"] if ":save:" not in a["label"]]
        probes = self.evaluate(rep, script, {"save": "filesystem: none"})
        self.assertEqual(probes["save"], "n/a")


class FakeQA:
    """Stands in for run_emu_qa: records the call and returns a canned report."""

    def __init__(self, rep: dict) -> None:
        self.rep, self.calls = rep, []

    def __call__(self, rom_path, steps, out_dir, **kw) -> dict:
        self.calls.append((rom_path, steps))
        return self.rep


def scaffolded_ready_pack(root: Path, script=None) -> Path:
    """A scaffolded pack whose build step is faked: the artifact already exists."""
    run_cli("new-target", "demo", "--into", str(root))
    pack = root / "demo"
    platform_path = pack / "platform.yaml"
    platform = yaml.safe_load(platform_path.read_text(encoding="utf-8"))
    platform["toolchain"].update({
        "version": "1.0.0", "home_env": "DMK_TEST_HOME",
        "probe": {"command": ["bin/fake", "-v"], "version_regex": "v([0-9.]+)"},
        "source": {"url": "https://example.org/fake-1.0.0.tar.gz", "sha256": "a" * 64},
    })
    platform_path.write_text(yaml.safe_dump(platform, sort_keys=False), encoding="utf-8")
    (pack / "conformance" / "build" / "conformance.bin").write_bytes(b"skeleton")
    return pack


class TestRunConformance(unittest.TestCase):
    def run_it(self, rep, build_rc=0):
        with tempfile.TemporaryDirectory() as tmp:
            pack = scaffolded_ready_pack(Path(tmp))
            qa = FakeQA(rep)
            results = run_conformance(pack, qa=qa, build=lambda *a, **k: build_rc)
            listed = pack_status(pack)
            saved = json.loads((pack / "conformance" / "results" / "default.json").read_text()) \
                if (pack / "conformance" / "results" / "default.json").is_file() else None
            return results, listed, saved, qa

    def test_passing_run_writes_result_and_lists_the_pack(self) -> None:
        results, listed, saved, qa = self.run_it(report())
        self.assertTrue(results[0]["ok"])
        self.assertEqual(listed, (True, "conformant"))
        self.assertEqual(saved["artifact_sha256"], hashlib.sha256(b"skeleton").hexdigest())
        self.assertEqual(saved["qa_run_id"], "run_x")
        self.assertEqual(saved["adapter"], "emu_qa")
        self.assertEqual(saved["probes"]["builds"], "pass")
        self.assertEqual(saved["probes"]["sound"], "weak")
        steps = qa.calls[0][1]
        self.assertTrue(all("probe" not in s for s in steps))

    def test_broken_pack_fails_and_is_not_listed(self) -> None:
        results, listed, saved, _ = self.run_it(report(passed={"boots": False}))
        self.assertFalse(results[0]["ok"])
        self.assertEqual(saved["probes"]["boots"], "fail")
        self.assertFalse(listed[0])

    def test_build_failure_records_nothing_and_fails(self) -> None:
        results, listed, saved, qa = self.run_it(report(), build_rc=1)
        self.assertFalse(results[0]["ok"])
        self.assertEqual(results[0]["probes"]["builds"], "fail")
        self.assertIsNone(saved)
        self.assertEqual(qa.calls, [])

    def test_unreachable_qa_raises_and_records_nothing(self) -> None:
        def down(*a, **k):
            raise ConnectionError("emu-qa unreachable")
        with tempfile.TemporaryDirectory() as tmp:
            pack = scaffolded_ready_pack(Path(tmp))
            with self.assertRaises(ConnectionError):
                run_conformance(pack, qa=down, build=lambda *a, **k: 0)
            self.assertFalse((pack / "conformance" / "results" / "default.json").exists())

    def test_cli_conformance_exit_codes(self) -> None:
        import dmk.conformance as conf
        with tempfile.TemporaryDirectory() as tmp:
            scaffolded_ready_pack(Path(tmp))
            old = conf.run_emu_qa, conf.default_build
            try:
                conf.run_emu_qa = FakeQA(report(passed={"input": False}))
                conf.default_build = lambda *a, **k: 0
                rc, out, _ = run_cli("conformance", "demo", "--targets-dir", tmp)
            finally:
                conf.run_emu_qa, conf.default_build = old
            self.assertEqual(rc, 1)
            self.assertIn("input", out)
            self.assertIn("fail", out)


class TestCommittedPacks(unittest.TestCase):
    """Static listing rule over the repository's own packs: needs no QA server."""

    def test_shipped_packs_are_listed(self) -> None:
        for pack_id in ("gameboy", "snes"):
            with self.subTest(pack=pack_id):
                listed, reason = pack_status(REPO_ROOT / "targets" / pack_id)
                self.assertTrue(listed, reason)

    def test_shipped_conformance_plans_check(self) -> None:
        for pack_id in ("gameboy", "snes"):
            with self.subTest(pack=pack_id):
                res = validate_demake(REPO_ROOT / "targets" / pack_id / "conformance")
                self.assertTrue(res.ok, res.errors)

    def test_targets_command_lists_shipped_packs(self) -> None:
        rc, out, _ = run_cli("targets")
        self.assertEqual(rc, 0)
        self.assertIn("gameboy", out)
        self.assertIn("snes", out)

    def test_every_result_hash_matches_its_artifact(self) -> None:
        for res_file in sorted((REPO_ROOT / "targets").glob("*/conformance/results/*.json")):
            pack = res_file.parents[2]
            with self.subTest(result=str(res_file.relative_to(REPO_ROOT))):
                result = json.loads(res_file.read_text())
                plan = load_yaml(pack / "conformance" / "demake-plan.yaml")
                from dmk.conformance import artifact_path
                art = artifact_path(pack, plan, result.get("profile"))
                self.assertEqual(result["artifact_sha256"], hashlib.sha256(art.read_bytes()).hexdigest())
