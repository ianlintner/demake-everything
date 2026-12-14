"""Tests for the verifier registry and 1.0 -> 2.0 migration (SPEC-V2 sections 3 and 7)."""
from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import yaml

from dmk.cli import main

from dmk.migrate import upgrade
from dmk.validator import REPO_ROOT, load_yaml
from dmk.verifiers import REGISTRY, VerifyResult, get_verifier

FIXTURES = REPO_ROOT / "tests" / "fixtures" / "v1"


class TestVerifiers(unittest.TestCase):
    def test_registry_has_spec_verifiers(self) -> None:
        for vid in ("gb_dmg", "snes_lorom", "size_only", "transcript_text", "paper_tape_bytes"):
            with self.subTest(verifier=vid):
                v = get_verifier(vid)
                self.assertEqual(v.id, vid)
                self.assertIsInstance(v.verify(Path("/does/not/exist"), {}, {}), VerifyResult)
        with self.assertRaises(ValueError):
            get_verifier("unknown_verifier")

    def test_size_only_and_transcript_measures(self) -> None:
        self.assertEqual(get_verifier("size_only").measures, frozenset({"max_kb"}))
        self.assertEqual(
            get_verifier("transcript_text").measures,
            frozenset({"max_lines", "max_columns", "max_seconds", "charset"}),
        )
        self.assertEqual(get_verifier("paper_tape_bytes").measures, frozenset({"max_bytes"}))

    def test_size_only_and_tape_verifiers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.bin"
            path.write_bytes(b"x" * 1024)
            self.assertEqual(get_verifier("size_only").verify(path, {"max_kb": 2}, {}).errors, [])
            self.assertTrue(get_verifier("size_only").verify(path, {"max_kb": 0.5}, {}).errors)
            tape = Path(tmp) / "x.tape"
            tape.write_bytes(b"y" * 100)
            self.assertEqual(get_verifier("paper_tape_bytes").verify(tape, {"max_bytes": 100}, {}).errors, [])

    def test_transcript_verifier_counts_lines_columns_charset_and_seconds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.txt"
            path.write_text("HELLO\nWORLD\n", encoding="utf-8")
            v = get_verifier("transcript_text")
            budget = {"max_lines": 2, "max_columns": 5, "charset": "ascii-upper", "max_seconds": 2}
            self.assertEqual(v.verify(path, budget, {"timing": {"chars_per_second": 10}}).errors, [])
            too_slow = v.verify(path, {**budget, "max_seconds": 0.5}, {"timing": {"chars_per_second": 10}})
            self.assertTrue(any("max_seconds" in e for e in too_slow.errors))
            bad_charset = v.verify(
                path, {**budget, "charset": "ascii"},
                {"timing": {"chars_per_second": 10}, "display": {"charset": "ascii-upper"}},
            )
            self.assertTrue(any("charset" in e for e in bad_charset.errors))


def without_pins(doc: dict) -> dict:
    """Migration cannot know a real release pin; ticket 4 adds it by hand."""
    result = dict(doc)
    if "toolchain" in result:
        result["toolchain"] = {
            k: v for k, v in result["toolchain"].items()
            if k not in {"version", "home_env", "probe", "source", "container"}
        }
    return result


