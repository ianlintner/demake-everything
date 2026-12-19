"""Teleprinter device core: run its Node tests, and check the golden transcripts with the real verifier."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from dmk.verifiers import get_verifier
from tests.spec_examples import example_83

REPO = Path(__file__).resolve().parent.parent
JS_DIR = REPO / "tests" / "js" / "tty"
FIXTURES = REPO / "tests" / "fixtures" / "tty"
WEB_TTY = REPO / "web" / "tty"


class TestGoldenTranscripts(unittest.TestCase):
    """Every expected transcript passes `transcript_text` with the limits of the spec 8.3 example."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.platform, plan = example_83()
        cls.limits = next(a for a in cls.platform["artifacts"] if a["kind"] == "transcript")["limits"]
        cls.plan_budget = plan["artifacts"][0]["budget"]

    def test_fixture_set_is_complete(self) -> None:
        names = sorted(p.stem for p in FIXTURES.glob("*.in"))
        self.assertGreaterEqual(len(names), 3)
        for name in names:
            for ext in (".txt", ".json"):
                self.assertTrue((FIXTURES / f"{name}{ext}").is_file(), f"{name}{ext}")

    def test_limits_are_the_spec_ones(self) -> None:
        self.assertEqual(self.limits["max_columns"], 72)
        self.assertEqual(self.limits["charset"], "ascii-upper")

    def test_every_transcript_passes_the_verifier(self) -> None:
        verifier = get_verifier("transcript_text")
        transcripts = sorted(FIXTURES.glob("*.txt"))
        self.assertGreaterEqual(len(transcripts), 3)
        for path in transcripts:
            for label, budget in (("platform limits", self.limits), ("plan budget", self.plan_budget)):
                with self.subTest(fixture=path.name, budget=label):
                    result = verifier.verify(path, budget, self.platform)
                    self.assertEqual(result.errors, [])

    def test_a_longer_line_would_fail(self) -> None:
        """The check has teeth: 73 characters in one pass is rejected under the same limits."""
        import tempfile

        verifier = get_verifier("transcript_text")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "long.txt"
            path.write_bytes(b"A" * 73 + b"\n")
            result = verifier.verify(path, self.limits, self.platform)
        self.assertTrue(any("max_columns" in e for e in result.errors), result.errors)

    def test_fixtures_include_overstrike_and_pile_up(self) -> None:
        texts = [p.read_bytes() for p in FIXTURES.glob("*.txt")]
        self.assertTrue(any(b"\r" in t for t in texts))
        self.assertTrue(any(b"\r" + b" " * 71 in t for t in texts))


class TestLayout(unittest.TestCase):
    def test_web_tty_is_plain_es_modules(self) -> None:
        self.assertEqual(json.loads((WEB_TTY / "package.json").read_text(encoding="utf-8")),
                         {"type": "module"})

    def test_core_is_dom_free(self) -> None:
        # Everything except the view (room.js) and the page bootstrap (main.js, which owns the clock).
        for path in WEB_TTY.glob("*.js"):
            if path.name in ("room.js", "main.js"):
                continue
            text = path.read_text(encoding="utf-8")
            for banned in ("document.", "window.", "Date.now", "setTimeout", "performance."):
                self.assertNotIn(banned, text, f"{path.name} uses {banned}")

    def test_sources_cite_the_figures(self) -> None:
        text = (WEB_TTY / "SOURCES.md").read_text(encoding="utf-8")
        for figure in ("columns", "rate", "character set", "bell", "tape"):
            self.assertIn(figure, text.lower())


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestNodeSuite(unittest.TestCase):
    def test_node_tests_pass(self) -> None:
        # Explicit file list: Node 24+ treats a directory argument as a module path.
        files = sorted(str(p) for p in JS_DIR.glob("*.test.mjs"))
        self.assertTrue(files, "no *.test.mjs files found")
        proc = subprocess.run(
            ["node", "--test", "--test-reporter=tap", *files],
            capture_output=True, text=True, timeout=300, check=False, cwd=REPO,
        )
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-2000:])
        self.assertRegex(proc.stdout, r"(?m)^# fail 0$")
        passed = re.search(r"(?m)^# pass (\d+)$", proc.stdout)
        self.assertIsNotNone(passed, proc.stdout[-500:])
        self.assertGreater(int(passed.group(1)), 0)


if __name__ == "__main__":
    unittest.main()
