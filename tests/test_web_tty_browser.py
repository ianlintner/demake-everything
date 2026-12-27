"""Headless-Chromium check of the teleprinter room (opt-in: DMK_BROWSER_TESTS=1, needs chromium and node)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from dmk.verifiers import get_verifier
from dmk.web import build_web_showcase
from tests.spec_examples import example_83
from tests.test_web_snes import _find_chromium

REPO = Path(__file__).resolve().parent.parent


# Discovery matches tests/test_web_snes.py: DMK_CHROMIUM, then PATH browser
# names (chromium/chromium-browser/google-chrome/google-chrome-stable), then a
# Playwright browser directory (PLAYWRIGHT_BROWSERS_PATH or /opt/playwright),
# including the headless shell.
CHROMIUM = _find_chromium()


@unittest.skipUnless(
    os.environ.get("DMK_BROWSER_TESTS") == "1" and CHROMIUM and shutil.which("node"),
    "set DMK_BROWSER_TESTS=1 with chromium (or DMK_CHROMIUM / PLAYWRIGHT_BROWSERS_PATH) and node installed",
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
            evidence = [line for line in res.stdout.splitlines() if line.startswith("  {")]
            self.assertTrue(evidence, res.stdout + res.stderr)
            # The real response header for the built hub's core: streaming compile needs it.
            wasm = json.loads(evidence[0]).get("hub_wasm", {})
            self.assertEqual(wasm.get("content_type"), "application/wasm", res.stdout + res.stderr)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestTearOffTextPassesVerifier(unittest.TestCase):
    """Every text export the Node tests produce passes `transcript_text` with the spec 8.3 limits."""

    def test_exports_pass_the_verifier(self) -> None:
        platform, plan = example_83()
        limits = next(a for a in platform["artifacts"] if a["kind"] == "transcript")["limits"]
        verifier = get_verifier("transcript_text")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "exports"
            proc = subprocess.run(
                ["node", "--test", str(REPO / "tests" / "js" / "tty" / "export.test.mjs")],
                capture_output=True, text=True, timeout=120, check=False,
                env={**os.environ, "DMK_TTY_EXPORT_DIR": str(out)},
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            exports = sorted(out.glob("*.txt"))
            self.assertGreaterEqual(len(exports), 6)
            for path in exports:
                for label, budget in (("platform limits", limits), ("plan budget", plan["artifacts"][0]["budget"])):
                    with self.subTest(export=path.name, budget=label):
                        self.assertEqual(verifier.verify(path, budget, platform).errors, [])


class TestRoomFiles(unittest.TestCase):
    """Cheap checks that run everywhere: the page and its modules ship, and nothing leaves the site."""

    def test_room_ships_in_the_built_site(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            for name in ("index.html", "room.css", "main.js", "room.js", "pacing.js", "head.js", "ink.js",
                         "device.js", "package.json", "SOURCES.md", "scroll.js", "export.js", "pdf.js", "png.js",
                         "paperimage.js", "faults.js", "station.js", "tape.js"):
                self.assertTrue((site / "tty" / name).is_file(), name)

    def test_room_loads_nothing_from_other_hosts(self) -> None:
        for path in (REPO / "web" / "tty").glob("*"):
            if path.suffix in (".html", ".js", ".css"):
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"https?://", f"{path.name} names a remote host")

    def test_hub_links_the_room_without_embedding_it(self) -> None:
        hub = (REPO / "web" / "index.html").read_text(encoding="utf-8")
        self.assertRegex(hub, r'<a [^>]*id="nav-tty"[^>]*href="\./tty/"')
        self.assertNotRegex(hub, r"<(iframe|embed|object)\b[^>]*tty/")

    def test_built_hub_links_the_room(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            self.assertIn('href="./tty/"', (site / "index.html").read_text(encoding="utf-8"))
            self.assertTrue((site / "tty" / "index.html").is_file())

    def test_faults_are_off_in_the_page_markup(self) -> None:
        page = (REPO / "web" / "tty" / "index.html").read_text(encoding="utf-8")
        for box in ("fault-paper-out", "fault-jam"):
            tag = next(t for t in page.split("<") if f'id="{box}"' in t)
            self.assertNotIn("checked", tag, box)


if __name__ == "__main__":
    unittest.main()
