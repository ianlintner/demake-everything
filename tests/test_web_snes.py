"""The hub plays SNES showcases on a canvas through the vendored LakeSnes core.

No third-party player, host or CDN may remain anywhere in the repo or the built site.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from dmk.validator import REPO_ROOT
from dmk.web import build_web_showcase

# Assembled so this file does not itself contain the forbidden word.
FORBIDDEN = "emulator" + "js"
SKIP_DIRS = {".git", "site", "__pycache__", ".scratch", ".worktrees", "node_modules"}


def _repo_files():
    for path in REPO_ROOT.rglob("*"):
        if path.is_file() and not (set(path.relative_to(REPO_ROOT).parts) & SKIP_DIRS):
            yield path


class TestNoThirdPartyPlayer(unittest.TestCase):
    def test_repo_never_mentions_the_old_player(self) -> None:
        hits = [
            str(p.relative_to(REPO_ROOT))
            for p in _repo_files()
            if FORBIDDEN.encode() in p.read_bytes().lower()
        ]
        self.assertEqual(hits, [])

    def test_iframe_player_page_is_gone(self) -> None:
        self.assertFalse((REPO_ROOT / "web" / "snes-player.html").exists())

    def test_built_site_has_no_old_player_and_no_cdn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            build_web_showcase(out)
            self.assertFalse((out / "snes-player.html").exists())
            for path in out.rglob("*"):
                if not path.is_file():
                    continue
                blob = path.read_bytes().lower()
                self.assertNotIn(FORBIDDEN.encode(), blob, str(path))
                if path.suffix in (".html", ".js", ".css"):
                    self.assertNotRegex(
                        blob.decode("utf-8", "ignore"), r"https?://cdn\.", str(path)
                    )


class TestSnesCanvasWiring(unittest.TestCase):
    def setUp(self) -> None:
        self.html = (REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.snes_js = (REPO_ROOT / "web" / "snes.js").read_text(encoding="utf-8")
        self.hub_js = (REPO_ROOT / "web" / "showcase.js").read_text(encoding="utf-8")

    def test_snes_stage_is_a_canvas_not_an_iframe(self) -> None:
        self.assertNotIn("<iframe", self.html)
        self.assertRegex(self.html, r'<canvas[^>]*id="snes-canvas"[^>]*width="256"[^>]*height="224"')

    def test_scripts_are_loaded_from_the_local_site(self) -> None:
        for src in ("./vendor/lakesnes.js", "./snes.js", "./showcase.js"):
            self.assertIn(f'src="{src}"', self.html)

    def test_legend_matches_the_key_map(self) -> None:
        legend = re.search(r'<div class="snes-keys">(.*?)</div>', self.html, re.S).group(1)
        for needle in ("Arrows", "<kbd>X</kbd> B", "<kbd>Z</kbd> A", "<kbd>S</kbd> Y",
                       "<kbd>A</kbd> X", "<kbd>Q</kbd>/<kbd>E</kbd>", "Enter", "Shift"):
            self.assertIn(needle, legend)
        self.assertNotIn("<kbd>V</kbd>", legend)
        for code in ("ShiftLeft", "ShiftRight", "Enter", "KeyQ", "KeyE", "KeyX", "KeyZ", "KeyS", "KeyA"):
            self.assertIn(code, self.snes_js)

    def test_player_behaviour_is_present(self) -> None:
        for needle in ("imageSmoothingEnabled", "visibilitychange", "getGamepads",
                       "localStorage", "AudioContext", "_ls_battery_read", "_ls_battery_write"):
            self.assertIn(needle, self.snes_js)
        self.assertIn("pixelated", (REPO_ROOT / "web" / "style.css").read_text(encoding="utf-8"))

    def test_battery_ram_is_keyed_by_slug(self) -> None:
        self.assertRegex(self.snes_js, r"dmk\.sram\.")

    def test_hub_tears_down_players_on_switch(self) -> None:
        self.assertIn("snesPlayer.destroy()", self.hub_js)


@unittest.skipUnless(
    os.environ.get("DMK_BROWSER_TESTS") == "1" and shutil.which("chromium") and shutil.which("node"),
    "set DMK_BROWSER_TESTS=1 with chromium and node installed",
)
class TestHeadlessVerify(unittest.TestCase):
    def test_verify_script_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            res = subprocess.run(
                ["node", str(REPO_ROOT / "tools" / "verify_web_snes.mjs"), "--site", str(site),
                 "--out", str(Path(tmp) / "shots"), "--all"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_hub_switch_regressions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            res = subprocess.run(
                ["node", str(REPO_ROOT / "tests" / "browser" / "hub_regressions.mjs"), "--site", str(site)],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_wiki_headless(self) -> None:
        from tests.test_helpcards import mixed_controls_fixture

        with mixed_controls_fixture(include_shipped=True) as (targets_dir, showcases_dir):
            with tempfile.TemporaryDirectory() as tmp:
                site = Path(tmp) / "site"
                build_web_showcase(site, targets_dir=targets_dir, showcases_dir=showcases_dir)
                res = subprocess.run(
                    ["node", str(REPO_ROOT / "tests" / "browser" / "test_wiki.mjs"),
                     "--site", str(site)],
                    capture_output=True, text=True, timeout=600,
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestSnesPlayerUnit(unittest.TestCase):
    def test_node_unit_tests_pass(self) -> None:
        res = subprocess.run(
            ["node", "--test", str(REPO_ROOT / "tests" / "js" / "snes_player.test.mjs")],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
