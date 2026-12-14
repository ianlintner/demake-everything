"""Verification-gap hardening for the conformance kit (SPEC-V2 section 5)."""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import yaml

from dmk.conformance import pack_status
from tests.test_conformance import make_pack, run_cli

GOOD_PROBES = {"builds": "pass", "boots": "pass", "input": "pass",
               "draws": "pass", "sound": "weak", "save": "pass"}


def rewrite_result(pack: Path, **changes) -> None:
    path = pack / "conformance" / "results" / "default.json"
    data = json.loads(path.read_text())
    for key, value in changes.items():
        if value is KeyError:
            data.pop(key, None)
        else:
            data[key] = value
    path.write_text(json.dumps(data))


class TestPackStatusFailsClosed(unittest.TestCase):
    def status(self, mutate=None, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            pack = make_pack(Path(tmp), **kw)
            if mutate:
                mutate(pack)
            return pack_status(pack)

    def assertUnlisted(self, status, *words):
        listed, reason = status
        self.assertFalse(listed, reason)
        for word in words:
            self.assertIn(word, reason)

    def test_malformed_json_is_unlisted_not_a_crash(self) -> None:
        def bad(pack):
            (pack / "conformance" / "results" / "default.json").write_text("{not json")
        self.assertUnlisted(self.status(bad), "malformed")

    def test_non_object_result_is_unlisted(self) -> None:
        def bad(pack):
            (pack / "conformance" / "results" / "default.json").write_text("[1, 2]")
        self.assertUnlisted(self.status(bad), "malformed")

    def test_malformed_plan_is_unlisted(self) -> None:
        def bad(pack):
            (pack / "conformance" / "demake-plan.yaml").write_text("a: [unclosed")
        self.assertUnlisted(self.status(bad), "plan")

    def test_wrong_target_is_unlisted(self) -> None:
        self.assertUnlisted(self.status(lambda p: rewrite_result(p, target="other")), "target")

    def test_wrong_profile_is_unlisted(self) -> None:
        self.assertUnlisted(self.status(lambda p: rewrite_result(p, profile="a1")), "profile")

    def test_missing_probe_is_unlisted(self) -> None:
        probes = {k: v for k, v in GOOD_PROBES.items() if k != "save"}
        self.assertUnlisted(self.status(lambda p: rewrite_result(p, probes=probes)), "save")

    def test_unknown_status_is_unlisted(self) -> None:
        probes = dict(GOOD_PROBES, draws="maybe")
        self.assertUnlisted(self.status(lambda p: rewrite_result(p, probes=probes)), "draws")

    def test_impossible_na_is_unlisted(self) -> None:
        probes = dict(GOOD_PROBES, boots="n/a")
        self.assertUnlisted(self.status(lambda p: rewrite_result(p, probes=probes)), "boots")

    def test_na_not_declared_by_plan_is_unlisted(self) -> None:
        probes = dict(GOOD_PROBES, save="n/a")
        self.assertUnlisted(self.status(lambda p: rewrite_result(p, probes=probes)), "save")

    def test_weak_only_allowed_for_sound(self) -> None:
        probes = dict(GOOD_PROBES, input="weak")
        self.assertUnlisted(self.status(lambda p: rewrite_result(p, probes=probes)), "input")

    def test_placeholder_run_id_is_unlisted(self) -> None:
        for bad in ("TO-FILL", "", None, 7):
            with self.subTest(run_id=bad):
                self.assertUnlisted(self.status(lambda p: rewrite_result(p, qa_run_id=bad)), "qa_run_id")

    def test_missing_run_id_is_unlisted(self) -> None:
        self.assertUnlisted(self.status(lambda p: rewrite_result(p, qa_run_id=KeyError)), "qa_run_id")

    def test_malformed_hash_is_unlisted(self) -> None:
        self.assertUnlisted(self.status(lambda p: rewrite_result(p, artifact_sha256="TO-FILL")), "artifact_sha256")

    def test_ok_must_be_literal_true(self) -> None:
        self.assertUnlisted(self.status(lambda p: rewrite_result(p, ok="true")), "ok")

    def test_wrong_schema_version_is_unlisted(self) -> None:
        self.assertUnlisted(self.status(lambda p: rewrite_result(p, schema_version="1.0")), "schema_version")

    def test_declared_na_with_matching_result_is_listed(self) -> None:
        def na_pack(pack):
            plat = pack / "platform.yaml"
            plat.write_text(plat.read_text().replace("filesystem: sram", "filesystem: none"))
            plan = pack / "conformance" / "demake-plan.yaml"
            lines = [ln for ln in plan.read_text().splitlines() if "probe: save" not in ln]
            text = "\n".join(lines) + "\n"
            text = text.replace("not_applicable: {}", 'not_applicable: {save: "filesystem: none"}')
            plan.write_text(text)
            rewrite_result(pack, probes=dict(GOOD_PROBES, save="n/a"))
        self.assertEqual(self.status(na_pack), (True, "conformant"))


if __name__ == "__main__":
    unittest.main()


from dmk.conformance import evaluate_probes, label_steps, run_conformance  # noqa: E402
from tests.test_conformance import (GOOD_SCRIPT, FakeQA, plan_with, report,  # noqa: E402
                                    scaffolded_ready_pack)


def with_ram_reads(rep: dict, value: int = 1, segment: int = 1, addr: str = "0xc003") -> dict:
    rep = dict(rep)
    rep["ram_reads"] = [{"frame": 5, "segment": segment, "addr": addr, "value": value}]
    return rep


class TestStaleResults(unittest.TestCase):
    def test_failed_rebuild_removes_a_stale_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = scaffolded_ready_pack(Path(tmp))
            run_conformance(pack, qa=FakeQA(report()), build=lambda *a, **k: 0)
            self.assertTrue(pack_status(pack)[0])
            run_conformance(pack, qa=FakeQA(report()), build=lambda *a, **k: 1)
            self.assertFalse(pack_status(pack)[0])
            self.assertFalse((pack / "conformance" / "results" / "default.json").exists())

    def test_unreachable_qa_removes_a_stale_pass(self) -> None:
        def down(*a, **k):
            raise ConnectionError("down")
        with tempfile.TemporaryDirectory() as tmp:
            pack = scaffolded_ready_pack(Path(tmp))
            run_conformance(pack, qa=FakeQA(report()), build=lambda *a, **k: 0)
            with self.assertRaises(ConnectionError):
                run_conformance(pack, qa=down, build=lambda *a, **k: 0)
            self.assertFalse(pack_status(pack)[0])


class TestFailedAssertionsNeverPass(unittest.TestCase):
    def test_untagged_failed_assertion_fails_the_run(self) -> None:
        rep = report()
        rep["assertions"].append({"label": "booted", "passed": False, "segment": 0,
                                  "actual": 0, "expected": 1, "op": "=="})
        verdicts = evaluate_probes(plan_with(), rep)
        self.assertTrue(all(v == "fail" for v in verdicts.values()), verdicts)

    def test_report_not_ok_fails_the_run(self) -> None:
        rep = report()
        rep["ok"] = False
        verdicts = evaluate_probes(plan_with(), rep)
        self.assertTrue(all(v == "fail" for v in verdicts.values()), verdicts)

    def test_untagged_failure_makes_run_conformance_not_ok(self) -> None:
        rep = report()
        rep["assertions"].append({"label": "x", "passed": False, "segment": 0})
        with tempfile.TemporaryDirectory() as tmp:
            pack = scaffolded_ready_pack(Path(tmp))
            results = run_conformance(pack, qa=FakeQA(rep), build=lambda *a, **k: 0)
            self.assertFalse(results[0]["ok"])
            self.assertFalse(pack_status(pack)[0])


class TestSaveProbeEvidence(unittest.TestCase):
    def test_reset_true_is_sent_as_soft(self) -> None:
        steps = label_steps(GOOD_SCRIPT)
        resets = [s for s in steps if "reset" in s]
        self.assertEqual([s["reset"] for s in resets], ["soft"])
        self.assertTrue(any(st.get("reset") is True for st in GOOD_SCRIPT))  # input untouched

    def test_save_step_requests_a_post_reset_read(self) -> None:
        steps = label_steps(GOOD_SCRIPT)
        save = [s for s in steps if s.get("assert_ram", {}).get("label", "").startswith("probe:save")][0]
        self.assertEqual(save["read_ram"], ["saved_value"])

    def test_save_passes_with_post_reset_ram_read(self) -> None:
        verdicts = evaluate_probes(plan_with(), with_ram_reads(report()))
        self.assertEqual(verdicts["save"], "pass")

    def test_save_fails_without_ram_reads(self) -> None:
        rep = report()
        rep["ram_reads"] = []
        verdicts = evaluate_probes(plan_with(), rep)
        self.assertEqual(verdicts["save"], "fail")

    def test_save_fails_when_read_is_pre_reset_segment(self) -> None:
        verdicts = evaluate_probes(plan_with(), with_ram_reads(report(), segment=0))
        self.assertEqual(verdicts["save"], "fail")

    def test_save_fails_when_read_value_disagrees_with_assertion(self) -> None:
        verdicts = evaluate_probes(plan_with(), with_ram_reads(report(), value=7))
        self.assertEqual(verdicts["save"], "fail")


from dmk.rules.conformance import validate_conformance_plan  # noqa: E402
from dmk.validator import load_yaml, validate_demake  # noqa: E402

PLATFORM = {"hardware": {"audio_channels": 4}, "capabilities": {"filesystem": "sram"},
            "timing": {"boot_seconds": 5}}
BEFORE = {"wait": 2, "assert_ram": {"addr": "presses", "op": "==", "value": 0}, "probe": "input"}


def script_with(**edits):
    """GOOD_SCRIPT of the hardened shape: before/after input assertion and a save trigger."""
    script = [
        {"wait": 30, "assert_ram": {"addr": "booted", "op": "==", "value": 1}, "probe": "boots"},
        {"wait": 1, "capture": "01_drawn", "probe": "draws"},
        dict(BEFORE),
        {"hold": ["a"], "frames": 4},
        {"wait": 2, "assert_ram": {"addr": "presses", "op": "==", "value": 1}, "probe": "input"},
        {"wait": 2, "assert_ram": {"addr": "sound_writes", "op": ">=", "value": 1}, "probe": "sound"},
        {"hold": ["start"], "frames": 4},
        {"reset": True},
        {"wait": 30, "assert_ram": {"addr": "saved_value", "op": "==", "value": 42}, "probe": "save"},
    ]
    for index, step in edits.items():
        i = int(index[1:])
        if step is None:
            script[i] = None
        else:
            script[i] = step
    return [s for s in script if s is not None]


def errors_for(script, platform=PLATFORM, plan_extra=None, artifact_kind="rom"):
    plan = {"qa_script": script, "not_applicable": {},
            "artifacts": [{"kind": artifact_kind, "format": "x", "path": "b"}]}
    plan.update(plan_extra or {})
    return validate_conformance_plan(plan, platform)


class TestInputProbeRules(unittest.TestCase):
    def test_hardened_script_is_valid(self) -> None:
        self.assertEqual(errors_for(script_with()), [])

    def test_missing_input_stimulus_rejected(self) -> None:
        errors = errors_for(script_with(s3=None))
        self.assertTrue(any("input" in e and "stimulus" in e for e in errors), errors)

    def test_rom_input_needs_a_before_assertion(self) -> None:
        errors = errors_for(script_with(s2=None))
        self.assertTrue(any("input" in e and "before" in e for e in errors), errors)

    def test_unchanged_value_rejected(self) -> None:
        same = {"wait": 2, "assert_ram": {"addr": "presses", "op": "==", "value": 1}, "probe": "input"}
        errors = errors_for(script_with(s2=same))
        self.assertTrue(any("input" in e and "change" in e for e in errors), errors)

    def test_before_and_after_must_watch_the_same_address(self) -> None:
        other = {"wait": 2, "assert_ram": {"addr": "other", "op": "==", "value": 0}, "probe": "input"}
        errors = errors_for(script_with(s2=other))
        self.assertTrue(any("input" in e for e in errors), errors)

    def test_stimulus_must_sit_between_before_and_after(self) -> None:
        script = script_with()
        script[2], script[3] = script[3], script[2]  # hold first, then the before check
        errors = errors_for(script)
        self.assertTrue(any("input" in e and "stimulus" in e for e in errors), errors)

    def test_non_rom_plans_need_a_stimulus_but_not_ram_values(self) -> None:
        script = [
            {"wait": 30, "assert_text": {"text": "READY"}, "probe": "boots"},
            {"wait": 1, "expect": "READY", "probe": "draws"},
            {"type": "A"},
            {"wait": 2, "assert_text": {"text": "A"}, "probe": "input"},
            {"wait": 2, "assert_ram": {"addr": "bell", "op": ">=", "value": 1}, "probe": "sound"},
            {"type": "S"}, {"reset": True},
            {"wait": 30, "assert_text": {"text": "42"}, "probe": "save"},
        ]
        self.assertEqual(errors_for(script, artifact_kind="executable"), [])
        script.pop(2)
        self.assertTrue(any("stimulus" in e for e in errors_for(script, artifact_kind="executable")))


class TestBootRule(unittest.TestCase):
    def test_boots_must_be_the_first_assertion(self) -> None:
        script = script_with()
        script[0], script[2] = script[2], script[0]
        errors = errors_for(script)
        self.assertTrue(any("boots" in e and "first" in e for e in errors), errors)

    def test_boot_wait_beyond_boot_seconds_rejected(self) -> None:
        slow = {"wait": 301, "assert_ram": {"addr": "booted", "op": "==", "value": 1}, "probe": "boots"}
        errors = errors_for(script_with(s0=slow))
        self.assertTrue(any("boots" in e and "boot_seconds" in e for e in errors), errors)

    def test_boot_within_boot_seconds_accepted(self) -> None:
        ok = {"wait": 300, "assert_ram": {"addr": "booted", "op": "==", "value": 1}, "probe": "boots"}
        self.assertEqual(errors_for(script_with(s0=ok)), [])

    def test_plan_max_boot_seconds_tightens_the_limit(self) -> None:
        errors = errors_for(script_with(), plan_extra={"timing_budget": {"max_boot_seconds": 0.25}})
        self.assertTrue(any("boots" in e and "boot_seconds" in e for e in errors), errors)

    def test_undeclared_boot_seconds_is_not_enforced(self) -> None:
        slow = {"wait": 9000, "assert_ram": {"addr": "booted", "op": "==", "value": 1}, "probe": "boots"}
        self.assertEqual(errors_for(script_with(s0=slow), platform={**PLATFORM, "timing": {}}), [])


class TestSaveTriggerRules(unittest.TestCase):
    def test_reset_must_be_literal_true(self) -> None:
        for bad in ("soft", False, 1):
            with self.subTest(reset=bad):
                errors = errors_for(script_with(s7={"reset": bad}))
                self.assertTrue(any("save" in e and "reset" in e for e in errors), errors)

    def test_save_needs_a_stimulus_right_before_the_reset(self) -> None:
        errors = errors_for(script_with(s6=None))
        self.assertTrue(any("save" in e and "trigger" in e for e in errors), errors)

    def test_trigger_survives_wait_only_steps(self) -> None:
        script = script_with()
        script.insert(7, {"wait": 5})
        self.assertEqual(errors_for(script), [])


class TestProfileScriptsAreValidated(unittest.TestCase):
    def pack_with_profile_script(self, tmp, script):
        import yaml
        from tests.test_conformance import run_cli
        run_cli("new-target", "demo", "--into", tmp, "--profiles", "a1,b2")
        pack = Path(tmp) / "demo"
        plan_path = pack / "conformance" / "demake-plan.yaml"
        plan = load_yaml(plan_path)
        plan["qa_script"] = script_with()
        plan["profiles"] = ["a1", "b2"]
        plan["artifacts"][0]["path"] = "build/conformance-{profile}.bin"
        plan["qa_script_by_profile"] = {"b2": script}
        plan_path.write_text(yaml.safe_dump(plan, sort_keys=False))
        platform_path = pack / "platform.yaml"
        platform = load_yaml(platform_path)
        platform["toolchain"].update({
            "version": "1.0.0", "home_env": "DMK_TEST_HOME",
            "probe": {"command": ["bin/fake", "-v"], "version_regex": "v([0-9.]+)"},
            "source": {"url": "https://example.org/fake-1.0.0.tar.gz", "sha256": "a" * 64},
        })
        platform_path.write_text(yaml.safe_dump(platform, sort_keys=False))
        return pack

    def test_bad_profile_script_fails_check(self) -> None:
        bad = script_with(s7=None)  # no reset at all
        with tempfile.TemporaryDirectory() as tmp:
            pack = self.pack_with_profile_script(tmp, bad)
            res = validate_demake(pack / "conformance", targets_dir=Path(tmp))
            self.assertFalse(res.ok)
            self.assertTrue(any("b2" in e and "reset" in e for e in res.errors), res.errors)

    def test_good_profile_script_passes_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = self.pack_with_profile_script(tmp, script_with())
            res = validate_demake(pack / "conformance", targets_dir=Path(tmp))
            self.assertTrue(res.ok, res.errors)


class TestInputEvidenceChange(unittest.TestCase):
    ROM_PLAN = {"artifacts": [{"kind": "rom", "format": "x", "path": "b"}]}

    def evaluate(self, before_actual: int, after_actual: int):
        script = script_with()
        rep = report()
        rep["assertions"][0]["actual"] = before_actual
        for a in rep["assertions"]:
            if a["label"] == "probe:input:presses" and a is not rep["assertions"][0]:
                a["actual"] = after_actual
        plan = {**plan_with(script), **self.ROM_PLAN}
        return evaluate_probes(plan, rep)

    def test_changed_value_passes(self) -> None:
        self.assertEqual(self.evaluate(0, 1)["input"], "pass")

    def test_unchanged_reported_value_fails_input(self) -> None:
        self.assertEqual(self.evaluate(1, 1)["input"], "fail")


class TestScaffoldHardening(unittest.TestCase):
    def scaffold(self, tmp, *argv):
        return run_cli("new-target", *argv, "--into", tmp)

    def test_profile_pack_selects_every_profile_with_distinct_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, _, err = self.scaffold(tmp, "demo", "--profiles", "a1,b2")
            self.assertEqual(rc, 0, err)
            plan = load_yaml(Path(tmp) / "demo" / "conformance" / "demake-plan.yaml")
            self.assertEqual(plan["profiles"], ["a1", "b2"])
            self.assertIn("{profile}", plan["artifacts"][0]["path"])
            res = validate_demake(Path(tmp) / "demo" / "conformance", targets_dir=Path(tmp))
            self.assertTrue(res.ok, res.errors)
            self.assertEqual(res.summary["profiles"], ["a1", "b2"])

    def test_profile_pack_conformance_writes_one_artifact_and_result_per_profile(self) -> None:
        from dmk.conformance import artifact_path
        with tempfile.TemporaryDirectory() as tmp:
            self.scaffold(tmp, "demo", "--profiles", "a1,b2")
            pack = Path(tmp) / "demo"
            platform_path = pack / "platform.yaml"
            platform = load_yaml(platform_path)
            platform["toolchain"].update({
                "version": "1.0.0", "home_env": "DMK_TEST_HOME",
                "probe": {"command": ["bin/fake", "-v"], "version_regex": "v([0-9.]+)"},
                "source": {"url": "https://example.org/fake-1.0.0.tar.gz", "sha256": "a" * 64},
            })
            platform_path.write_text(yaml.safe_dump(platform, sort_keys=False))
            plan = load_yaml(pack / "conformance" / "demake-plan.yaml")
            paths = {artifact_path(pack, plan, p) for p in ("a1", "b2")}
            self.assertEqual(len(paths), 2)
            for n, path in enumerate(sorted(paths)):
                path.write_bytes(b"skeleton%d" % n)
            results = run_conformance(pack, qa=FakeQA(report()), build=lambda *a, **k: 0)
            self.assertEqual([r["profile"] for r in results], ["a1", "b2"])
            self.assertTrue(all(r["ok"] for r in results))
            self.assertEqual(pack_status(pack), (True, "conformant"))

    def test_unknown_artifact_kind_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, _, err = self.scaffold(tmp, "demo", "--artifact", "bogus:fmt")
            self.assertEqual(rc, 1)
            self.assertIn("kind", err)
            self.assertFalse((Path(tmp) / "demo").exists())

    def test_yaml_special_ids_are_quoted(self) -> None:
        for ident in ("on", "off", "yes", "no", "null", "true", "123", "1e3"):
            with self.subTest(id=ident), tempfile.TemporaryDirectory() as tmp:
                rc, _, err = self.scaffold(tmp, ident)
                self.assertEqual(rc, 0, err)
                pack = Path(tmp) / ident
                self.assertEqual(load_yaml(pack / "platform.yaml")["id"], ident)
                plan = load_yaml(pack / "conformance" / "demake-plan.yaml")
                self.assertEqual(plan["target_id"], ident)
                res = validate_demake(pack / "conformance", targets_dir=Path(tmp))
                self.assertTrue(res.ok, res.errors)

    def test_yaml_special_profile_ids_are_quoted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, _, err = self.scaffold(tmp, "demo", "--profiles", "on,off")
            self.assertEqual(rc, 0, err)
            pack = Path(tmp) / "demo"
            self.assertEqual(load_yaml(pack / "platform.yaml")["profiles"], ["on", "off"])
            self.assertEqual(load_yaml(pack / "platform.yaml")["default_profile"], "on")
            self.assertEqual(load_yaml(pack / "profiles" / "on.yaml")["id"], "on")
            res = validate_demake(pack / "conformance", targets_dir=Path(tmp))
            self.assertTrue(res.ok, res.errors)
