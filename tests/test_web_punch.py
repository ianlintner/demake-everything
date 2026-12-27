"""Punch-card core: run its Node tests from Python so CI covers the ES modules.

`python3 -m unittest discover -s tests -v` (the repository's CI command) cannot
discover `tests/js/punch/*.test.mjs`. This wrapper drives `node --test` with an
explicit file list (Node 24+ needs paths, not a directory) and fails the Python
suite when any Node case fails. It also checks the DOM-free layout contract.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
JS_DIR = REPO / "tests" / "js" / "punch"
WEB_PUNCH = REPO / "web" / "punch"


class TestLayout(unittest.TestCase):
    def test_web_punch_is_plain_es_modules(self) -> None:
        self.assertEqual(json.loads((WEB_PUNCH / "package.json").read_text(encoding="utf-8")),
                         {"type": "module"})

    def test_core_is_dom_free(self) -> None:
        # Only the view (room.js) and the page bootstrap (main.js) may touch the DOM.
        for path in WEB_PUNCH.glob("*.js"):
            if path.name in ("room.js", "main.js"):
                continue
            text = path.read_text(encoding="utf-8")
            for banned in ("document.", "window.", "Date.now", "setTimeout", "performance."):
                self.assertNotIn(banned, text, f"{path.name} uses {banned}")

    def test_room_has_a_page_a_stylesheet_and_a_bootstrap(self) -> None:
        for name in ("index.html", "punch.css", "cardrender.js", "room.js", "main.js"):
            self.assertTrue((WEB_PUNCH / name).is_file(), name)
        page = (WEB_PUNCH / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script type="module" src="./main.js">', page)
        self.assertIn('href="./punch.css"', page)
        for banned in ("http://", "https://", "cdn."):
            self.assertNotIn(banned, page, banned)

    def test_room_wires_every_element_it_looks_up(self) -> None:
        # A missing id gives null at createRoom() time and breaks the whole
        # page; check every static lookup against the shipped markup.
        view = (WEB_PUNCH / "room.js").read_text(encoding="utf-8")
        page = (WEB_PUNCH / "index.html").read_text(encoding="utf-8")
        ids = set(re.findall(r"\$\('([^']+)'\)", view))
        self.assertGreater(len(ids), 15)
        for name in sorted(ids):
            self.assertIn(f'id="{name}"', page, name)
        for group in ("action-bar", "keyrow"):
            self.assertIn(group, page)

    def test_sources_cite_the_figures(self) -> None:
        text = (WEB_PUNCH / "SOURCES.md").read_text(encoding="utf-8")
        for figure in ("80", "12", "zone", "corner", "64-character", "1-5", "73-80",
                       "not verified"):
            self.assertIn(figure, text, figure)
        lowered = text.lower()
        for figure in ("029", "fortran", "132"):
            self.assertIn(figure, lowered, figure)


class TestHubLink(unittest.TestCase):
    """The hub links to the room; it never embeds the room in the showcase page."""

    def test_hub_links_the_room_without_embedding_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Import here so the module is usable without dmk.web's dependencies.
            from dmk.web import build_web_showcase
            hub = (REPO / "web" / "index.html").read_text(encoding="utf-8")
            self.assertRegex(hub, r'<a [^>]*id="nav-punch"[^>]*href="\./punch/"')
            self.assertIn("Punch-Card Room", hub)
            self.assertNotRegex(hub, r"<(iframe|embed|object)\b[^>]*punch/")
            site = Path(tmp) / "site"
            build_web_showcase(site)
            built = (site / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="./punch/"', built)
            self.assertTrue((site / "punch" / "index.html").is_file())


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestNodeSuite(unittest.TestCase):
    def test_node_tests_pass(self) -> None:
        files = sorted(str(p) for p in JS_DIR.glob("*.test.mjs"))
        self.assertTrue(files, "no *.test.mjs files found")
        proc = subprocess.run(
            ["node", "--test", "--test-reporter=tap", *files],
            capture_output=True, text=True, timeout=300, check=False, cwd=REPO,
        )
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-3000:])
        self.assertRegex(proc.stdout, r"(?m)^# fail 0$")
        passed = re.search(r"(?m)^# pass (\d+)$", proc.stdout)
        if passed is None:
            self.fail(proc.stdout[-500:])
        self.assertGreater(int(passed.group(1)), 0)


@unittest.skipUnless(os.environ.get("DMK_BROWSER_TESTS") == "1"
                     and (os.environ.get("DMK_CHROMIUM") or shutil.which("chromium"))
                     and shutil.which("node"),
                     "DMK_BROWSER_TESTS=1, chromium (or DMK_CHROMIUM) and node required")
class TestHeadlessVerify(unittest.TestCase):
    def test_built_site_passes_headless_chromium_check(self) -> None:
        from dmk.web import build_web_showcase

        chromium = os.environ.get("DMK_CHROMIUM") or shutil.which("chromium")
        assert chromium, "chromium must be available (DMK_CHROMIUM or PATH)"
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            shots = Path(tmp) / "shots"
            build_web_showcase(site)
            cmd = ["node", str(REPO / "tools" / "verify_web_punch.mjs"),
                   "--site", str(site), "--out", str(shots), "--chromium", chromium]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False, cwd=REPO)
            self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-4000:])
            self.assertIn("verify_web_punch: all checks passed", proc.stdout)
            self.assertTrue((shots / "punch_desktop.png").is_file())

            # Negative controls: the verifier must prove its own matchers bite.
            # Without this, a vacuous threshold would pass silently in any run.
            ctrl = subprocess.run([*cmd, "--self-check"], capture_output=True, text=True,
                                  timeout=480, check=False, cwd=REPO)
            self.assertEqual(ctrl.returncode, 0, (ctrl.stdout + ctrl.stderr)[-4000:])
            self.assertIn("7 mutations, all detected", ctrl.stdout)
            self.assertNotIn("VACUOUS", ctrl.stdout)


if __name__ == "__main__":
    unittest.main()
