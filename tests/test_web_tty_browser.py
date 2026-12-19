"""Headless-Chromium check of the teleprinter room (opt-in: DMK_BROWSER_TESTS=1, needs chromium and node)."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from dmk.web import build_web_showcase

REPO = Path(__file__).resolve().parent.parent


CHROMIUM = os.environ.get("DMK_CHROMIUM") or shutil.which("chromium")  # DMK_CHROMIUM: explicit browser path


@unittest.skipUnless(
    os.environ.get("DMK_BROWSER_TESTS") == "1" and CHROMIUM and shutil.which("node"),
    "set DMK_BROWSER_TESTS=1 with chromium (or DMK_CHROMIUM=path) and node installed",
)
class TestTeleprinterRoomInBrowser(unittest.TestCase):
    def test_verify_script_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            res = subprocess.run(
                ["node", str(REPO / "tools" / "verify_web_tty.mjs"), "--site", str(site),
                 "--out", str(Path(tmp) / "shots"), "--chromium", CHROMIUM],
                capture_output=True, text=True, timeout=300, check=False,
            )
            print(res.stdout)  # the measured times go in the PR
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


class TestRoomFiles(unittest.TestCase):
    """Cheap checks that run everywhere: the page and its modules ship, and nothing leaves the site."""

    def test_room_ships_in_the_built_site(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            for name in ("index.html", "room.css", "main.js", "room.js", "pacing.js", "head.js", "ink.js",
                         "device.js", "package.json", "SOURCES.md"):
                self.assertTrue((site / "tty" / name).is_file(), name)

    def test_room_loads_nothing_from_other_hosts(self) -> None:
        for path in (REPO / "web" / "tty").glob("*"):
            if path.suffix in (".html", ".js", ".css"):
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"https?://", f"{path.name} names a remote host")

    def test_hub_does_not_link_the_room_yet(self) -> None:
        self.assertNotIn("tty/", (REPO / "web" / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
