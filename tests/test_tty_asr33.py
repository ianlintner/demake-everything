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
                   "../../web/tty/device.js", "../../web/tty/pacing.js", "../../web/tty/charset.js",
                   "../../web/tty/package.json")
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


class TestReviewContract(unittest.TestCase):
    """Cases that need no Node.js: a shell script stands in for the program host."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.pack = copy_tree(self.tmp / "repo")
        self.conf = self.pack / "conformance"
        self.outside = self.tmp / "outside"
        self.outside.write_bytes(b"not part of the pack\n")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def plan(self) -> dict:
        return load_yaml(self.conf / "demake-plan.yaml")

    def platform(self) -> dict:
        return load_yaml(self.pack / "platform.yaml")

    def run_host(self, body: str, plan=None, platform=None) -> dict:
        host = self.tmp / "host"
        host.write_text(f"#!/bin/sh\n{body}\n")
        host.chmod(0o755)
        with patch.object(terminal, "node_executable", return_value=host):
            return terminal.run_terminal(self.pack, self.conf, plan or self.plan(),
                                         platform or self.platform())

    def test_one_value_is_not_enough_for_the_input_or_save_probe(self) -> None:
        for probe in ("input", "save"):
            script = [{"expect": "A"}, {"type": "B\r"}, {"reset": True},
                      {"expect": "SAME", "probe": probe}, {"type": "C\r"}, {"reset": True},
                      {"expect": "SAME", "probe": probe}]
            with self.subTest(probe=probe):
                self.assertTrue(any(probe in e for e in terminal.validate_steps(script)))
        self.assertEqual(terminal.validate_steps(self.plan()["qa_script"]), [])

    def test_non_finite_and_non_numeric_timing_is_a_failed_report(self) -> None:
        for bad in (float("inf"), float("nan"), 10 ** 400, -1, "10", True):
            with self.subTest(within=bad):
                self.assertTrue(terminal.validate_steps([{"expect": "A", "within_s": bad}]))
            for where, key in (("timing", "chars_per_second"), ("timing", "boot_seconds"),
                               ("timing", "baud"), ("timing_budget", "max_boot_seconds"),
                               ("timing_budget", "max_session_seconds")):
                plan, platform = self.plan(), self.platform()
                (platform if where == "timing" else plan)[where][key] = bad
                with self.subTest(key=key, bad=bad):
                    report = self.run_host("exit 0", plan, platform)
                    self.assertFalse(report["ok"])
                    self.assertIn(key, report["error"])

    def test_ten_characters_are_enough_to_judge_the_rate(self) -> None:
        self.assertEqual(terminal.check_rate([[i * 0.1 for i in range(12)]], 10)[1], [])

    def test_bad_host_output_is_a_failed_report_not_a_traceback(self) -> None:
        cases = {
            "not json": "echo nonsense",
            "not an object": "echo '[1]'",
            "no kind": "echo '{}'",
            "unknown kind": "echo '{\"ev\": \"x\"}'",
            "bad events": "echo '{\"ev\": \"char\", \"src\": \"program\", \"events\": 3}'",
            "bad char": "echo '{\"ev\": \"char\", \"src\": \"program\", \"events\": [{\"type\": \"print\"}]}'",
            "bad paper": "echo '{\"ev\": \"paper\", \"text\": 5}'",
            "not utf-8": "printf '\\377\\n'",
            "endless line": "head -c 3000000 /dev/zero; sleep 5",
            "early exit": "exit 3",
        }
        for name, body in cases.items():
            with self.subTest(name):
                report = self.run_host(body)
                self.assertFalse(report["ok"])
                self.assertTrue(report["error"])

    def test_evidence_paths_may_not_leave_the_pack(self) -> None:
        for name in ("build/conformance.txt", "expected/conformance.tape", "src/program.tty"):
            path = self.conf / name
            saved = path.read_bytes()
            path.unlink()
            path.symlink_to(self.outside)
            with self.subTest(name):
                with self.assertRaises(ValueError):
                    terminal.bound_files(self.pack, self.plan())
                report = self.run_host("exit 0")
                self.assertIn("outside", report["error"])
                self.assertFalse(pack_status(self.pack)[0])
            path.unlink()
            path.write_bytes(saved)
        plan = self.plan()
        plan["artifacts"][0]["path"] = "../../../../outside"
        self.assertIn("outside", self.run_host("exit 0", plan)["error"])

    def test_the_report_is_not_written_through_a_link(self) -> None:
        fake = {"ok": True, "error": None, "run_id": "tty-x", "boot_seconds": 1, "peak_cps": 10,
                "samples": 1}
        for link in ("qa", "qa/terminal-report.json"):
            (self.conf / link).parent.mkdir(exist_ok=True)
            target = self.tmp / "elsewhere" if link == "qa" else self.outside
            if link == "qa":
                target.mkdir()
            (self.conf / link).symlink_to(target)
            with self.subTest(link), patch("dmk.cli.run_terminal", return_value=fake):
                rc, out, err = run_cli("qa", str(self.conf), "--targets-dir", str(self.pack.parent))
                self.assertEqual(rc, 1, out + err)
                self.assertEqual(self.outside.read_bytes(), b"not part of the pack\n")
                self.assertFalse((self.tmp / "elsewhere" / "terminal-report.json").exists())
            (self.conf / link).unlink()
            if link == "qa":
                (self.conf / "qa").mkdir(exist_ok=True)

    def test_the_interpreting_code_and_manifest_are_bound(self) -> None:
        bound = terminal.bound_files(self.pack, self.plan())
        for name in ("../../web/tty/package.json", "dmk/adapters/terminal.py", "dmk/rules/timing.py"):
            self.assertIn(name, bound)

    def test_a_profile_binds_its_own_file_and_artifacts(self) -> None:
        (self.pack / "profiles").mkdir()
        (self.pack / "profiles/asr.yaml").write_text("id: asr\n")
        plan = self.plan()
        for artifact in plan["artifacts"]:
            path = Path(artifact["path"])
            artifact["path"] = f"build/{path.stem}-{{profile}}{path.suffix}"
            for folder in ("build", "expected"):
                (self.conf / folder / f"{path.stem}-asr{path.suffix}").write_bytes(b"x")
        bound = terminal.bound_files(self.pack, plan, "asr")
        for name in ("profiles/asr.yaml", "conformance/build/conformance-asr.txt",
                     "conformance/expected/conformance-asr.tape"):
            self.assertIn(name, bound)

    def test_a_save_assertion_comes_before_anything_is_typed_after_the_reset(self) -> None:
        script = [{"type": "A\r"}, {"reset": True}, {"expect": "ONE", "probe": "save"},
                  {"type": "B\r"}, {"reset": True}, {"type": "C\r"},
                  {"expect": "TWO", "probe": "save"}]
        self.assertTrue(any("before anything is typed" in e for e in terminal.validate_steps(script)))

    def test_a_frame_must_carry_exactly_what_its_code_prints(self) -> None:
        def frame(code, events):
            return {"ev": "char", "src": "program", "code": code, "events": events}

        a = {"type": "print", "char": "A"}
        cases = {
            "no code": {"ev": "char", "src": "program", "events": [a]},
            "text code": frame("65", [a]),
            "out of range": frame(200, []),
            "two prints": frame(65, [a, a]),
            "wrong glyph": frame(66, [a]),
            "unknown event": frame(65, [{"type": "smudge"}]),
            "missing event": frame(65, []),
            "event for a control": frame(18, [a]),
            "silent bell code": frame(7, []),
        }
        for name, message in cases.items():
            with self.subTest(name):
                report = self.run_host(f"echo '{json.dumps(message)}'; sleep 5")
                self.assertIn("protocol", report["error"])
                self.assertEqual(report["samples"], 0)

    def test_listing_and_conformance_read_nothing_outside_the_pack(self) -> None:
        for name in ("platform.yaml", "conformance/demake-plan.yaml", "conformance/results/default.json",
                     "conformance/build/conformance.txt"):
            path = self.pack / name
            saved = path.read_bytes()
            away = self.tmp / "away"
            away.write_bytes(saved)
            path.unlink()
            path.symlink_to(away)
            with self.subTest(name):
                listed, why = pack_status(self.pack)
                self.assertFalse(listed)
                self.assertIn("outside", why)
            path.unlink()
            path.write_bytes(saved)

    def test_shared_sources_cannot_be_moved_outside_the_repository(self) -> None:
        shared = self.pack.parent.parent / "web" / "tty"
        away = self.tmp / "away-tty"
        shared.rename(away)
        shared.symlink_to(away)
        with self.assertRaises(ValueError):
            terminal.bound_files(self.pack, self.plan())
        report = self.run_host("echo started >&2")
        self.assertIn("web/tty", report["error"])
        self.assertFalse(pack_status(self.pack)[0])

    def test_a_build_does_not_follow_a_linked_source_directory(self) -> None:
        away = self.tmp / "away-src"
        (self.conf / "src").rename(away)
        (self.conf / "src").symlink_to(away)
        with patch("dmk.cli.subprocess.run", wraps=subprocess.run) as run:
            rc, out, err = run_cli("build", str(self.conf), "--targets-dir", str(self.pack.parent))
        self.assertEqual(rc, 1, out + err)
        self.assertIn("outside", err)
        self.assertFalse(any("build.sh" in str(c.args) for c in run.call_args_list))

    def test_a_result_from_another_adapter_is_stale(self) -> None:
        path = self.pack / "platform.yaml"
        edit(path, "adapter: terminal", "adapter: emu_qa")
        listed, why = pack_status(self.pack)
        self.assertFalse(listed)
        self.assertIn("adapter", why)

    def test_node_variables_do_not_reach_the_version_probe(self) -> None:
        home = self.tmp / "node"
        (home / "bin").mkdir(parents=True)
        binary = home / "bin/node"
        binary.write_text('#!/bin/sh\n[ -z "$NODE_OPTIONS$NODE_PATH$NODE_V8_COVERAGE" ] || exit 9\n'
                          'echo v26.13.1\n')
        binary.chmod(0o755)
        with patch.dict(os.environ, {"DMK_NODE_HOME": str(home), "NODE_OPTIONS": "--nonsense",
                                     "NODE_PATH": "/x", "NODE_V8_COVERAGE": "/x"}):
            self.assertEqual(toolchain_status(self.platform()["toolchain"]), "ok")
            proc = subprocess.run(["bash", str(PACK / "build.sh"), str(CONF / "src"),
                                   str(self.tmp / "out.txt")], capture_output=True, text=True,
                                  check=False)
            self.assertNotIn("reports", proc.stderr)

    def test_a_transcript_that_is_not_text_is_an_error_not_a_crash(self) -> None:
        path = self.tmp / "t.txt"
        path.write_bytes(b"\xff\n")
        result = get_verifier("transcript_text").verify(path, {}, {"timing": {"chars_per_second": 10}})
        self.assertTrue(result.errors)


class TestEntryPointConfinement(unittest.TestCase):
    """Every command refuses a linked-away file before it reads it or runs a build (review round 3)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.pack = copy_tree(self.tmp / "repo")
        self.conf = self.pack / "conformance"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def cli(self, *argv: str) -> tuple[int, str, list[str]]:
        """(exit code, all output, build scripts run)."""
        with patch("dmk.cli.subprocess.run", wraps=subprocess.run) as run:
            rc, out, err = run_cli(*argv, "--targets-dir", str(self.pack.parent))
        return rc, out + err, [str(c.args[0]) for c in run.call_args_list if "build.sh" in str(c.args)]

    def link_away(self, path: Path, content: bytes | None = None) -> None:
        away = self.tmp / "away" / path.name
        away.parent.mkdir(exist_ok=True)
        if path.is_dir():
            path.rename(away)
        else:
            away.write_bytes(path.read_bytes() if content is None else content)
            path.unlink(missing_ok=True)
        path.symlink_to(away)

    def test_linked_shared_sources_stop_the_build_and_conformance(self) -> None:
        for name in ("web/tty", "web/tty/device.js"):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                self.tmp = Path(tmp)
                self.pack = copy_tree(self.tmp / "repo")
                self.conf = self.pack / "conformance"
                self.link_away(self.tmp / "repo" / name)
                rc, output, builds = self.cli("build", str(self.conf))
                self.assertEqual(rc, 1, output)
                self.assertIn("web/tty", output)
                self.assertEqual(builds, [])
                rc, output, builds = self.cli("conformance", "tty-asr33")
                self.assertNotEqual(rc, 0, output)
                self.assertNotIn("builds=pass", output)
                self.assertEqual(builds, [])

    def test_commands_do_not_read_a_linked_pack_or_showcase_file(self) -> None:
        secret = b"name: SENTINEL-OUTSIDE\n"
        for name in ("platform.yaml", "conformance/source-spec.yaml", "conformance/demake-plan.yaml"):
            for command in ("check", "build", "qa", "cutsheet"):
                with self.subTest(name, command=command), tempfile.TemporaryDirectory() as tmp:
                    self.tmp = Path(tmp)
                    self.pack = copy_tree(self.tmp / "repo")
                    self.conf = self.pack / "conformance"
                    self.link_away(self.pack / name, secret)
                    rc, output, builds = self.cli(command, str(self.conf))
                    self.assertNotEqual(rc, 0, output)
                    self.assertIn("outside", output)
                    self.assertNotIn("SENTINEL", output)
                    self.assertEqual(builds, [])

    def test_listing_and_doctor_show_nothing_from_a_linked_file(self) -> None:
        self.link_away(self.pack / "platform.yaml",
                       (self.pack / "platform.yaml").read_bytes().replace(b"name: ", b"name: SENTINEL ", 1))
        for argv in (("targets", "--all"), ("targets",), ("doctor",),
                     ("doctor", "--target", "tty-asr33")):
            with self.subTest(argv):
                rc, output, _ = self.cli(*argv)
                self.assertNotIn("SENTINEL", output)
                self.assertNotIn("26.13.1", output)
                if argv != ("targets",):
                    self.assertIn("outside", output)
                if argv[0] == "doctor":
                    self.assertEqual(rc, 1, output)

    def test_a_linked_profile_is_not_displayed(self) -> None:
        edit(self.pack / "platform.yaml", "\ntoolchain:", "\nprofiles: [asr]\ndefault_profile: asr\ntoolchain:")
        (self.pack / "profiles").mkdir()
        away = self.tmp / "asr.yaml"
        away.write_text("name: SENTINEL-OUTSIDE\n")
        (self.pack / "profiles/asr.yaml").symlink_to(away)
        rc, output, _ = self.cli("targets", "--all")
        self.assertNotIn("SENTINEL", output)
        self.assertIn("outside", output)

    def test_a_profile_or_build_script_name_cannot_leave_the_pack(self) -> None:
        away = self.tmp / "repo" / "targets" / "away.sh"
        away.write_text("#!/bin/sh\nexit 0\n")
        edit(self.pack / "platform.yaml", "build_script: build.sh", "build_script: ../away.sh")
        with patch("dmk.cli.subprocess.run", wraps=subprocess.run) as run:
            rc, out, err = run_cli("build", str(self.conf), "--targets-dir", str(self.pack.parent))
        self.assertEqual(rc, 1, out + err)
        self.assertIn("outside", err)
        self.assertFalse(any("away.sh" in str(c.args) for c in run.call_args_list))

        (self.tmp / "repo" / "targets" / "evil.yaml").write_text("name: SENTINEL-OUTSIDE\n")
        edit(self.pack / "platform.yaml", "\ntoolchain:", "\nprofiles: [../../evil]\ntoolchain:")
        rc, output, _ = self.cli("targets", "--all")
        self.assertNotIn("SENTINEL", output)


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
        path = self.conf / "src/program.tty"
        path.write_bytes(path.read_bytes().replace(b"PUNCH\n", b""))
        self.assert_fails("TAPE Q7X")

    def test_corrupted_tape_fails(self) -> None:
        edit(self.pack / "vm.mjs", "appendFileSync(path, Uint8Array.of(code))",
             "appendFileSync(path, Uint8Array.of(code === 0x37 ? 0x38 : code))")
        self.assert_fails("TAPE Q7X")

    def test_output_from_before_the_input_is_stale(self) -> None:
        edit(self.conf / "src/program.tty", "INPUT\nPRINTREV REVERSED\n",
             "PRINT REVERSED 24BA\nINPUT\n")
        self.assert_fails("REVERSED")

    def test_literal_output_cannot_stand_in_for_the_typed_input(self) -> None:
        edit(self.conf / "src/program.tty", "PRINTREV REVERSED\n", "PRINT REVERSED 24BA\n")
        self.assert_fails("71DC")

    def test_literal_output_cannot_stand_in_for_the_tape_read_back(self) -> None:
        edit(self.conf / "src/program.tty", "TAPE TAPE\n", "PRINT TAPE Q7X\n")
        self.assert_fails("TAPE Z9")

    def test_a_program_of_literals_fails_even_with_matching_evidence(self) -> None:
        (self.conf / "src/program.tty").write_text(
            "STRIKE ASR-33 PROBE\nPRINT READY\nPRINT TAPE Q7X\nPRINT TAPE Z9\nINPUT\n"
            "PRINT REVERSED 24BA\nPRINT REVERSED 71DC\nBELL\nINPUT\nPRINT PUNCHED\nHALT\n")
        with patch.object(terminal, "_compare"):  # as if the author wrote matching goldens
            self.assert_fails("does not depend")

    def test_a_baud_derived_rate_is_enough(self) -> None:
        edit(self.pack / "platform.yaml", "  chars_per_second: 10\n", "")
        report = self.run_pack()
        self.assertTrue(report["ok"], report["error"])

    def test_echo_of_the_typed_keys_is_not_program_output(self) -> None:
        def add(plan):
            script = plan["qa_script"]
            at = script.index({"type": "AB42\r"}) + 1
            script.insert(at, {"expect": "AB42", "within_s": 3})

        self.plan(add)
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
