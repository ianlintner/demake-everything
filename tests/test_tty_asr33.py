"""B5: the tty-asr33 pack, the terminal QA adapter and the evidence binding (TTY-CORE:6).

Tests that need the pinned Node.js run only when DMK_NODE_HOME holds exactly that version and are
reported as skipped otherwise. They never fall back to a `node` on PATH.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from dmk.adapters import terminal
from dmk.conformance import pack_status
from dmk.doctor import toolchain_status
from dmk.validator import load_yaml, validate_demake
from dmk.verifiers import get_verifier
from tests.spec_examples import example_83
from tests.test_conformance import run_cli

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "targets" / "tty-asr33"
CONF = PACK / "conformance"
NODE_URL = "https://nodejs.org/dist/v26.13.1/node-v26.13.1-linux-x64.tar.xz"
NODE_SHA = "5c063e46bab0fbc1c17cc445d7ff129cbdcd0471be6ed83b6ab864f8143bc864"
CONSOLES = ("gameboy", "gbc", "nes", "snes")
HAVE_NODE = toolchain_status(load_yaml(PACK / "platform.yaml")["toolchain"]) == "ok" \
    if (PACK / "platform.yaml").is_file() else False
NEEDS_NODE = unittest.skipUnless(HAVE_NODE, "pinned Node.js 26.13.1 not in DMK_NODE_HOME")


def copy_tree(tmp: Path) -> Path:
    """The pack plus the shared device files, laid out like the repository."""
    shutil.copytree(PACK, tmp / "targets" / "tty-asr33", ignore=shutil.ignore_patterns("qa"))
    shutil.copytree(ROOT / "web" / "tty", tmp / "web" / "tty")
    return tmp / "targets" / "tty-asr33"


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_bytes()
    assert text.count(old.encode()) == 1, (path.name, old)
    path.write_bytes(text.replace(old.encode(), new.encode()))


class TestPack(unittest.TestCase):
    def test_platform_is_spec_83_with_a_real_node_pin(self) -> None:
        platform = load_yaml(PACK / "platform.yaml")
        spec, _ = example_83()
        for key in ("id", "name", "era", "hardware", "display", "input", "capabilities", "artifacts",
                    "emulator"):
            self.assertEqual(platform[key], spec[key], key)
        for key, value in spec["timing"].items():
            self.assertEqual(platform["timing"][key], value, key)
        toolchain = platform["toolchain"]
        self.assertEqual(toolchain["version"], "26.13.1")
        self.assertEqual(toolchain["home_env"], "DMK_NODE_HOME")
        self.assertEqual(toolchain["probe"]["command"], ["bin/node", "--version"])
        self.assertEqual(toolchain["source"]["url"], NODE_URL)
        self.assertEqual(toolchain["source"]["sha256"], NODE_SHA)

    def test_conformance_source_is_the_shared_one_and_the_plan_checks(self) -> None:
        self.assertEqual((CONF / "source-spec.yaml").read_bytes(),
                         (ROOT / "targets/gameboy/conformance/source-spec.yaml").read_bytes())
        res = validate_demake(CONF, conformance_required=True)
        self.assertTrue(res.ok, res.errors)
        self.assertEqual(load_yaml(CONF / "demake-plan.yaml").get("not_applicable"), {})

    def test_committed_result_has_six_strong_probes_and_the_pack_is_listed(self) -> None:
        result = json.loads((CONF / "results/default.json").read_text())
        self.assertEqual(result["probes"], {p: "pass" for p in
                                            ("builds", "boots", "input", "draws", "sound", "save")})
        self.assertTrue(pack_status(PACK)[0], pack_status(PACK)[1])
        rc, out, _ = run_cli("targets")
        self.assertIn("tty-asr33", out)

    def test_transcript_keeps_the_overstrike_carriage_return(self) -> None:
        data = (CONF / "build/conformance.txt").read_bytes()
        self.assertIn(b"\r", data)
        self.assertEqual(data, (CONF / "expected/conformance.txt").read_bytes())
        self.assertEqual((CONF / "build/conformance.tape").read_bytes(),
                         (CONF / "expected/conformance.tape").read_bytes())

    def test_changing_any_bound_file_unlists_the_pack(self) -> None:
        changed = ("conformance/build/conformance.txt", "conformance/build/conformance.tape",
                   "conformance/expected/conformance.txt", "conformance/expected/conformance.tape",
                   "conformance/demake-plan.yaml", "conformance/src/program.tty",
                   "conformance/src/input.json", "vm.mjs", "build.sh", "platform.yaml",
                   "../../web/tty/device.js", "../../web/tty/pacing.js", "../../web/tty/charset.js")
        for name in changed:
            with self.subTest(file=name), tempfile.TemporaryDirectory() as tmp:
                pack = copy_tree(Path(tmp))
                self.assertTrue(pack_status(pack)[0], pack_status(pack)[1])
                with (pack / name).open("ab") as handle:
                    handle.write(b"\n")
                self.assertFalse(pack_status(pack)[0])

    def test_a_result_without_bindings_is_not_listed(self) -> None:
        for bindings in (None, {}):
            with self.subTest(bindings=bindings), tempfile.TemporaryDirectory() as tmp:
                pack = copy_tree(Path(tmp))
                path = pack / "conformance/results/default.json"
                result = json.loads(path.read_text())
                result["bindings"] = bindings
                path.write_text(json.dumps(result))
                self.assertFalse(pack_status(pack)[0])


class TestTranscriptBytes(unittest.TestCase):
    def verify(self, data: bytes, **budget):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.txt"
            path.write_bytes(data)
            return get_verifier("transcript_text").verify(path, budget, {"timing": {"chars_per_second": 10}})

    def test_overstrike_passes_are_one_paper_row_and_every_byte_is_timed(self) -> None:
        result = self.verify(b"AB\r__\r\n", max_lines=1, max_columns=2)
        self.assertEqual(result.errors, [])
        timed = self.verify(b"AB\r\n", max_seconds=0.35)
        self.assertEqual(len(timed.errors), 1, "four bytes take 0.4 s; CR LF must not collapse to one")

    def test_a_long_pass_still_fails(self) -> None:
        self.assertTrue(self.verify(b"A\r" + b"B" * 73 + b"\n", max_columns=72).errors)


class TestAdapterRules(unittest.TestCase):
    def test_rate_limit_applies_to_every_ten_character_window(self) -> None:
        nominal = [i * 0.1 for i in range(40)]
        peak, errors = terminal.check_rate([nominal], 10)
        self.assertEqual(errors, [])
        self.assertAlmostEqual(peak, 10.0, places=3)
        burst = nominal[:20] + [t - 0.05 for t in nominal[20:]]  # one short gap in a slow stream
        self.assertTrue(terminal.check_rate([burst], 10)[1])
        self.assertTrue(terminal.check_rate([[i * 0.08 for i in range(40)]], 10)[1])
        self.assertTrue(terminal.check_rate([[0.0] * 40], 10)[1])

    def test_too_few_samples_to_calibrate_is_a_failure(self) -> None:
        self.assertTrue(terminal.check_rate([[i * 0.1 for i in range(9)]], 10)[1])

    def test_steps_are_validated_before_anything_runs(self) -> None:
        good = [{"expect": "A", "within_s": 1}, {"type": "B\r"}, {"expect_bell": True}, {"reset": True}]
        self.assertEqual(terminal.validate_steps(good), [])
        for step in ({}, {"expect": ""}, {"expect": "a\x07"}, {"type": "NO RETURN"}, {"type": "A\tB\r"},
                     {"type": "A" * 41 + "\r"}, {"type": "A\r", "expect": "A"}, {"expect_bell": False},
                     {"reset": "hard"}, {"expect": "A", "within_s": 0}, {"expect": "A", "within_s": True},
                     {"expect": "A", "wait": 3}):
            with self.subTest(step=step):
                self.assertTrue(terminal.validate_steps([step]))

    def test_without_the_pinned_node_nothing_runs_and_path_is_not_consulted(self) -> None:
        platform = load_yaml(PACK / "platform.yaml")
        with tempfile.TemporaryDirectory() as tmp:
            for home in (None, tmp):
                env = {k: v for k, v in os.environ.items() if k != "DMK_NODE_HOME"}
                if home:
                    env["DMK_NODE_HOME"] = home
                with self.subTest(home=home), patch.dict(os.environ, env, clear=True), \
                        patch("subprocess.Popen") as popen:
                    with self.assertRaises(terminal.TerminalUnavailable):
                        terminal.run_terminal(PACK, CONF, load_yaml(CONF / "demake-plan.yaml"), platform)
                    popen.assert_not_called()


class TestDoctor(unittest.TestCase):
    def statuses(self, **env: str) -> tuple[int, dict[str, str]]:
        empty = {"GBDK_HOME": env["_empty"], "PVSNESLIB_HOME": env.pop("_empty")}
        with patch.dict(os.environ, {**empty, **env}):
            rc, out, err = run_cli("doctor", "--targets-dir", str(ROOT / "targets"), "--json")
        return rc, {p["target"]: p["status"] for p in json.loads(out)["packs"]}

    def fake_home(self, tmp: str, version: str) -> str:
        binary = Path(tmp) / "node" / "bin" / "node"
        binary.parent.mkdir(parents=True)
        binary.write_text(f"#!/bin/sh\necho {version}\n")
        binary.chmod(0o755)
        return str(binary.parent.parent)

    def test_empty_home_is_missing_for_every_pack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, by_id = self.statuses(_empty=tmp, DMK_NODE_HOME=tmp)
        self.assertEqual(rc, 2)
        self.assertEqual(by_id, {pid: "missing" for pid in (*CONSOLES, "tty-asr33")})

    def test_wrong_node_version_is_a_mismatch_and_not_hidden_by_missing_packs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, by_id = self.statuses(_empty=tmp, DMK_NODE_HOME=self.fake_home(tmp, "v26.13.0"))
        self.assertEqual(rc, 1)
        self.assertEqual(by_id, {**{pid: "missing" for pid in CONSOLES}, "tty-asr33": "mismatch"})

    def test_unpinned_is_its_own_status(self) -> None:
        toolchain = dict(load_yaml(PACK / "platform.yaml")["toolchain"])
        del toolchain["source"]
        self.assertEqual(toolchain_status(toolchain), "unpinned")

    def test_build_script_rejects_missing_and_mismatched_node(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.txt"
            out.write_text("previous")
            for home, message in ((None, "DMK_NODE_HOME"), (tmp, "not found"),
                                  (self.fake_home(tmp, "v26.13.0"), "26.13.1")):
                env = {k: v for k, v in os.environ.items() if k != "DMK_NODE_HOME"}
                if home:
                    env["DMK_NODE_HOME"] = home
                with self.subTest(home=home):
                    proc = subprocess.run(["bash", str(PACK / "build.sh"), str(CONF / "src"), str(out)],
                                          capture_output=True, text=True, env=env, check=False)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn(message, proc.stderr)


@NEEDS_NODE
class TestRealRuns(unittest.TestCase):
    """Each case drives the real pinned Node.js at the device's 10 characters per second."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.pack = copy_tree(Path(self._tmp.name))
        self.conf = self.pack / "conformance"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_pack(self) -> dict:
        return terminal.run_terminal(self.pack, self.conf, load_yaml(self.conf / "demake-plan.yaml"),
                                     load_yaml(self.pack / "platform.yaml"))

    def assert_fails(self, fragment: str) -> None:
        report = self.run_pack()
        self.assertFalse(report["ok"])
        self.assertIn(fragment, report["error"])
        self.assertNotIn("pass", report["probes"].values())

    def plan(self, change) -> None:
        path = self.conf / "demake-plan.yaml"
        plan = load_yaml(path)
        change(plan)
        path.write_text(yaml.safe_dump(plan, sort_keys=False))

    def test_two_builds_are_byte_identical_and_never_read_the_goldens(self) -> None:
        shutil.rmtree(self.conf / "expected")
        digests = []
        for _ in range(2):
            shutil.rmtree(self.conf / "build")
            rc, out, err = run_cli("build", str(self.conf), "--targets-dir", str(self.pack.parent))
            self.assertEqual(rc, 0, out + err)
            digests.append({p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in (self.conf / "build").iterdir()})
        self.assertEqual(digests[0], digests[1])
        for name, digest in digests[0].items():
            self.assertEqual(digest, hashlib.sha256((CONF / "build" / name).read_bytes()).hexdigest())

    def test_clean_run_passes_with_measured_timing(self) -> None:
        report = self.run_pack()
        self.assertTrue(report["ok"], report["error"])
        self.assertEqual(report["probes"], {p: "pass" for p in ("boots", "input", "draws", "sound", "save")})
        self.assertLessEqual(report["peak_cps"], 10.5)
        self.assertGreaterEqual(report["sustained_cps"], 9.0)
        self.assertLessEqual(report["boot_seconds"], 8)

    def test_silent_bell_fails(self) -> None:
        edit(self.conf / "src/program.tty", "BELL\n", "")
        self.assert_fails("bell")

    def test_output_faster_than_the_device_fails(self) -> None:
        edit(self.pack.parent.parent / "web/tty/pacing.js", "CHARS_PER_SECOND = 10;", "CHARS_PER_SECOND = 14;")
        self.assert_fails("faster")

    def test_output_slower_than_the_deadline_fails(self) -> None:
        edit(self.pack.parent.parent / "web/tty/pacing.js", "CHARS_PER_SECOND = 10;", "CHARS_PER_SECOND = 3;")
        self.assert_fails("deadline")

    def test_missing_tape_fails(self) -> None:
        edit(self.conf / "src/program.tty", "PUNCH\n", "")
        self.assert_fails("TAPE Q7X")

    def test_corrupted_tape_fails(self) -> None:
        edit(self.pack / "vm.mjs", "appendFileSync(path, Uint8Array.of(code))",
             "appendFileSync(path, Uint8Array.of(code === 0x37 ? 0x38 : code))")
        self.assert_fails("TAPE Q7X")

    def test_output_from_before_the_input_is_stale(self) -> None:
        edit(self.conf / "src/program.tty", "INPUT\nPRINTREV REVERSED\n",
             "PRINT REVERSED 24BA\nINPUT\nPRINTREV REVERSED\n")
        edit(self.conf / "src/program.tty", "PRINTREV REVERSED\nBELL", "BELL")
        self.assert_fails("REVERSED")

    def test_echo_of_the_typed_keys_is_not_program_output(self) -> None:
        self.plan(lambda plan: plan["qa_script"].insert(2, {"expect": "AB42", "within_s": 3}))
        self.assert_fails("AB42")

    def test_missing_input_fails(self) -> None:
        self.plan(lambda plan: plan["qa_script"].pop(1))
        self.assert_fails("deadline")

    def test_session_budget_fails(self) -> None:
        self.plan(lambda plan: plan["timing_budget"].update({"max_session_seconds": 6}))
        self.assert_fails("session")

    def test_golden_mismatch_fails(self) -> None:
        (self.conf / "expected/conformance.tape").write_bytes(b"ZZZ\r")
        self.assert_fails("tape")

    def test_cli_qa_uses_the_terminal_adapter(self) -> None:
        rc, out, err = run_cli("qa", str(self.conf), "--targets-dir", str(self.pack.parent))
        self.assertEqual(rc, 0, out + err)
        self.assertIn("QA PASS", out)

    def test_conformance_records_a_real_run_and_a_broken_rebuild_drops_the_old_pass(self) -> None:
        rc, out, err = run_cli("conformance", "tty-asr33", "--targets-dir", str(self.pack.parent))
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(pack_status(self.pack)[0], pack_status(self.pack)[1])
        (self.conf / "src/program.tty").write_text("NOT AN OPCODE\n")
        rc, out, err = run_cli("conformance", "tty-asr33", "--targets-dir", str(self.pack.parent))
        self.assertEqual(rc, 1, out + err)
        self.assertFalse((self.conf / "results/default.json").exists())
        self.assertFalse(pack_status(self.pack)[0])


if __name__ == "__main__":
    unittest.main()
