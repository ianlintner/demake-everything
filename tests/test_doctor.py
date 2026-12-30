"""Toolchain pins and `dmk doctor` (SPEC-V2 section 6).

Tests are written first: every case here fails until the doctor module and
CLI command land. The fake install roots keep the tests offline and let us
distinguish "not installed" from "wrong version" deterministically.
"""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any
from unittest.mock import patch

import yaml

import dmk.cli as cli
from dmk.conformance import pack_status
from tests.test_conformance import make_pack, run_cli

PIN: dict[str, Any] = {
    "name": "Fake Toolchain 1.2.3",
    "build_script": "build.sh",
    "version": "1.2.3",
    "home_env": "DMK_TEST_TOOL_HOME",
    "probe": {"command": ["bin/fake", "-v"], "version_regex": "v([0-9]+\\.[0-9]+\\.[0-9]+)"},
    "source": {
        "url": "https://example.org/releases/fake-1.2.3.tar.gz",
        "sha256": "a" * 64,
        "licence_spdx": "Zlib",
    },
    "container": {"image": "ghcr.io/example/fake", "digest": "sha256:" + "b" * 64},
}


def pack_with_pin(root: Path, **overrides) -> Path:
    """A minimal listed pack with a configurable toolchain pin."""
    pack = make_pack(root)
    platform_path = pack / "platform.yaml"
    platform = yaml.safe_load(platform_path.read_text(encoding="utf-8"))
    platform["toolchain"] = {**PIN, **overrides}
    platform_path.write_text(yaml.safe_dump(platform, sort_keys=False), encoding="utf-8")
    return pack


def fake_install(root: Path, output: str = "fake v1.2.3", executable: bool = True) -> Path:
    home = root / "tool"
    binary = home / "bin" / "fake"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\nprintf '%s\\n' '" + output + "'\n", encoding="utf-8")
    if executable:
        binary.chmod(0o755)
    return home


def doctor(*argv: str):
    return run_cli("doctor", *argv)