class TestMigration(unittest.TestCase):
    def test_upgrade_matches_committed_v2_files(self) -> None:
        pairs = [
            ("gameboy-platform.yaml", REPO_ROOT / "targets" / "gameboy" / "platform.yaml"),
            ("snes-platform.yaml", REPO_ROOT / "targets" / "snes" / "platform.yaml"),
            ("agent-chat-plan.yaml", REPO_ROOT / "showcases" / "agent-chat-gb" / "demake-plan.yaml"),
            ("blockcraft-gb-plan.yaml", REPO_ROOT / "showcases" / "blockcraft-gb" / "demake-plan.yaml"),
            ("blockcraft-snes-plan.yaml", REPO_ROOT / "showcases" / "blockcraft-snes" / "demake-plan.yaml"),
            ("agent-chat-source.yaml", REPO_ROOT / "showcases" / "agent-chat-gb" / "source-spec.yaml"),
            ("blockcraft-gb-source.yaml", REPO_ROOT / "showcases" / "blockcraft-gb" / "source-spec.yaml"),
            ("blockcraft-snes-source.yaml", REPO_ROOT / "showcases" / "blockcraft-snes" / "source-spec.yaml"),
        ]
        for name, v2_path in pairs:
            with self.subTest(fixture=name):
                self.assertEqual(upgrade(load_yaml(FIXTURES / name)),
                                 without_pins(load_yaml(v2_path)))

    def test_upgrade_is_pure_and_refuses_v2_input(self) -> None:
        v1 = load_yaml(FIXTURES / "gameboy-platform.yaml")
        self.assertEqual(upgrade(v1), upgrade(v1))
        self.assertEqual(v1["schema_version"], "1.0")
        with self.assertRaises(ValueError):
            upgrade(load_yaml(REPO_ROOT / "targets" / "gameboy" / "platform.yaml"))

    def test_upgrade_maps_input_aliases_and_v1_booleans(self) -> None:
        v1 = {
            "schema_version": "1.0", "id": "gameboy", "name": "DOS", "era": "1981",
            "hardware": {"cpu": "8088", "ram_kb": 640, "max_rom_kb": 32},
            "display": {"width": 80, "height": 25, "max_colors": 16, "ui_paradigm": "tui",
                        "charset": "cp437", "columns": 80, "rows": 25},
            "input": {"buttons": ["A"], "keyboard": True, "pointer": True},
            "capabilities": {}, "toolchain": {"name": "watcom", "build_script": "build.sh",
                                               "artifact_ext": ".com"},
            "emulator": {"adapter": "dosbox_x", "core": "DOSBox-X"},
        }
        out = upgrade(v1)
        self.assertEqual(out["display"]["ui_paradigm"], "text_grid")
        # The 1.0 booleans become inline 2.0 device objects: a declared device
        # must survive migration so its capability stays legal.
        self.assertEqual(out["input"]["keyboard"]["layout"], "legacy")
        self.assertEqual(out["input"]["pointer"]["device"], "mouse")
        self.assertEqual(out["capabilities"]["pointer"], "mouse")
        self.assertEqual(out["capabilities"]["keyboard_full"], "full")
        self.assertEqual(out["artifacts"][0]["format"], "gb-dmg")

    def test_upgrade_refuses_unknown_target(self) -> None:
        v1 = load_yaml(FIXTURES / "agent-chat-plan.yaml")
        v1["target_id"] = "unknown-console"
        with self.assertRaisesRegex(ValueError, "unknown target 'unknown-console'"):
            upgrade(v1)
        v1_platform = load_yaml(FIXTURES / "gameboy-platform.yaml")
        v1_platform["id"] = "unknown-console"
        with self.assertRaisesRegex(ValueError, "unknown target 'unknown-console'"):
            upgrade(v1_platform)

    def test_migrate_cli_prints_upgrade(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["migrate", str(FIXTURES / "gameboy-platform.yaml")])
        self.assertEqual(code, 0)
        self.assertEqual(yaml.safe_load(out.getvalue()),
                         without_pins(load_yaml(REPO_ROOT / "targets" / "gameboy" / "platform.yaml")))

    def test_fixture_yaml_files_exist(self) -> None:
        self.assertEqual(sorted(p.name for p in FIXTURES.glob("*.yaml")), [
            "agent-chat-plan.yaml", "agent-chat-source.yaml", "blockcraft-gb-plan.yaml",
            "blockcraft-gb-source.yaml", "blockcraft-snes-plan.yaml", "blockcraft-snes-source.yaml",
            "gameboy-platform.yaml", "snes-platform.yaml",
        ])


if __name__ == "__main__":
    unittest.main()
