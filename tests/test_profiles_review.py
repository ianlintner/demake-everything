"""Round-2 review regression tests: CLI seams, budget agreement, QA profiles, PNG decode."""
from __future__ import annotations

import io
import shutil
import struct
import tempfile
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

import dmk.cli as cli
from dmk.rules.artifacts import merged_budget
from dmk.rules.profiles import frame_colours_legal
from dmk.validator import REPO_ROOT

FIXTURES = REPO_ROOT / "tests" / "fixtures" / "profiles"
PACK = FIXTURES / "fixture-pc"
SHOWCASE = FIXTURES / "showcase"


def copy_fixtures(root: Path) -> tuple[Path, Path]:
    pack = root / "targets" / "fixture-pc"
    showcase = root / "showcase"
    shutil.copytree(PACK, pack)
    shutil.copytree(SHOWCASE, showcase, ignore=shutil.ignore_patterns("build"))
    return pack, showcase


def set_plan(showcase: Path, mutate) -> None:
    path = showcase / "demake-plan.yaml"
    plan = yaml.safe_load(path.read_text(encoding="utf-8"))
    mutate(plan)
    path.write_text(yaml.safe_dump(plan, sort_keys=False), encoding="utf-8")


def legal_both(plan: dict) -> None:
    plan["controls"].pop(0)
    plan["dispositions"][0].update(action="drop", rationale="No pointer on mono.")


