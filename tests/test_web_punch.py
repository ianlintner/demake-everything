"""Punch-card core: run its Node tests from Python so CI covers the ES modules.

`python3 -m unittest discover -s tests -v` (the repository's CI command) cannot
discover `tests/js/punch/*.test.mjs`. This wrapper drives `node --test` with an
explicit file list (Node 24+ needs paths, not a directory) and fails the Python
suite when any Node case fails. It also checks the DOM-free layout contract.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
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


if __name__ == "__main__":
    unittest.main()
