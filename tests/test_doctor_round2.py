"""Red tests for review round 2 (compiler presence, implicit home, robustness).

Added before the code changes; run this file alone to see the failures.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

import dmk.cli as cli
from dmk.doctor import _cache_path, fetch_release, qa_reachable, toolchain_status
from tests.test_conformance import run_cli
from tests.test_doctor import PIN, fake_install, pack_with_pin


class TestCompilerRequiredUnderHome(unittest.TestCase):
    """A version file alone does not mean the toolchain is installed."""

    def test_missing_compiler_with_version_file_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            (home / "ChangeLog").write_text("gbdk-4.6.0\n", encoding="utf-8")
            pin = {**PIN, "probe": {
                "command": ["cat", "ChangeLog"],
                "version_regex": "v([0-9.]+)",
                "file": "ChangeLog",
                "requires": ["bin/lcc"],
            }}
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                self.assertEqual(toolchain_status(pin), "missing")

    def test_present_compiler_with_version_file_is_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = fake_install(root)
            (home / "ChangeLog").write_text("fake v1.2.3\n", encoding="utf-8")
            pin = {**PIN, "probe": {
                "command": ["cat", "ChangeLog"],
                "version_regex": "v([0-9.]+)",
                "file": "ChangeLog",
                "requires": ["bin/fake"],
            }}
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                self.assertEqual(toolchain_status(pin), "ok")

    def test_real_packs_require_their_compiler(self) -> None:
        root = Path(__file__).resolve().parent.parent
        expected = {
            "gameboy": "bin/lcc",
            "gbc": "bin/lcc",
            "nes": "bin/lcc",
            "snes": "devkitsnes/bin/816-tcc",
        }
        for pid, compiler in expected.items():
            with self.subTest(pack=pid):
                platform = yaml.safe_load((root / "targets" / pid / "platform.yaml").read_text())
                requires = platform["toolchain"]["probe"].get("requires", [])
                self.assertIn(compiler, requires)

    def test_real_packs_with_only_version_files_report_missing(self) -> None:
        """Both version files extracted into empty homes must report missing."""
        target_root = Path(__file__).resolve().parent.parent / "targets"
        with tempfile.TemporaryDirectory() as tmp:
            gb = Path(tmp) / "gb"
            snes = Path(tmp) / "snes"
            gb.mkdir()
            (gb / "ChangeLog").write_text("gbdk-4.6.0\n", encoding="utf-8")
            (snes / "pvsneslib").mkdir(parents=True)
            (snes / "pvsneslib" / "pvsneslib_version.txt").write_text("4.8.0\n", encoding="utf-8")
            node = Path(tmp) / "node"  # a version file only, no bin/node
            node.mkdir()
            (node / "ChangeLog").write_text("v26.13.1\n", encoding="utf-8")
            with patch.dict(os.environ, {"GBDK_HOME": str(gb), "PVSNESLIB_HOME": str(snes),
                                         "DMK_NODE_HOME": str(node)}):
                rc, out, err = run_cli("doctor", "--targets-dir", str(target_root), "--json")
            self.assertEqual(rc, 2, err)
            data = json.loads(out)
            by_id = {p["target"]: p["status"] for p in data["packs"]}
            self.assertEqual(by_id, {"gameboy": "missing", "gbc": "missing", "nes": "missing",
                                     "snes": "missing", "tty-asr33": "missing"})


class TestBuildGateHomeResolution(unittest.TestCase):
    """The gate must resolve the same home as build.sh when the env is unset."""

    def test_implicit_home_gate_refuses_wrong_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root, home_env="GBDK_HOME")
            default = root / ".local" / "share" / "gbdk"
            binary = default / "bin" / "fake"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\necho 'fake v9.9.9'\n", encoding="utf-8")
            binary.chmod(0o755)
            env = dict(os.environ)
            env.pop("GBDK_HOME", None)
            env["HOME"] = str(root)
            with patch.dict(os.environ, env, clear=True), \
                 patch("dmk.cli._build_artifacts", return_value=0) as build:
                rc, out, err = run_cli("build", str(pack / "conformance"),
                                       "--targets-dir", str(root))
            self.assertEqual(rc, 1, err)
            self.assertIn("mismatch", out + err)
            build.assert_not_called()

    def test_implicit_home_gate_warns_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root, home_env="GBDK_HOME")
            env = dict(os.environ)
            env.pop("GBDK_HOME", None)
            env["HOME"] = str(root)
            with patch.dict(os.environ, env, clear=True), \
                 patch("dmk.cli._build_artifacts", return_value=0):
                rc, out, err = run_cli("build", str(pack / "conformance"),
                                       "--targets-dir", str(root))
            self.assertEqual(rc, 0, err)
            self.assertIn("WARNING: pinned toolchain missing", out)

    def test_implicit_home_gate_allows_matching_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root, home_env="GBDK_HOME")
            default = root / ".local" / "share" / "gbdk"
            binary = default / "bin" / "fake"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\necho 'fake v1.2.3'\n", encoding="utf-8")
            binary.chmod(0o755)
            env = dict(os.environ)
            env.pop("GBDK_HOME", None)
            env["HOME"] = str(root)
            with patch.dict(os.environ, env, clear=True), \
                 patch("dmk.cli._build_artifacts", return_value=0) as build:
                rc, out, err = run_cli("build", str(pack / "conformance"),
                                       "--targets-dir", str(root))
            self.assertEqual(rc, 0, err)
            build.assert_called_once()


class TestRoundTwoRobustness(unittest.TestCase):
    def test_unique_temp_files_for_concurrent_downloads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            url = "https://example.org/releases/concurrent.tar.gz"
            expected = hashlib.sha256(b"payload").hexdigest()
            with patch.dict(os.environ, {"XDG_CACHE_HOME": str(tmp)}):
                dest = _cache_path(url)
                errors = []
                barrier = threading.Barrier(2)

                class Response:
                    def __init__(self):
                        self.sent = False

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return False

                    def read(self, size=-1):
                        if self.sent:
                            return b""
                        barrier.wait(timeout=5)
                        self.sent = True
                        return b"payload"

                def run():
                    try:
                        with patch("urllib.request.urlopen", return_value=Response()):
                            fetch_release(url, expected_sha256=expected)
                    except Exception as exc:  # pragma: no cover - test records it
                        errors.append(exc)

                threads = [threading.Thread(target=run) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=10)
                self.assertEqual(errors, [])
                self.assertEqual(dest.read_bytes(), b"payload")
                self.assertEqual(list(dest.parent.glob("*.part")), [])

    def test_list_valued_home_env_is_missing(self) -> None:
        pin = {**PIN, "home_env": ["GBDK_HOME"]}
        self.assertEqual(toolchain_status(pin), "missing")

    def test_bad_qa_port_is_unreachable(self) -> None:
        with patch.dict(os.environ, {"EMU_QA_URL": "http://localhost:invalid"}):
            self.assertFalse(qa_reachable())

    def test_symlink_escape_from_home_is_rejected(self) -> None:
        if not hasattr(os, "symlink"):
            self.skipTest("no symlink support")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside"
            outside.mkdir()
            (outside / "fake").write_text("#!/bin/sh\necho fake v1.2.3\n", encoding="utf-8")
            (outside / "fake").chmod(0o755)
            home = fake_install(root)
            (home / "bin").rename(home / "bin.real")
            os.symlink(outside, home / "bin")
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                self.assertEqual(toolchain_status(PIN), "missing")


if __name__ == "__main__":
    unittest.main()