class TestDoctorStatuses(unittest.TestCase):
    def test_installed_matching_pin_is_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root)
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                rc, out, err = doctor("--targets-dir", str(pack.parent))
            self.assertEqual(rc, 0, err)
            self.assertIn("ok", out)

    def test_missing_home_is_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = pack_with_pin(Path(tmp))
            env = dict(os.environ)
            env.pop("DMK_TEST_TOOL_HOME", None)
            with patch.dict(os.environ, env, clear=True):
                rc, out, err = doctor("--targets-dir", str(pack.parent))
            self.assertEqual(rc, 2, err)
            self.assertIn("missing", out)

    def test_wrong_version_is_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root, output="fake v9.9.9")
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                rc, out, err = doctor("--targets-dir", str(pack.parent))
            self.assertEqual(rc, 1, err)
            self.assertIn("mismatch", out)

    def test_wrong_beats_missing_across_packs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root, output="fake v9.9.9")
            # A second pack with no pin and no install: its `unpinned` must not
            # mask the first pack's `mismatch`.
            run_cli("new-target", "second", "--into", str(root))
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                rc, out, err = doctor("--targets-dir", str(root))
            self.assertEqual(rc, 1, err)

    def test_unpinned_is_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = pack_with_pin(Path(tmp), version="TO-PIN")
            rc, out, err = doctor("--targets-dir", str(pack.parent))
            self.assertEqual(rc, 2, err)
            self.assertIn("unpinned", out)

    def test_version_without_regex_match_is_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root, output="fake build 42")
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                rc, out, err = doctor("--targets-dir", str(pack.parent))
            self.assertEqual(rc, 1, err)
            self.assertIn("mismatch", out)

    def test_probe_timeout_is_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root, output="fake v1.2.3")
            binary = home / "bin" / "fake"
            binary.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                rc, out, err = doctor("--targets-dir", str(pack.parent))
            self.assertEqual(rc, 1, err)
            self.assertIn("mismatch", out)

    def test_nonexecutable_probe_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root, executable=False)
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                rc, out, err = doctor("--targets-dir", str(pack.parent))
            self.assertEqual(rc, 2, err)
            self.assertIn("missing", out)

    def test_json_reports_each_pack_separately(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = pack_with_pin(Path(tmp))
            rc, out, err = doctor("--targets-dir", str(pack.parent), "--json")
            self.assertEqual(rc, 2, err)
            data = json.loads(out)
            self.assertEqual(data["exit_code"], 2)
            self.assertEqual(data["packs"][0]["status"], "missing")

    def test_target_filters_packs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            run_cli("new-target", "second", "--into", str(root))
            rc, out, err = doctor("--targets-dir", str(root), "--target", "demo", "--json")
            self.assertEqual(rc, 2, err)
            data = json.loads(out)
            self.assertEqual([p["target"] for p in data["packs"]], ["demo"])

    def test_unknown_target_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, err = doctor("--targets-dir", tmp, "--target", "nope")
            self.assertEqual(rc, 2)
            self.assertIn("nope", err)


class TestDoctorDownloadAndContainers(unittest.TestCase):
    def test_download_checks_checksum_from_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root)
            cache = root / "cache"
            cache.mkdir()
            target = cache / "fake-1.2.3.tar.gz"
            target.write_bytes(b"release bytes")
            want = __import__("hashlib").sha256(target.read_bytes()).hexdigest()
            platform_path = pack / "platform.yaml"
            platform = platform_path.read_text(encoding="utf-8").replace(PIN["source"]["sha256"], want)
            platform_path.write_text(platform, encoding="utf-8")
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home),
                                         "XDG_CACHE_HOME": str(cache)}), \
                 patch("dmk.doctor.fetch_release", return_value=target):
                rc, out, err = doctor("--targets-dir", str(root), "--download", "--json")
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual(data["packs"][0]["status"], "ok")

    def test_download_checksum_mismatch_is_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root)
            cached = root / "fake.tar.gz"
            cached.write_bytes(b"wrong bytes")
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}), \
                 patch("dmk.doctor.fetch_release", return_value=cached):
                rc, out, err = doctor("--targets-dir", str(root), "--download", "--json")
            self.assertEqual(rc, 1, err)
            self.assertEqual(json.loads(out)["packs"][0]["status"], "checksum-mismatch")

    def test_containers_flag_checks_local_image_without_pulling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root)
            calls = []

            def fake_inspect(runtime, image):
                calls.append((runtime, image))
                return runtime == "docker" or runtime == "all"

            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}), \
                 patch("dmk.doctor.inspect_image", side_effect=fake_inspect):
                rc, out, err = doctor("--targets-dir", str(root), "--containers", "--json")
            self.assertEqual(calls[0][1], PIN["container"]["image"] + "@" + PIN["container"]["digest"])
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out)["packs"][0]["containers"], "ok")

    def test_containers_missing_reported_without_pull(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root)
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}), \
                 patch("dmk.doctor.inspect_image", return_value=False):
                rc, out, err = doctor("--targets-dir", str(root), "--containers", "--json")
            self.assertEqual(rc, 0, err)  # containers optional: does not change exit priority
            self.assertEqual(json.loads(out)["packs"][0]["containers"], "missing")

    def test_without_container_field_containers_check_is_not_applicable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            del pack  # edit the YAML directly below
            platform_path = root / "demo" / "platform.yaml"
            platform = yaml.safe_load(platform_path.read_text(encoding="utf-8"))
            del platform["toolchain"]["container"]
            platform_path.write_text(yaml.safe_dump(platform, sort_keys=False), encoding="utf-8")
            with patch("dmk.doctor.inspect_image", side_effect=AssertionError("must not inspect")):
                rc, out, err = doctor("--targets-dir", str(root), "--containers", "--json")
            self.assertEqual(rc, 2, err)
            self.assertEqual(json.loads(out)["packs"][0]["containers"], "not_applicable")

    def test_qa_flag_reports_reachability(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            with patch.dict(os.environ, {"EMU_QA_URL": "http://127.0.0.1:9999"}), \
                 patch("dmk.doctor.qa_reachable", return_value=True):
                rc, out, err = doctor("--targets-dir", str(root), "--qa", "--json")
            self.assertEqual(rc, 2, err)  # still missing toolchain
            self.assertEqual(json.loads(out)["qa"], "reachable")


class TestPackListingRequiresPins(unittest.TestCase):
    def test_unpinned_pack_is_unlisted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = pack_with_pin(Path(tmp), version="TO-PIN")
            self.assertFalse(pack_status(pack)[0])

    def test_placeholder_sha_is_unlisted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = pack_with_pin(Path(tmp))
            platform_path = pack / "platform.yaml"
            text = platform_path.read_text(encoding="utf-8").replace(PIN["source"]["sha256"], "0" * 64)
            platform_path.write_text(text, encoding="utf-8")
            self.assertFalse(pack_status(pack)[0])

    def test_missing_source_is_unlisted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = pack_with_pin(Path(tmp))
            platform_path = pack / "platform.yaml"
            platform = yaml.safe_load(platform_path.read_text(encoding="utf-8"))
            del platform["toolchain"]["source"]
            platform_path.write_text(yaml.safe_dump(platform, sort_keys=False), encoding="utf-8")
            self.assertFalse(pack_status(pack)[0])

    def test_pinned_pack_is_still_listed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = pack_with_pin(Path(tmp))
            self.assertEqual(pack_status(pack), (True, "conformant"))


class TestRealPacksArePinned(unittest.TestCase):
    def test_both_committed_packs_have_real_pins(self) -> None:
        root = Path(__file__).resolve().parent.parent
        for pid in ("gameboy", "snes"):
            with self.subTest(pack=pid):
                platform = yaml.safe_load((root / "targets" / pid / "platform.yaml").read_text())
                tool = platform["toolchain"]
                self.assertNotEqual(tool.get("version"), "TO-PIN")
                self.assertRegex(tool.get("version", ""), r"^[0-9]+\.[0-9]+\.[0-9]+$")
                self.assertTrue(tool["source"]["url"].startswith("https://"))
                self.assertRegex(tool["source"]["sha256"], r"^[0-9a-f]{64}$")
                self.assertNotEqual(tool["source"]["sha256"], "0" * 64)
                self.assertTrue(tool.get("home_env"))
                self.assertTrue(tool["probe"]["command"])
                self.assertTrue(tool["probe"]["version_regex"])


class TestBuildRefusesMismatch(unittest.TestCase):
    def test_build_checks_version_before_compiling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root, output="fake v9.9.9")
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}), \
                 patch("dmk.doctor.toolchain_status", return_value="mismatch"):
                rc, out, err = run_cli("build", str(pack / "conformance"),
                                       "--targets-dir", str(root))
            self.assertEqual(rc, 1)
            self.assertIn("mismatch", out + err)

    def test_allow_toolchain_mismatch_is_echoed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(root)}), \
                 patch("dmk.doctor.toolchain_status", return_value="mismatch"), \
                 patch("dmk.cli._build_artifacts", return_value=0):
                rc, out, err = run_cli("build", str(pack / "conformance"),
                                       "--targets-dir", str(root),
                                       "--allow-toolchain-mismatch")
            self.assertEqual(rc, 0, err)
            self.assertIn("--allow-toolchain-mismatch", out)