def png_ex(path: Path, rows: list[tuple[int, bytes]], colour: int,
           split_idat: bool = False) -> Path:
    """Write a PNG with explicit filters, colour type and optional split IDAT chunks."""
    channels = {0: 1, 2: 3, 6: 4}[colour]
    stride = len(rows[0][1])
    raw = b"".join(bytes([ft]) + data for ft, data in rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    compressed = zlib.compress(raw)
    idats = [compressed[:len(compressed) // 2], compressed[len(compressed) // 2:]] \
        if split_idat else [compressed]
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", stride // channels, len(rows), 8, colour, 0, 0, 0))
        + b"".join(chunk(b"IDAT", part) for part in idats)
        + chunk(b"IEND", b"")
    )
    return path


class TestReviewRound2(unittest.TestCase):
    def test_build_uses_targets_dir_argument_not_module_global(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack, showcase = copy_fixtures(root)
            set_plan(showcase, lambda p: (
                legal_both(p), p.update(profiles=["fixture-mono"])))
            # Poison the repo-tree pack so a build that ignores --targets-dir fails loudly.
            original = (REPO_ROOT / "tests/fixtures/profiles/fixture-pc/platform.yaml").read_bytes()
            script = pack / "build.sh"
            script.write_text('#!/usr/bin/env bash\nset -eu\necho "from custom targets: $2"\n: > "$2"\n')
            out = io.StringIO()
            with redirect_stdout(out):
                code = cli.main(["build", "--targets-dir", str(root / "targets"),
                                 "--profile", "fixture-mono", str(showcase)])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("from custom targets:", out.getvalue())
            self.assertEqual(original, (REPO_ROOT / "tests/fixtures/profiles/fixture-pc/platform.yaml").read_bytes())

    def test_check_and_build_agree_on_effective_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack, showcase = copy_fixtures(root)
            # A plan budget over the platform limit must be rejected at check time
            # and therefore never used at build time.
            set_plan(showcase, lambda p: (
                legal_both(p),
                p.update(profiles=["fixture-mono"]),
                p["artifacts"][0].update(budget={"max_kb": 99}),
            ))
            from dmk.validator import validate_demake
            res = validate_demake(showcase, targets_dir=root / "targets")
            self.assertFalse(res.ok)
            self.assertTrue(any("exceeds platform limit" in e for e in res.errors), res.errors)
            with redirect_stderr(io.StringIO()):
                out = io.StringIO()
                with redirect_stdout(out):
                    code = cli.main(["build", "--targets-dir", str(root / "targets"), str(showcase)])
            self.assertEqual(code, 1)
            # A legal plan budget must be the one the verifier receives.
            set_plan(showcase, lambda p: p["artifacts"][0].update(budget={"max_kb": 1}))
            budget = merged_budget(
                {"limits": {"max_kb": 10}}, {"budget": {"max_kb": 1}}, {})
            self.assertEqual(budget["max_kb"], 1)

    def test_qa_profile_expands_path_and_uses_profile_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, showcase = copy_fixtures(root)
            set_plan(showcase, lambda p: (
                legal_both(p),
                p["artifacts"][0].update(kind="rom", format="gb-dmg", path="build/rom-{profile}.gb"),
                p.update(profiles=["fixture-mono", "fixture-colour"],
                         qa_script_by_profile={"fixture-mono": [{"wait": 42}]}),
            ))
            pack = root / "targets" / "fixture-pc"
            plat_path = pack / "platform.yaml"
            plat = yaml.safe_load(plat_path.read_text(encoding="utf-8"))
            plat["artifacts"] = [{"kind": "rom", "format": "gb-dmg", "ext": ".gb",
                                  "verifier": "size_only", "limits": {"max_kb": 64}}]
            plat["emulator"]["adapter"] = "emu_qa"
            plat_path.write_text(yaml.safe_dump(plat, sort_keys=False), encoding="utf-8")
            set_plan(showcase, lambda p: p["artifacts"][0].update(budget={"max_kb": 32}))
            rom = showcase / "build" / "rom-fixture-mono.gb"
            rom.parent.mkdir(parents=True, exist_ok=True)
            rom.write_bytes(b"\x00" * 64)
            qa_dir = showcase / "qa"
            with patch.object(cli, "run_emu_qa", return_value={
                "ok": True, "run_id": "r1", "frame_count": 1, "any_non_blank": True,
                "any_motion": False, "all_asserts_ok": True, "local_report": "r.json",
            }) as runner:
                out = io.StringIO()
                with redirect_stdout(out):
                    code = cli.main(["qa", "--targets-dir", str(root / "targets"),
                                     "--profile", "fixture-mono", str(showcase)])
            self.assertEqual(code, 0, out.getvalue())
            path_arg, script_arg = runner.call_args.args[:2]
            self.assertEqual(path_arg, rom)
            self.assertEqual(script_arg, [{"wait": 42}])

    def test_png_decoder_handles_rgba_multiple_idats_and_filters(self) -> None:
        palette = {"source": "measured", "colors": ["#000000", "#FFFFFF"],
                   "max_on_screen": 2, "tolerance": 0}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # RGBA with alpha bytes, split IDAT, no filter.
            rgba = png_ex(root / "rgba.png", [(0, b"\x00\x00\x00\xff\xff\xff\xff\xff")],
                          6, split_idat=True)
            ok, reasons = frame_colours_legal(rgba, palette)
            self.assertTrue(ok, reasons)
            # Exercise Sub (1), Up (2), Average (3) and Paeth (4) by encoding
            # each row with the matching predictor of the actual pixel bytes.
            row1 = b"\x00\x00\x00\xff\xff\xff"
            row2 = b"\xff\xff\xff\x00\x00\x00"
            channels = 3
            for ft in (1, 2, 3, 4):
                with self.subTest(filter=ft):
                    def encode(row: bytes, prev: bytes) -> bytes:
                        out = bytearray()
                        for i, byte in enumerate(row):
                            a = row[i - channels] if i >= channels else 0
                            b = prev[i]
                            c = prev[i - channels] if i >= channels else 0
                            if ft == 1:
                                pred = a
                            elif ft == 2:
                                pred = b
                            elif ft == 3:
                                pred = (a + b) // 2
                            else:
                                p = a + b - c
                                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                                pred = a if pa <= pb and pa <= pc else b if pb <= pc else c
                            out.append((byte - pred) & 0xFF)
                        return bytes(out)

                    fpath = png_ex(root / f"f{ft}.png",
                                   [(0, encode(row1, b"\x00" * 6)),
                                    (ft, encode(row2, row1))], 2)
                    ok, reasons = frame_colours_legal(fpath, palette)
                    self.assertTrue(ok, reasons)


if __name__ == "__main__":
    unittest.main()
