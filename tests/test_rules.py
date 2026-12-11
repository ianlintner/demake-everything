"""Tests for the pure v2 rule helpers (key ranges, chords, timing derivation)."""
from __future__ import annotations

import unittest

from dmk.rules.artifacts import validate_artifacts
from dmk.rules.input import expand_key, expanded_keys, parse_chord, validate_controls
from dmk.rules.timing import effective_cps, validate_timing


class TestRules(unittest.TestCase):
    def test_key_range_expansion(self) -> None:
        self.assertEqual(expand_key("A..C"), ["A", "B", "C"])
        self.assertEqual(expand_key("F1..F3"), ["F1", "F2", "F3"])
        # SPEC-V2 examples include ranges that cross a digit-count boundary.
        self.assertEqual(expand_key("F1..F10"), [f"F{n}" for n in range(1, 11)])
        self.assertEqual(expand_key("KP_0..KP_10"), [f"KP_{n}" for n in range(0, 11)])
        self.assertEqual(expand_key("A..A"), ["A"])
        self.assertEqual(expanded_keys(["KP_0..KP_2", "RETURN"]),
                         {"KP_0", "KP_1", "KP_2", "RETURN"})
        for bad in ("9..1", "Z..A", "F10..F1"):
            with self.subTest(range=bad):
                with self.assertRaises(ValueError):
                    expand_key(bad)

    def test_chord_grammar_plus_binds_tighter(self) -> None:
        self.assertEqual(parse_chord("CTRL+C/CTRL+X"), [["CTRL", "C"], ["CTRL", "X"]])
        self.assertEqual(parse_chord("UP/DOWN"), [["UP"], ["DOWN"]])

    def test_keyboard_control_with_alias(self) -> None:
        platform = {
            "id": "dos", "capabilities": {"keyboard_full": "full", "pointer": "none"},
            "input": {"keyboard": {"layout": "pc-83", "keys": ["A..Z", "CTRL", "RETURN"],
                                   "aliases": {"ENTER": "RETURN"}}, "buttons": ["A"]},
            "display": {"charset": "cp437"},
        }
        self.assertEqual(validate_controls([{"key": "CTRL+ENTER", "action": "run"}], platform), [])
        errors = validate_controls([{"key": "CTRL+F11", "action": "run"}], platform)
        self.assertEqual(errors, ["controls[0].key: 'F11' is not a key on layout pc-83"])

    def test_bad_key_range_is_reported(self) -> None:
        platform = {
            "id": "dos", "name": "DOS", "capabilities": {"keyboard_full": "full", "pointer": "none"},
            "input": {"keyboard": {"layout": "pc-83", "keys": ["9..1"]}, "buttons": ["A"]},
            "display": {"charset": "cp437"},
        }
        self.assertEqual(
            validate_controls([{"key": "A", "action": "run"}], platform)[0],
            "input.keyboard.keys: descending key range '9..1'",
        )

    def test_pointer_move_and_text_rules(self) -> None:
        platform = {
            "id": "dos", "capabilities": {"keyboard_full": "full", "pointer": "mouse"},
            "input": {"keyboard": {"layout": "pc-83", "keys": ["A..Z"]},
                      "pointer": {"device": "mouse", "buttons": ["LEFT"]}},
            "display": {"charset": "cp437"},
        }
        self.assertEqual(validate_controls(
            [{"pointer": "MOVE", "action": "move"}, {"pointer": "LEFT", "action": "click"},
             {"text": "line", "action": "type"}], platform), [])
        self.assertTrue(validate_controls([{"pointer": "RIGHT", "action": "click"}], platform))

    def test_timing_derivation(self) -> None:
        self.assertEqual(effective_cps({"baud": 110, "bits_per_char": 11}), (10.0, []))
        cps, errors = effective_cps({"baud": 110, "bits_per_char": 11, "chars_per_second": 12})
        self.assertEqual(cps, 12)
        self.assertTrue(any("chars_per_second" in e for e in errors))
        self.assertTrue(validate_timing(
            {"display": {"ui_paradigm": "line_printer"}}, {}
        ))

    def test_boot_budget_is_at_most_platform_boot_seconds(self) -> None:
        # SPEC-V2 section 4: max_boot_seconds must be at most platform boot_seconds.
        platform = {"timing": {"boot_seconds": 20}}
        self.assertEqual(validate_timing(platform, {"timing_budget": {"max_boot_seconds": 10}}), [])
        self.assertEqual(validate_timing(platform, {"timing_budget": {"max_boot_seconds": 20}}), [])
        self.assertEqual(
            validate_timing(platform, {"timing_budget": {"max_boot_seconds": 30}}),
            ["timing_budget.max_boot_seconds: 30 exceeds platform boot_seconds (20)"],
        )

    def test_budget_measurability_and_media(self) -> None:
        platform = [{"kind": "disk_image", "format": "img-360k", "ext": ".img",
                     "verifier": "size_only", "limits": {"max_kb": 360, "media": "5.25in 360K"}}]
        errors = validate_artifacts(
            [{"kind": "disk_image", "format": "img-360k", "path": "x.img",
              "budget": {"max_files": 10}}], platform, {}
        )
        self.assertTrue(any("max_files" in e and "cannot measure" in e for e in errors))
        errors = validate_artifacts(
            [{"kind": "disk_image", "format": "img-360k", "path": "x.img",
              "budget": {"media": "3.5in 720K"}}], platform, {}
        )
        self.assertTrue(any("media" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
