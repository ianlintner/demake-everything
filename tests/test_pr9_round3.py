"""Regression tests for review round 3 findings on PR #9 (SPEC-V2 section 2)."""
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
import dmk.validator as val
from dmk.rules.artifacts import merged_budget, validate_artifacts
from dmk.rules.profiles import frame_colours_legal
from tests.test_profiles_review import copy_fixtures, legal_both, set_plan


class TestReviewRound3(unittest.TestCase):
    def test_under_budget_transcript_with_session_limit_builds(self) -> None:
        """A short transcript under both limits must build (not 'cannot measure it')."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = root / "targets" / "fixture-pc"
            _, showcase = copy_fixtures(root)
            plat_path = pack / "platform.yaml"
            plat = yaml.safe_load(plat_path.read_text(encoding="utf-8"))
            plat.pop("profiles")
            plat.pop("default_profile")
            plat["display"] = {"ui_paradigm": "text_grid", "columns": 80, "rows": 25,
                               "charset": "cp437"}
            plat["artifacts"] = [{"kind": "transcript", "format": "tty-text", "ext": ".txt",
                                  "verifier": "transcript_text", "limits": {"max_seconds": 60}}]
            plat["timing"]["chars_per_second"] = 10
            (pack / "profiles").rename(pack / "profiles.disabled")
            plat_path.write_text(yaml.safe_dump(plat, sort_keys=False), encoding="utf-8")
            (pack / "build.sh").write_text(
                "#!/usr/bin/env bash\nprintf 'HELLO' > \"$2\"\n")
            set_plan(showcase, lambda p: (
                p.pop("profiles"),
                p["artifacts"].clear(),
                p["artifacts"].append({"kind": "transcript", "format": "tty-text",
                                       "path": "build/out.txt", "budget": {"max_seconds": 60}}),
                p.update(timing_budget={"max_session_seconds": 60}),
            ))
            res = val.validate_demake(showcase, targets_dir=root / "targets")
            self.assertTrue(res.ok, res.errors)
            out = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(["build", "--targets-dir", str(root / "targets"), str(showcase)])
            self.assertEqual(code, 0, out.getvalue() + err.getvalue())
            self.assertIn("BUILD OK", out.getvalue())

    def test_check_does_not_treat_plan_session_limit_as_artifact_measure(self) -> None:
        errors = validate_artifacts(
            [{"kind": "transcript", "format": "tty-text", "budget": {"max_seconds": 60}}],
            [{"kind": "transcript", "format": "tty-text",
              "verifier": "transcript_text", "limits": {"max_seconds": 60}}],
            {"ui_paradigm": "line_printer"},
            plan={"timing_budget": {"max_session_seconds": 60}},
        )
        self.assertFalse(errors, errors)
        self.assertEqual(merged_budget(
            {"verifier": "transcript_text", "limits": {}}, {},
            {"timing_budget": {"max_session_seconds": 7}}
        )["max_session_seconds"], 7)

    def test_build_env_cannot_override_selected_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack, showcase = copy_fixtures(root)
            plat_path = pack / "platform.yaml"
            plat = yaml.safe_load(plat_path.read_text(encoding="utf-8"))
            plat["build_env"] = {"DMK_PROFILE": "fixture-mono"}
            plat_path.write_text(yaml.safe_dump(plat, sort_keys=False), encoding="utf-8")
            (pack / "build.sh").write_text(
                '#!/usr/bin/env bash\nprintf "profile=%s\\n" "${DMK_PROFILE:-}"\n: > "$2"\n')
            res = val.validate_demake(showcase, targets_dir=root / "targets",
                                      profile_id="fixture-colour")
            self.assertFalse(res.ok)
            self.assertTrue(any("DMK_PROFILE" in e for e in res.errors), res.errors)
            out = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(["build", "--targets-dir", str(root / "targets"),
                                 "--profile", "fixture-colour", str(showcase)])
            self.assertEqual(code, 1, out.getvalue() + err.getvalue())

    def test_profile_merge_requires_display(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack, showcase = copy_fixtures(root)
            plat_path = pack / "platform.yaml"
            plat = yaml.safe_load(plat_path.read_text(encoding="utf-8"))
            plat.pop("display")
            plat_path.write_text(yaml.safe_dump(plat, sort_keys=False), encoding="utf-8")
            for name in ("fixture-colour.yaml", "fixture-mono.yaml"):
                path = pack / "profiles" / name
                prof = yaml.safe_load(path.read_text(encoding="utf-8"))
                prof.pop("display")
                path.write_text(yaml.safe_dump(prof, sort_keys=False), encoding="utf-8")
            res = val.validate_demake(showcase, targets_dir=root / "targets")
            self.assertFalse(res.ok)
            self.assertTrue(any("display" in e for e in res.errors), res.errors)

    def test_web_collector_expands_profile_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack, showcase_dir = copy_fixtures(root)
            plat_path = pack / "platform.yaml"
            plat = yaml.safe_load(plat_path.read_text(encoding="utf-8"))
            plat["artifacts"] = [{"kind": "rom", "format": "gb-dmg", "ext": ".com",
                                  "verifier": "size_only", "limits": {"max_kb": 63.75}}]
            plat_path.write_text(yaml.safe_dump(plat, sort_keys=False), encoding="utf-8")
            set_plan(showcase_dir, lambda p: (
                legal_both(p),
                p["artifacts"][0].update(kind="rom", format="gb-dmg",
                                         path="build/rom-{profile}.com"),
                p.update(profiles=["fixture-mono", "fixture-colour"]),
            ))
            (showcase_dir / "build").mkdir(exist_ok=True)
            (showcase_dir / "build" / "rom-fixture-colour.com").write_bytes(b"x")
            from dmk.web import _collect_showcase_entry
            entry = _collect_showcase_entry(showcase_dir, root / "site",
                                            targets_dir=root / "targets")
            self.assertIsNotNone(entry)
            self.assertEqual(entry["rom_filename"], "rom-fixture-colour.com")

    def test_truncated_png_body_and_missing_zlib_trailer_rejected(self) -> None:
        from dmk.rules.profiles import _png_pixels
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tiny.png"

            def chunk(tag: bytes, data: bytes) -> bytes:
                return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

            header = b"\x89PNG\r\n\x1a\n" + chunk(
                b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
            path.write_bytes(header)
            with self.assertRaises(ValueError):
                _png_pixels(path)
            raw = b"".join(b"\x00" + b"\x00\x00\x00" * 2 for _ in range(2))
            compressed = zlib.compress(raw)
            path.write_bytes(header + chunk(b"IDAT", compressed[:-4]) + chunk(b"IEND", b""))
            with self.assertRaises(ValueError):
                _png_pixels(path)


if __name__ == "__main__":
    unittest.main()
