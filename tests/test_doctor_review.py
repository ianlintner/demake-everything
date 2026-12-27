"""Red tests for the review round: probe under home, network errors, robustness.

These tests are added BEFORE the code changes; run them alone to see them fail.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

import yaml

import dmk.cli as cli
from dmk.doctor import _cache_path, fetch_release, toolchain_status
from tests.test_conformance import run_cli
from tests.test_doctor import PIN, fake_install, pack_with_pin


class TestProbeUnderHome(unittest.TestCase):
    """SPEC-V2 section 6 check 2: probe artifact must exist under $home_env."""

    def _cat_pack(self, root: Path, output: str = "gbdk-4.6.0"):
        pack = pack_with_pin(root, probe={"command": ["cat", "ChangeLog"],
                                          "version_regex": "gbdk-([0-9]+\\.[0-9]+\\.[0-9]+)",
                                          "file": "ChangeLog"},
                             version="1.2.3")
        # Use a version string the regex can match via a custom pin below.
        platform_path = pack / "platform.yaml"
        platform = yaml.safe_load(platform_path.read_text(encoding="utf-8"))
        platform["toolchain"]["version"] = "1.2.3"
        platform["toolchain"]["probe"]["version_regex"] = "v([0-9]+\\.[0-9]+\\.[0-9]+)"
        platform_path.write_text(yaml.safe_dump(platform, sort_keys=False), encoding="utf-8")
        return pack

    def test_cat_probe_with_empty_home_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = self._cat_pack(root)
            home = root / "empty"
            home.mkdir()
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                rc, out, err = run_cli("doctor", "--targets-dir", str(root), "--json")
            self.assertEqual(rc, 2, err)
            self.assertEqual(json.loads(out)["packs"][0]["status"], "missing")

    def test_cat_probe_with_version_file_under_home_is_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = self._cat_pack(root)
            home = root / "home"
            home.mkdir()
            (home / "ChangeLog").write_text("fake v1.2.3\n", encoding="utf-8")
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                rc, out, err = run_cli("doctor", "--targets-dir", str(root), "--json")
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out)["packs"][0]["status"], "ok")

    def test_probe_path_cannot_escape_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pin = {**PIN, "probe": {"command": ["../outside", "-v"],
                                    "version_regex": "v([0-9.]+)"}}
            home = fake_install(root)
            outside = root / "outside"
            outside.write_text("#!/bin/sh\necho v1.2.3\n", encoding="utf-8")
            outside.chmod(0o755)
            self.assertEqual(toolchain_status(pin, _home_override=home), "missing")

    def test_real_pack_probes_declare_a_file_under_home(self) -> None:
        root = Path(__file__).resolve().parent.parent
        for pid in ("gameboy", "gbc", "nes", "snes"):
            with self.subTest(pack=pid):
                platform = yaml.safe_load((root / "targets" / pid / "platform.yaml").read_text())
                probe = platform["toolchain"]["probe"]
                self.assertTrue(probe.get("file"), "real pack must pin a file under home")
                self.assertNotIn("..", probe["file"])
                self.assertFalse(Path(probe["file"]).is_absolute())

    def test_real_packs_with_wrong_home_report_missing(self) -> None:
        """The PR review finding: cat on PATH must not fake an installed pack."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "empty"
            root.mkdir()
            with patch.dict(os.environ, {"GBDK_HOME": str(root),
                                         "PVSNESLIB_HOME": str(root),
                                         "DMK_NODE_HOME": str(root)}):
                rc, out, err = run_cli("doctor", "--targets-dir",
                                       str(Path(__file__).resolve().parent.parent / "targets"),
                                       "--json")
            self.assertEqual(rc, 2, err)
            data = json.loads(out)
            by_id = {p["target"]: p["status"] for p in data["packs"]}
            self.assertEqual(by_id, {"gameboy": "missing", "gbc": "missing", "nes": "missing",
                                     "snes": "missing", "tty-asr33": "missing"})


class TestDoctorNetworkAndMalformedInput(unittest.TestCase):
    def test_download_network_error_is_reported_not_raised(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = pack_with_pin(root)
            home = fake_install(root)
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home),
                                         "XDG_CACHE_HOME": str(root / "cache")}), \
                 patch("dmk.doctor.fetch_release", side_effect=URLError("offline")):
                rc, out, err = run_cli("doctor", "--targets-dir", str(root),
                                       "--download", "--json")
            self.assertEqual(rc, 1)
            data = json.loads(out)
            self.assertEqual(data["packs"][0]["status"], "checksum-mismatch")
            self.assertIn("offline", err + json.dumps(data["errors"]))

    def test_fetch_release_replaces_corrupt_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            url = "https://example.org/releases/fake-1.2.3.tar.gz"
            with patch.dict(os.environ, {"XDG_CACHE_HOME": str(root)}):
                first = _cache_path(url)
                first.parent.mkdir(parents=True, exist_ok=True)
                first.write_bytes(b"corrupt")
                downloads = []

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
                        self.sent = True
                        return b"fresh release"

                def fake_open(target, timeout=None):
                    downloads.append(target)
                    return Response()

                with patch("urllib.request.urlopen", side_effect=fake_open):
                    second = fetch_release(url, expected_sha256=hashlib.sha256(
                        b"fresh release").hexdigest())
                self.assertEqual(downloads, [url])
                self.assertEqual(second.read_bytes(), b"fresh release")

    def test_malformed_probe_is_mismatch_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = fake_install(root)
            pin = {**PIN, "probe": {"command": ["bin/fake", "-v"],
                                    "version_regex": "1\\.2\\.3"}}
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                self.assertEqual(toolchain_status(pin), "mismatch")
            pin_null = {**PIN, "probe": None}
            with patch.dict(os.environ, {"DMK_TEST_TOOL_HOME": str(home)}):
                self.assertEqual(toolchain_status(pin_null), "missing")


if __name__ == "__main__":
    unittest.main()
