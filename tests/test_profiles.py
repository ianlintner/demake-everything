"""Tests for SPEC-V2 section 2: display profiles, palette data and frame checks.

These tests were written before the implementation (red, then green).
"""
from __future__ import annotations

import io
import shutil
import struct
import tempfile
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import yaml

import dmk.cli as cli
import dmk.validator as validator
from dmk.rules.profiles import (ORDINAL_CAPABILITIES, _resolve_palette,
                                effective_platform, frame_colours_legal,
                                selected_profiles, validate_profile)
from dmk.validator import (REPO_ROOT, load_showcase_ir, load_yaml,
                           validate_demake)

FIXTURES = REPO_ROOT / "tests" / "fixtures" / "profiles"
PACK = FIXTURES / "fixture-pc"
SHOWCASE = FIXTURES / "showcase"


def copy_fixtures(root: Path) -> tuple[Path, Path]:
    pack = root / "targets" / "fixture-pc"
    showcase = root / "showcase"
    shutil.copytree(PACK, pack)
    shutil.copytree(SHOWCASE, showcase, ignore=shutil.ignore_patterns("build"))
    return pack, showcase


def write_plan(showcase: Path, mutate) -> None:
    path = showcase / "demake-plan.yaml"
    plan = yaml.safe_load(path.read_text(encoding="utf-8"))
    mutate(plan)
    path.write_text(yaml.safe_dump(plan, sort_keys=False), encoding="utf-8")


def write_platform(pack: Path, mutate) -> None:
    path = pack / "platform.yaml"
    plat = yaml.safe_load(path.read_text(encoding="utf-8"))
    mutate(plat)
    path.write_text(yaml.safe_dump(plat, sort_keys=False), encoding="utf-8")


