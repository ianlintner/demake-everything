"""Regression tests for the independent review of PR #9 (profile CLI gaps)."""
from __future__ import annotations

import io
import struct
import tempfile
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

import dmk.cli as cli
from dmk import validator as val
from dmk.rules.artifacts import merged_budget, validate_artifacts
from dmk.rules.profiles import frame_colours_legal
from tests.test_profiles_review import copy_fixtures, legal_both, png_ex, set_plan


class TestPr9Review(unittest.TestCase):
    def test_qa_without_profile_uses_default_and_expands_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, showcase = copy_fixtures(root)
            set_plan(showcase, lambda p: (
                legal_both(p),
                p["artifacts"][0].update(kind="rom", format="gb-dmg", path="build/rom-{profile}.com"),
                p.update(profiles=["fixture-mono", "fixture-colour"],
                         qa_script_by_profile={"fixture-colour": [{"wait": 7}]}),
            ))
            pack = root / "targets" / "fixture-pc"
            plat_path = pack / "platform.yaml"
            plat = yaml.safe_load(plat_path.read_text(encoding="utf-8"))
            plat["emulator"]["adapter"] = "emu_qa"
            plat["artifacts"] = [{"kind": "rom", "format": "gb-dmg", "ext": ".com",
                                  "verifier": "size_only", "limits": {"max_kb": 63.75}}]
            plat_path.write_text(yaml.safe_dump(plat, sort_keys=False), encoding="utf-8")
            rom = showcase / "build" / "rom-fixture-colour.com"
            rom.parent.mkdir(parents=True, exist_ok=True)
            rom.write_bytes(b"\x00" * 64)
            with patch.object(cli, "run_emu_qa", return_value={
                "ok": True, "run_id": "r", "frame_count": 1, "any_non_blank": True,
                "any_motion": False, "all_asserts_ok": True, "local_report": "r.json",
            }) as runner:
                out = io.StringIO()
                with redirect_stdout(out):
                    code = cli.main(["qa", "--targets-dir", str(root / "targets"), str(showcase)])
            self.assertEqual(code, 0, out.getvalue())
            self.assertEqual(runner.call_args.args[0], rom)
            self.assertEqual(runner.call_args.args[1], [{"wait": 7}])

    def test_qa_single_selected_profile_without_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, showcase = copy_fixtures(root)
            set_plan(showcase, lambda p: (
                legal_both(p),
                p["artifacts"][0].update(kind="rom", format="gb-dmg", path="build/rom-{profile}.com"),
                p.update(profiles=["fixture-mono"]),
            ))
            pack = root / "targets" / "fixture-pc"
            plat_path = pack / "platform.yaml"
            plat = yaml.safe_load(plat_path.read_text(encoding="utf-8"))
            plat["emulator"]["adapter"] = "emu_qa"
            plat["artifacts"] = [{"kind": "rom", "format": "gb-dmg", "ext": ".com",
                                  "verifier": "size_only", "limits": {"max_kb": 63.75}}]
            plat_path.write_text(yaml.safe_dump(plat, sort_keys=False), encoding="utf-8")
            rom = showcase / "build" / "rom-fixture-mono.com"
            rom.parent.mkdir(parents=True, exist_ok=True)
            rom.write_bytes(b"\x00" * 64)
            with patch.object(cli, "run_emu_qa", return_value={
                "ok": True, "run_id": "r", "frame_count": 1, "any_non_blank": True,
                "any_motion": False, "all_asserts_ok": True, "local_report": "r.json",
            }) as runner:
                out = io.StringIO()
                with redirect_stdout(out):
                    code = cli.main(["qa", "--targets-dir", str(root / "targets"), str(showcase)])
            self.assertEqual(code, 0, out.getvalue())
            self.assertEqual(runner.call_args.args[0], rom)

    def test_check_flag_does_not_bypass_multiple_profile_path_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, showcase = copy_fixtures(root)
            set_plan(showcase, lambda p: (
                legal_both(p),
                p["artifacts"][0].update(path="build/fixture.com"),
                p.update(profiles=["fixture-mono", "fixture-colour"]),
            ))
            targets = root / "targets"
            plain = val.validate_demake(showcase, targets_dir=targets)
            flagged = val.validate_demake(showcase, targets_dir=targets,
                                          profile_id="fixture-colour")
            self.assertFalse(plain.ok)
            self.assertFalse(flagged.ok)
            self.assertTrue(any("must contain '{profile}'" in e for e in flagged.errors),
                            flagged.errors)

    def test_check_sees_shared_session_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, showcase = copy_fixtures(root)
            set_plan(showcase, lambda p: (
                legal_both(p),
                p.update(profiles=["fixture-colour"],
                         timing_budget={"max_session_seconds": 99}),
            ))
            # An explicit artifact-level field still has to be measurable.
            errors = validate_artifacts(
                [{"kind": "executable", "format": "dos-com",
                  "budget": {"max_kb": 1, "max_session_seconds": 99}}],
                [{"kind": "executable", "format": "dos-com", "verifier": "size_only",
                  "limits": {"max_kb": 64}}], {}, plan={})
            self.assertTrue(any("max_session_seconds" in e for e in errors), errors)
            # A plan-level limit is passed to verifiers that can measure it.
            budget = merged_budget(
                {"verifier": "transcript_text", "limits": {"max_seconds": 60}},
                {"budget": {}}, {"timing_budget": {"max_session_seconds": 5}})
            self.assertEqual(budget["max_session_seconds"], 5)

    def test_build_env_is_allowlisted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack, showcase = copy_fixtures(root)
            plat_path = pack / "platform.yaml"
            plat = yaml.safe_load(plat_path.read_text(encoding="utf-8"))
            plat["build_env"] = {"DMK_FLAG": "ok", "BASH_ENV": "/tmp/evil", "LD_PRELOAD": "evil.so"}
            plat_path.write_text(yaml.safe_dump(plat, sort_keys=False), encoding="utf-8")
            script = pack / "build.sh"
            script.write_text('#!/usr/bin/env bash\nset -eu\n: > "$2"\n'
                              'echo "flag=${DMK_FLAG:-} env=${BASH_ENV:-} ld=${LD_PRELOAD:-}"\n')
            set_plan(showcase, lambda p: (
                legal_both(p), p.update(profiles=["fixture-colour"]),
                p["artifacts"][0].update(budget={"max_kb": 1}),
            ))
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(["build", "--targets-dir", str(root / "targets"),
                                 "--profile", "fixture-colour", str(showcase)])
            self.assertEqual(code, 1)
            self.assertIn("build_env.BASH_ENV", err.getvalue())
            self.assertNotIn("env=/tmp/evil", out.getvalue())
            self.assertNotIn("ld=evil.so", out.getvalue())

            # Only allowlisted DMK_* keys reach the subprocess.
            plat["build_env"] = {"DMK_FLAG": "ok"}
            plat_path.write_text(yaml.safe_dump(plat, sort_keys=False), encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                code = cli.main(["build", "--targets-dir", str(root / "targets"),
                                 "--profile", "fixture-colour", str(showcase)])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("flag=ok", out.getvalue())
            self.assertNotIn("env=/tmp/evil", out.getvalue())
            self.assertNotIn("ld=evil.so", out.getvalue())

    def test_short_ihdr_raises_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.png"
            def chunk(tag: bytes, data: bytes) -> bytes:
                return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
            path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"\x01") + chunk(b"IEND", b""))
            with self.assertRaises(ValueError):
                frame_colours_legal(path, {"colors": ["#000000"]})

    def test_unknown_qa_profile_key_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, showcase = copy_fixtures(root)
            set_plan(showcase, lambda p: (
                legal_both(p),
                p.update(qa_script_by_profile={"fixture-typo": [{"wait": 1}]}),
            ))
            res = val.validate_demake(showcase, targets_dir=root / "targets")
            self.assertFalse(res.ok)
            self.assertTrue(any("fixture-typo" in e for e in res.errors), res.errors)


if __name__ == "__main__":
    unittest.main()
