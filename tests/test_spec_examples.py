"""Keep the examples in docs/SPEC-V2.md from rotting: every fenced yaml and json block must parse."""
from __future__ import annotations

import json
import unittest

import yaml

from tests.spec_examples import SPEC, example_83, example_documents, fenced_blocks


class TestSpecExamples(unittest.TestCase):
    def setUp(self) -> None:
        self.text = SPEC.read_text(encoding="utf-8")
        self.blocks = fenced_blocks(self.text)

    def test_spec_has_sections_1_to_9(self) -> None:
        for n in range(1, 10):
            self.assertRegex(self.text, rf"(?m)^## {n}\. ", f"section {n} missing from {SPEC.name}")

    def test_every_yaml_block_parses(self) -> None:
        yaml_blocks = [b for b in self.blocks if b[0] in ("yaml", "yml")]
        self.assertGreaterEqual(len(yaml_blocks), 3, "expected worked YAML examples in the spec")
        for _, line, body in yaml_blocks:
            with self.subTest(line=line):
                try:
                    docs = list(yaml.safe_load_all(body))
                except yaml.YAMLError as exc:
                    self.fail(f"{SPEC.name}:{line}: yaml block does not parse: {exc}")
                self.assertTrue(any(d is not None for d in docs), f"{SPEC.name}:{line}: empty yaml block")

    def test_every_json_block_parses(self) -> None:
        json_blocks = [b for b in self.blocks if b[0] == "json"]
        self.assertGreaterEqual(len(json_blocks), 3, "expected JSON Schema fragments in the spec")
        for _, line, body in json_blocks:
            with self.subTest(line=line):
                try:
                    json.loads(body)
                except json.JSONDecodeError as exc:
                    self.fail(f"{SPEC.name}:{line}: json block does not parse: {exc}")

    def test_extractor_finds_a_broken_block(self) -> None:
        bad = "intro\n```yaml\nkey: [unclosed\n```\n"
        blocks = fenced_blocks(bad)
        self.assertEqual([(lang, line) for lang, line, _ in blocks], [("yaml", 2)])
        with self.assertRaises(yaml.YAMLError):
            list(yaml.safe_load_all(blocks[0][2]))

    def test_helper_reads_section_83_documents(self) -> None:
        platform, plan = example_83(self.text)
        self.assertEqual(platform["display"]["ui_paradigm"], "line_printer")
        self.assertEqual(platform["display"]["columns"], 72)
        self.assertEqual(platform["display"]["charset"], "ascii-upper")
        self.assertEqual(plan["id"], "agent-chat-tty")
        self.assertEqual(plan["artifacts"][0]["budget"]["max_columns"], 72)
        self.assertEqual(len(example_documents("8.3", self.text)), 2)


if __name__ == "__main__":
    unittest.main()
