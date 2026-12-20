"""Headless-Chromium check of the punch room (opt-in: DMK_BROWSER_TESTS=1).

Set DMK_CHROMIUM=/path/to/chromium when the system browser loops on itself.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from dmk.web import build_web_showcase

REPO = Path(__file__).resolve().parent.parent
CHROMIUM = os.environ.get("DMK_CHROMIUM") or shutil.which("chromium")


@unittest.skipUnless(
    os.environ.get("DMK_BROWSER_TESTS") == "1" and CHROMIUM and shutil.which("node"),
    "set DMK_BROWSER_TESTS=1 with chromium (or DMK_CHROMIUM=path) and node installed",
)
class TestPunchRoomInBrowser(unittest.TestCase):
    def test_page_loads_and_a_sample_job_prints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            proc = subprocess.run(
                ["node", str(REPO / "tests" / "browser" / "test_punch.mjs"),
                 "--site", str(site), "--chromium", str(CHROMIUM)],
                capture_output=True, text=True, timeout=180, check=False,
            )
            print(proc.stdout)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("consoleErrors=0 foreignRequests=0", proc.stdout)


if __name__ == "__main__":
    unittest.main()
