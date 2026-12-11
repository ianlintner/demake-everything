"""Headless Node smoke run of the vendored binjgb core against both Game Boy showcase ROMs."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SMOKE = REPO / "tools" / "binjgb" / "smoke.mjs"


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestBinjgbSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.proc = subprocess.run(["node", str(SMOKE)], capture_output=True, text=True, timeout=300, check=False)
        cls.report = json.loads(cls.proc.stdout) if cls.proc.stdout.strip() else {}

    def test_exit_zero_and_json(self) -> None:
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr[-800:])
        self.assertTrue(self.report)

    def test_blockcraft_picture_changes_after_start(self) -> None:
        r = self.report["blockcraft-gb"]
        self.assertTrue(r["picture_changed_after_start"])
        self.assertGreater(r["distinct_colors"], 1)

    def test_palette_ids_change_the_picture(self) -> None:
        r = self.report["blockcraft-gb"]
        self.assertEqual(r["palette_count"], len(r["palette_frames"]))
        self.assertEqual(len(set(r["palette_frames"])), r["palette_count"])
        self.assertEqual(r["out_of_range_palette_ignored"], True)

    def test_agent_chat_runs(self) -> None:
        r = self.report["agent-chat-gb"]
        self.assertTrue(r["picture_changed_after_start"])
        self.assertGreater(r["distinct_colors"], 1)


if __name__ == "__main__":
    unittest.main()