def png(path: Path, pixels: list[tuple[int, int, int]], width: int, height: int) -> Path:
    """Write a tiny 8-bit RGB PNG with the standard library only."""
    raw = b"".join(b"\x00" + b"".join(bytes(px) for px in pixels[i * width:(i + 1) * width])
                   for i in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    return path


class TestProfileRules(unittest.TestCase):
    def test_default_profile_selection_and_explicit_list(self) -> None:
        plat = load_yaml(PACK / "platform.yaml")
        self.assertEqual(selected_profiles({"profiles": ["fixture-mono"]}, plat), ["fixture-mono"])
        self.assertEqual(selected_profiles({}, plat), ["fixture-colour"])
        with self.assertRaises(ValueError):
            selected_profiles({"profiles": ["fixture-mono", "fixture-mono"]}, plat)
        with self.assertRaises(ValueError):
            selected_profiles({"profiles": ["not-a-profile"]}, plat)

    def test_merge_narrows_capabilities_and_replaces_display_input(self) -> None:
        plat = load_yaml(PACK / "platform.yaml")
        mono = effective_platform(plat, "fixture-mono", platform_path=PACK / "platform.yaml")
        # Field merge keeps the other eleven capabilities, narrows two.
        self.assertEqual(mono["capabilities"]["pointer"], "none")
        self.assertEqual(mono["capabilities"]["high_res_text"], "limited")
        self.assertEqual(mono["capabilities"]["network"], "none")
        self.assertEqual(len(mono["capabilities"]), 12)
        # Whole replace: no pointer device, base keyboard is inherited (not set in profile? it is set).
        self.assertNotIn("pointer", mono["input"])
        self.assertEqual(mono["display"]["ui_paradigm"], "text_grid")
        self.assertEqual(mono["display"]["columns"], 80)
        # emulator/timing/build_env field merges.
        self.assertEqual(mono["emulator"]["adapter"], "fixture")
        self.assertEqual(mono["emulator"]["machine"], "mono")
        self.assertEqual(mono["timing"]["boot_seconds"], 20)
        self.assertEqual(mono["build_env"], {"DMK_VIDEO": "mono"})
        self.assertEqual(mono["profile"], "fixture-mono")

    def test_illegal_widening_is_rejected(self) -> None:
        plat = load_yaml(PACK / "platform.yaml")
        base = plat["capabilities"]
        errs = validate_profile(
            {"id": "x", "pack": "fixture-pc", "capabilities": {"network": "lan"}}, plat, base)
        self.assertTrue(any("network" in e for e in errs), errs)  # nominal widening is illegal
        # Narrowing to 'none' is legal; widening from base 'none' to mouse is not.
        errs = validate_profile(
            {"id": "x", "pack": "fixture-pc", "capabilities": {"pointer": "none"}},
            plat, {**base, "pointer": "mouse"},
        )
        self.assertEqual(errs, [], errs)
        errs = validate_profile(
            {"id": "x", "pack": "fixture-pc", "capabilities": {"pointer": "mouse"}},
            plat, {**base, "pointer": "none"},
        )
        self.assertTrue(any("pointer" in e for e in errs), errs)
        errs = validate_profile(
            {"id": "x", "pack": "fixture-pc", "capabilities": {"keyboard_full": "full"}},
            plat, {**base, "keyboard_full": "limited"},
        )
        self.assertTrue(any("keyboard_full" in e for e in errs), errs)
        errs = validate_profile({"id": "x", "pack": "fixture-pc", "capabilities": {"new_cap": "x"}}, plat, base)
        self.assertTrue(any("new_cap" in e for e in errs), errs)
        # Unknown keys outside the merge table are errors.
        errs = validate_profile({"id": "x", "pack": "fixture-pc", "hardware": {"ram_kb": 1}}, plat, base)
        self.assertTrue(any("hardware" in e for e in errs), errs)
        errs = validate_profile({"id": "x", "pack": "other", "display": {}}, plat, base)
        self.assertTrue(any("pack" in e for e in errs), errs)
        errs = validate_profile({"id": "x", "pack": "fixture-pc", "input": {"pointer": {"device": "lightpen", "buttons": []}}}, plat, base)
        self.assertTrue(any("input" in e for e in errs), errs)  # changes the device
        self.assertEqual(ORDINAL_CAPABILITIES,
                         {"keyboard_full", "high_res_text", "gpu_3d", "audio_voice", "multitasking"})

    def test_profile_schema_and_pack_without_base_display(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack, showcase = copy_fixtures(Path(tmp))
            write_platform(pack, lambda p: p.pop("display"))
            write_plan(showcase, lambda p: (
                p["controls"].pop(0),
                p["dispositions"][0].update(action="drop", rationale="Mono has no pointer."),
                p.update(profiles=["fixture-mono", "fixture-colour"]),
            ))
            res = validate_demake(showcase, targets_dir=Path(tmp) / "targets")
            self.assertTrue(res.ok, res.errors)
            # A profile with an unknown top-level key fails schema validation.
            profile = pack / "profiles" / "fixture-colour.yaml"
            doc = yaml.safe_load(profile.read_text(encoding="utf-8"))
            doc["hardware"] = {"ram_kb": 1}
            profile.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
            res = validate_demake(showcase, targets_dir=Path(tmp) / "targets")
            self.assertFalse(res.ok)
            self.assertTrue(any("hardware" in e for e in res.errors), res.errors)

    def test_generate_palette_expands_levels(self) -> None:
        palette = _resolve_palette({"source": "nominal", "max_on_screen": 64,
                                    "generate": {"levels": ["00", "FF"]}})
        self.assertEqual(len(palette["colors"]), 8)
        self.assertIn("#FF00FF", palette["colors"])

    def test_plan_profile_names_are_listed_and_paths_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, showcase = copy_fixtures(Path(tmp))
            write_plan(showcase, lambda p: p["artifacts"][0].update(path="build/same.com"))
            res = validate_demake(showcase, targets_dir=Path(tmp) / "targets")
            self.assertFalse(res.ok)
            self.assertTrue(any("{profile}" in e for e in res.errors), res.errors)

    def test_plan_legal_on_one_profile_illegal_on_other(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, showcase = copy_fixtures(root)
            targets = root / "targets"
            old_v, old_c = validator.TARGETS_DIR, cli.TARGETS_DIR
            try:
                validator.TARGETS_DIR = cli.TARGETS_DIR = targets
                # Pointer control is legal on fixture-colour, illegal on fixture-mono.
                out = io.StringIO()
                with redirect_stdout(out):
                    code = cli.main(["check", str(showcase)])
                self.assertEqual(code, 1, out.getvalue())
                self.assertIn("[fixture-mono] controls[0].pointer", out.getvalue())
                self.assertIn("has no pointer", out.getvalue())
                # Keep the pointer but select only the colour profile: accepted.
                write_plan(showcase, lambda p: p.update(profiles=["fixture-colour"]))
                out = io.StringIO()
                with redirect_stdout(out):
                    code = cli.main(["check", str(showcase)])
                self.assertEqual(code, 0, out.getvalue())
                self.assertIn("fixture-colour", out.getvalue())
            finally:
                validator.TARGETS_DIR, cli.TARGETS_DIR = old_v, old_c

    def test_capability_keeps_fail_on_narrowed_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, showcase = copy_fixtures(root)
            write_plan(showcase, lambda p: (
                p["dispositions"][0].update(action="drop", rationale="Mono has no pointer."),
                p["controls"].pop(0),
                p.update(profiles=["fixture-mono"]),
            ))
            # keyboard_full is narrowed to limited, still not 'none', so keep is fine.
            res = validate_demake(showcase, targets_dir=root / "targets")
            self.assertTrue(res.ok, res.errors)
            write_platform(root / "targets" / "fixture-pc", lambda p: p["profiles"].append("stray"))
            res = validate_demake(showcase, targets_dir=root / "targets")
            self.assertFalse(res.ok)
            self.assertTrue(any("stray" in e for e in res.errors), res.errors)

    def test_targets_lists_profiles_under_their_pack(self) -> None:
        old_v, old_c = validator.TARGETS_DIR, cli.TARGETS_DIR
        try:
            validator.TARGETS_DIR = cli.TARGETS_DIR = PACK.parent
            out = io.StringIO()
            with redirect_stdout(out):
                code = cli.main(["targets", "--all"])
            self.assertEqual(code, 0)
            text = out.getvalue()
            lines = text.splitlines()
            idx = next(i for i, line in enumerate(lines) if line.startswith("fixture-pc"))
            listed = [line.strip().split()[0] for line in lines[idx + 1:idx + 3]]
            self.assertEqual(listed, ["fixture-mono", "fixture-colour"])
        finally:
            validator.TARGETS_DIR, cli.TARGETS_DIR = old_v, old_c

    def test_profile_only_showcase_unaffected(self) -> None:
        for name in ("agent-chat-gb", "blockcraft-gb", "blockcraft-snes"):
            with self.subTest(showcase=name):
                res = validate_demake(REPO_ROOT / "showcases" / name)
                self.assertTrue(res.ok, res.errors)
                self.assertNotIn("profiles", res.summary)

    def test_build_profile_selects_one_and_expands_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, showcase = copy_fixtures(root)
            write_plan(showcase, lambda p: (
                p.update(profiles=["fixture-mono"]),
                p["controls"].pop(0),
                p["dispositions"][0].update(action="drop", rationale="Mono has no pointer."),
            ))
            old_v, old_c = validator.TARGETS_DIR, cli.TARGETS_DIR
            try:
                validator.TARGETS_DIR = cli.TARGETS_DIR = root / "targets"
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    code = cli.main(["build", "--profile", "fixture-colour", str(showcase)])
                self.assertEqual(code, 1, out.getvalue() + err.getvalue())
                self.assertIn("does not select", err.getvalue())
                out = io.StringIO()
                with redirect_stdout(out):
                    code = cli.main(["build", "--profile", "fixture-mono", str(showcase)])
                self.assertEqual(code, 0, out.getvalue())
                self.assertIn("DMK_PROFILE=fixture-mono", out.getvalue())
                self.assertTrue((showcase / "build" / "fixture-fixture-mono.com").is_file())
                self.assertFalse((showcase / "build" / "fixture-fixture-colour.com").exists())
            finally:
                validator.TARGETS_DIR, cli.TARGETS_DIR = old_v, old_c

    def test_build_all_profiles_when_no_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, showcase = copy_fixtures(root)
            # Make the plan legal on both profiles.
            write_plan(showcase, lambda p: (
                p["controls"].pop(0),
                p["dispositions"].pop(0),
                p["source_id"] == p["source_id"],
            ))
            # Source still has the dropped feature: mark it dropped instead.
            plan_path = showcase / "demake-plan.yaml"
            plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            plan["dispositions"].append({
                "feature_id": "pointer_move", "action": "drop",
                "rationale": "Mono profile has no pointer.",
            })
            plan_path.write_text(yaml.safe_dump(plan, sort_keys=False), encoding="utf-8")
            old_v, old_c = validator.TARGETS_DIR, cli.TARGETS_DIR
            try:
                validator.TARGETS_DIR = cli.TARGETS_DIR = root / "targets"
                out = io.StringIO()
                with redirect_stdout(out):
                    code = cli.main(["build", str(showcase)])
                self.assertEqual(code, 0, out.getvalue())
                self.assertIn("fixture-mono", out.getvalue())
                self.assertIn("fixture-colour", out.getvalue())
            finally:
                validator.TARGETS_DIR, cli.TARGETS_DIR = old_v, old_c

    def test_readers_default_to_one_effective_platform(self) -> None:
        source, plan, platform = load_showcase_ir(SHOWCASE, targets_dir=PACK.parent)
        self.assertEqual(platform["profile"], "fixture-colour")
        self.assertEqual(len(plan["profiles"]), 2)


class TestFrameColours(unittest.TestCase):
    def test_palette_legalities_on_tiny_pngs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            palette = {"source": "measured", "colors": ["#000000", "#FFFFFF"],
                       "max_on_screen": 2, "tolerance": 0}
            good = png(root / "good.png", [(0, 0, 0), (255, 255, 255)], 2, 1)
            ok, reasons = frame_colours_legal(good, palette)
            self.assertTrue(ok, reasons)
            bad = png(root / "bad.png", [(0, 0, 0), (1, 2, 3)], 2, 1)
            ok, reasons = frame_colours_legal(bad, palette)
            self.assertFalse(ok)
            self.assertTrue(any("tolerance" in r or "colour" in r for r in reasons), reasons)
            too_many = png(root / "many.png", [(0, 0, 0), (255, 255, 255), (0, 0, 0)], 3, 1)
            ok, reasons = frame_colours_legal(too_many, {**palette, "max_on_screen": 2})
            self.assertTrue(ok, reasons)  # two distinct colours
            four = png(root / "four.png", [(0, 0, 0), (255, 255, 255),
                                           (255, 0, 0), (0, 255, 0)], 2, 2)
            wide = {**palette, "colors": ["#000000", "#FFFFFF", "#FF0000", "#00FF00"],
                    "max_on_screen": 3}
            _, reasons = frame_colours_legal(four, wide)
            self.assertTrue(any("max_on_screen" in r for r in reasons), reasons)
            # Tolerance rounds each pixel to the nearest palette entry.
            ok, reasons = frame_colours_legal(bad, {**palette, "tolerance": 8})
            self.assertTrue(ok, reasons)

    def test_sets_and_active_area(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            palette = {
                "source": "measured", "max_on_screen": 4,
                "colors": ["#000000", "#00AA00", "#AA0000", "#AA5500", "#FFFFFF"],
                "sets": [
                    {"name": "green", "colors": ["#00AA00"]},
                    {"name": "red", "colors": ["#AA0000"]},
                ],
                "free": 1,
                "active_area": {"x": 0, "y": 0, "w": 1, "h": 1},
            }
            # Border pixel is illegal but outside active_area; inside is a free colour.
            frame = png(root / "crop.png", [(0, 0, 0), (1, 2, 3)], 2, 1)
            ok, reasons = frame_colours_legal(frame, palette)
            self.assertTrue(ok, reasons)
            # One green pixel inside the crop fits the green set with no free colour used.
            green_frame = png(root / "green.png", [(0, 170, 0), (1, 2, 3)], 2, 1)
            ok, reasons = frame_colours_legal(green_frame, palette)
            self.assertTrue(ok, reasons)
            # Green + red are from different sets: one is free, the second is not.
            both = png(root / "both.png", [(0, 170, 0), (170, 0, 0), (0, 0, 0)], 3, 1)
            palette3 = {**palette, "active_area": {"x": 0, "y": 0, "w": 3, "h": 1}}
            ok, reasons = frame_colours_legal(both, palette3)
            self.assertFalse(ok)
            self.assertTrue(any("set" in r for r in reasons), reasons)
            # Green + one free background fits: one set colour plus one free colour.
            green_bg = png(root / "greenbg.png", [(0, 170, 0), (0, 0, 0)], 2, 1)
            palette4 = {**palette, "active_area": {"x": 0, "y": 0, "w": 2, "h": 1}}
            ok, reasons = frame_colours_legal(green_bg, palette4)
            self.assertTrue(ok, reasons)


if __name__ == "__main__":
    unittest.main()
