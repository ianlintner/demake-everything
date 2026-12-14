"""Verification-gap hardening for the conformance kit (SPEC-V2 section 5)."""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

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
        self.assertIs(GOOD_SCRIPT[5]["reset"], True)  # input untouched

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