def unsafe_error(name: str) -> str:
    """The exact confinement diagnostic for a fixture pack named ``name``."""
    return f"{name}: escape.txt resolves outside {name}/"


def make_unsafe_pack(targets_root: Path, outside_dir: Path, name: str,
                     *, manifest_id: str | None = None) -> Path:
    """A pack whose tree escapes via a symlink, so confined_tree rejects it.

    Both the pack and its outside-link destination live under the caller's
    TemporaryDirectory (``targets_root`` and ``outside_dir`` are siblings
    inside it), so cleanup removes every fixture file.
    """
    pack = targets_root / name
    pack.mkdir(parents=True)
    (pack / "platform.yaml").write_text(
        f"id: {manifest_id or name}\n", encoding="utf-8")
    outside = outside_dir / f"unsafe-outside-{name}.txt"
    outside.write_text("outside\n", encoding="utf-8")
    (pack / "escape.txt").symlink_to(outside)
    return pack


def make_targets(tmp: Path) -> tuple[Path, Path]:
    """(targets_root, outside_dir) siblings under one TemporaryDirectory."""
    targets = tmp / "targets"
    outside = tmp / "outside"
    targets.mkdir()
    outside.mkdir()
    return targets, outside


class TestDoctorUnsafeEarlyExitJSON(unittest.TestCase):
    def test_single_rejection_json_envelope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets, outside = make_targets(root)
            make_unsafe_pack(targets, outside, "badpack")
            rc, out, err = doctor("--targets-dir", str(targets), "--json")
            expected = {"packs": [], "qa": "not_checked", "exit_code": 1,
                        "errors": [unsafe_error("badpack")]}
            self.assertEqual(rc, 1)
            self.assertEqual(json.loads(out), expected)
            self.assertEqual(out, json.dumps(expected, indent=2) + "\n")
            self.assertNotIn("ERROR: ", out)
            self.assertEqual(err, f"ERROR: {unsafe_error('badpack')}\n")

    def test_multiple_rejections_sorted_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets, outside = make_targets(root)
            for name in ("zeta", "alpha", "mid"):
                make_unsafe_pack(targets, outside, name)
            rc, out, err = doctor("--targets-dir", str(targets), "--json")
            expected_errors = [unsafe_error(name) for name in ("alpha", "mid", "zeta")]
            self.assertEqual(rc, 1)
            self.assertEqual(json.loads(out), {"packs": [], "qa": "not_checked",
                                               "exit_code": 1, "errors": expected_errors})
            self.assertEqual(out, json.dumps({"packs": [], "qa": "not_checked",
                                              "exit_code": 1,
                                              "errors": expected_errors}, indent=2) + "\n")
            self.assertEqual(err, "".join(f"ERROR: {e}\n" for e in expected_errors))

    def test_target_selects_rejection_by_directory_name_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets, outside = make_targets(root)
            make_unsafe_pack(targets, outside, "realdir",
                             manifest_id="alias-sentinel-9f31")
            with patch("dmk.doctor.load_yaml",
                       side_effect=AssertionError("rejected manifest must not be read")) as load:
                rc, out, err = doctor("--targets-dir", str(targets),
                                      "--target", "realdir", "--json")
                load.assert_not_called()
            self.assertEqual(rc, 1)
            self.assertEqual(json.loads(out), {"packs": [], "qa": "not_checked",
                                               "exit_code": 1,
                                               "errors": [unsafe_error("realdir")]})
            self.assertEqual(err, f"ERROR: {unsafe_error('realdir')}\n")
            self.assertNotIn("alias-sentinel-9f31", out + err)
            with patch("dmk.doctor.load_yaml",
                       side_effect=AssertionError("rejected manifest must not be read")) as load:
                rc2, out2, err2 = doctor("--targets-dir", str(targets),
                                         "--target", "alias-sentinel-9f31", "--json")
                load.assert_not_called()
            self.assertEqual(rc2, 2)  # the alias was never read to match
            self.assertEqual(out2, "")
            self.assertIn("alias-sentinel-9f31", err2)

    def test_unselected_rejection_isolated_from_valid_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets, outside = make_targets(root)
            pack = pack_with_pin(targets)
            make_unsafe_pack(targets, outside, "badpack")
            home = fake_install(root)
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                rc, out, err = doctor("--targets-dir", str(targets),
                                      "--target", pack.name, "--json")
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual([p["target"] for p in data["packs"]], [pack.name])
            self.assertEqual(data["errors"], [])
            self.assertEqual(err, "")
            self.assertNotIn("badpack", out + err)

    def test_plain_text_rejection_keeps_stderr_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets, outside = make_targets(root)
            make_unsafe_pack(targets, outside, "badpack")
            rc, out, err = doctor("--targets-dir", str(targets))
            self.assertEqual(rc, 1)
            self.assertEqual(out, "")
            self.assertEqual(err, f"ERROR: {unsafe_error('badpack')}\n")

    def test_unknown_target_still_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets, outside = make_targets(root)
            make_unsafe_pack(targets, outside, "badpack")
            rc, out, err = doctor("--targets-dir", str(targets), "--target", "nope", "--json")
            self.assertEqual(rc, 2)
            self.assertEqual(out, "")
            self.assertIn("ERROR: target pack not found: nope", err)
            self.assertNotIn("badpack", out + err)

    def test_ordinary_json_report_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            targets, outside = make_targets(Path(tmp))
            pack = pack_with_pin(targets)
            env = dict(os.environ)
            env.pop("DMK_TEST_TOOL_HOME", None)  # inherit nothing from the host
            with patch.dict(os.environ, env, clear=True):
                rc, out, err = doctor("--targets-dir", str(targets), "--json")
            self.assertEqual(rc, 2, err)
            data = json.loads(out)
            self.assertEqual(data["exit_code"], 2)
            self.assertEqual(data["qa"], "not_checked")
            self.assertEqual(len(data["packs"]), 1)
            self.assertEqual(data["packs"][0]["status"], "missing")
            self.assertEqual(out, json.dumps(data, indent=2) + "\n")

    def test_all_flags_refusal_calls_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets, outside = make_targets(root)
            # A usable sibling: any implementation that checked packs instead of
            # refusing early would produce a partial report or call check_pack.
            pack_with_pin(targets)
            make_unsafe_pack(targets, outside, "badpack")
            with patch("dmk.doctor.check_pack",
                       side_effect=AssertionError("check_pack must not run")) as check, \
                 patch("dmk.doctor.qa_reachable",
                       side_effect=AssertionError("qa_reachable must not run")) as qa, \
                 patch("dmk.doctor.fetch_release",
                       side_effect=AssertionError("fetch_release must not run")) as fetch, \
                 patch("dmk.doctor.toolchain_status",
                       side_effect=AssertionError("toolchain probes must not run")) as probe, \
                 patch("dmk.doctor.inspect_image",
                       side_effect=AssertionError("container inspects must not run")) as inspect:
                rc, out, err = doctor("--targets-dir", str(targets), "--json",
                                      "--qa", "--download", "--containers")
            expected = {"packs": [], "qa": "not_checked", "exit_code": 1,
                        "errors": [unsafe_error("badpack")]}
            self.assertEqual(rc, 1)
            self.assertEqual(json.loads(out), expected)
            self.assertEqual(out, json.dumps(expected, indent=2) + "\n")
            self.assertEqual(err, f"ERROR: {unsafe_error('badpack')}\n")
            check.assert_not_called()
            qa.assert_not_called()
            fetch.assert_not_called()
            probe.assert_not_called()
            inspect.assert_not_called()

    def test_direct_call_uses_injected_emit_once(self) -> None:
        import dmk.doctor as doctor_module

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets, outside = make_targets(root)
            make_unsafe_pack(targets, outside, "badpack")
            emitted: list[str] = []
            printed: list[str] = []
            stderr: list[str] = []
            with patch("builtins.print", side_effect=lambda *a, **k: printed.append(str(a))):
                rc = doctor_module.doctor(
                    targets, as_json=True, emit=emitted.append, eprint=stderr.append)
            expected = {"packs": [], "qa": "not_checked", "exit_code": 1,
                        "errors": [unsafe_error("badpack")]}
            self.assertEqual(rc, 1)
            self.assertEqual(printed, [])
            self.assertEqual(emitted, [json.dumps(expected, indent=2)])
            self.assertEqual(stderr, [f"ERROR: {unsafe_error('badpack')}"])


# Imported late on purpose: the tests above must run against the new module only.

if __name__ == "__main__":
    unittest.main()
