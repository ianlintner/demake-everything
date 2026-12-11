"""Integration checks: boot-array removal, native upload handshake and a headless smoke run."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TOOLS = REPO / "tools" / "lakesnes"
SCRATCH = TOOLS / ".scratch"
PROTOCOL_URL = "https://snes.nesdev.org/wiki/Booting_the_SPC700"


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestLakeSnesSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.png = Path(cls.tmp.name) / "frame300.png"
        proc = subprocess.run(
            ["node", str(TOOLS / "smoke.mjs"), "--png", str(cls.png)],
            capture_output=True, text=True, timeout=300, check=False,
        )
        cls.proc = proc
        cls.report = json.loads(proc.stdout) if proc.stdout.strip() else {}

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_stdout_is_pure_json_and_exit_zero(self) -> None:
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr[-800:])
        self.assertIsInstance(self.report, dict)
        self.assertTrue(self.report, "no JSON on stdout")

    def test_video(self) -> None:
        self.assertGreater(self.report["distinct_colors_frame300"], 8)
        self.assertTrue(self.report["frame_changed_100_vs_300"])
        self.assertEqual(self.png.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_input(self) -> None:
        self.assertTrue(self.report["picture_changed_after_start"])

    def test_audio(self) -> None:
        self.assertTrue(self.report["audio_non_silent_after_jump"])

    def test_speed(self) -> None:
        self.assertLessEqual(self.report["ms_per_frame"]["mean"], 8.0)


class TestBootRemovalAndNativeUpload(unittest.TestCase):
    def test_prepared_source_has_no_boot_array_and_has_native_ipl(self) -> None:
        proc = subprocess.run(
            ["bash", str(TOOLS / "build.sh"), "--prepare-only"],
            capture_output=True, text=True, timeout=300, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
        self.assertTrue(proc.stdout.strip(), "--prepare-only must print the prepared work dir")
        work = Path(proc.stdout.strip().splitlines()[-1])
        try:
            self.assertEqual(work.parent, SCRATCH)
            apu = (work / "src" / "snes" / "apu.c").read_text(encoding="utf-8")
            self.assertNotIn("bootRom", apu)
            self.assertFalse(re.search(r"0x[0-9a-fA-F]{2}\s*,\s*0x[0-9a-fA-F]{2}\s*,\s*0x[0-9a-fA-F]{2}", apu))
            self.assertIn("apu_iplPoll", apu)
            self.assertTrue((work / "src" / "LICENSE.txt").is_file())
        finally:
            if work.parent == SCRATCH and work.name.startswith("build."):
                shutil.rmtree(work)

    def test_ipl_patch_cites_published_protocol_and_is_declared(self) -> None:
        patches = sorted((TOOLS / "patches").glob("*ipl*.patch"))
        self.assertEqual(len(patches), 1)
        text = patches[0].read_text(encoding="utf-8")
        self.assertIn(PROTOCOL_URL, text)
        manifest = json.loads((REPO / "web/vendor/lakesnes.build.json").read_text(encoding="utf-8"))
        entry = [p for p in manifest["patches"] if "ipl" in p["path"]]
        self.assertEqual(len(entry), 1)
        self.assertEqual(entry[0]["protocol_url"], PROTOCOL_URL)


if __name__ == "__main__":
    unittest.main()
