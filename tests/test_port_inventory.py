import contextlib, hashlib, io, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dmk.port import cli  # noqa: E402
from dmk.port import targets as targets_mod  # noqa: E402


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def run_json(argv):
    code, out, err = run(argv + ["--json"])
    return code, json.loads(out), err


class PortInspectTests(unittest.TestCase):
    def test_listed_three_exit0_nes_null(self):
        code, env, err = run_json(["inspect", "showcases/blockcraft-nes",
                                   "--to", "gameboy,snes,nes"])
        self.assertEqual(code, 0); self.assertTrue(env["ok"]); self.assertEqual(err, "")
        self.assertEqual([r["id"] for r in env["rows"]], ["gameboy", "snes", "nes"])
        self.assertTrue(all(r["status"] == "listed" for r in env["rows"]))
        self.assertIsNone(env["rows"][2]["capabilities"]["art_format"])
        self.assertEqual(env["rows"][2]["capabilities"]["player"], "none")
        self.assertEqual(env["source"]["form"], "showcase")
        self.assertEqual(env["source"]["rights"], "unverified")
        self.assertEqual(env["source"]["profiles"], [None])
        self.assertEqual(env["source"]["machine"], "nes")
        self.assertEqual([f["id"] for f in env["source"]["features"]],
                         sorted(f["id"] for f in env["source"]["features"]))
        self.assertEqual(set(env), {"version", "operation", "ok", "source", "rows", "errors", "warnings", "changes"})
        self.assertEqual(env["version"], "port-report/1")

    def test_mixed_exit1_order(self):
        code, env, _ = run_json(["inspect", "showcases/blockcraft-nes",
                                 "--to", "gameboy,snes,sms,genesis"])
        self.assertEqual(code, 1)
        self.assertEqual([r["status"] for r in env["rows"]], ["listed", "listed", "missing", "missing"])
        self.assertEqual([r["reason"] for r in env["rows"][-2:]], ["no_pack", "no_pack"])
        self.assertIsNone(env["rows"][2]["capabilities"])

    def test_duplicate_exit2(self):
        code, env, err = run_json(["inspect", "showcases/blockcraft-nes", "--to", "nes,nes"])
        self.assertEqual(code, 2); self.assertIsNone(env["source"]); self.assertEqual(env["rows"], []); self.assertEqual(err, "")

    def test_bad_syntax_json_even_bad(self):
        code, env, err = run_json(["inspect", "--json"])
        self.assertEqual(code, 2); self.assertIsNone(env["operation"]); self.assertEqual(err, "")
        code, out, err = run(["inspect", "showcases/blockcraft-nes", "--to", "NES"])
        self.assertEqual(code, 2)

    def test_help_precedence_over_json(self):
        code, out, _ = run(["inspect", "--json", "--help"])
        self.assertEqual(code, 0); self.assertIn("usage:", out)

    def test_tty_ineligible(self):
        code, env, _ = run_json(["inspect", "showcases/blockcraft-nes", "--to", "tty-asr33"])
        self.assertEqual(code, 1)
        self.assertEqual(len(env["rows"]), 1)
        r = env["rows"][0]
        self.assertEqual((r["status"], r["reason"], r["profile"]), ("ineligible", "no_rom", None))
        self.assertIsNotNone(r["capabilities"]); self.assertEqual(r["next"], "use non-ROM workflow")

    def test_fixture_pc_stubbed_ineligible(self):
        root = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "tests/fixtures/profiles/fixture-pc", root / "fixture-pc")
        shutil.copytree(ROOT / "targets/nes", root / "nes")
        with mock.patch.object(targets_mod.conformance, "pack_status", return_value=(True, "")):
            code, env, _ = run_json(["inspect", "showcases/blockcraft-nes", "--to", "fixture-pc",
                                     "--targets-dir", str(root)])
        self.assertEqual(code, 1)
        self.assertEqual([r["profile"] for r in env["rows"]], ["fixture-mono", "fixture-colour"])
        self.assertTrue(all(r["status"] == "ineligible" for r in env["rows"]))

    def test_unlisted_stub_sanitized(self):
        with mock.patch.object(targets_mod.conformance, "pack_status",
                               return_value=(False, "secret /tmp/path detail: no result for default")):
            code, env, _ = run_json(["inspect", "showcases/blockcraft-nes", "--to", "gameboy"])
        self.assertEqual(code, 1)
        self.assertEqual(env["rows"][0]["status"], "unlisted")
        self.assertNotIn("/tmp", " ".join(env["warnings"]))

    def test_symlink_src_and_broken(self):
        with tempfile.TemporaryDirectory() as d:
            link = Path(d) / "link"; link.symlink_to(ROOT / "showcases/blockcraft-nes")
            code, env, _ = run_json(["inspect", str(link), "--to", "nes"])
            self.assertEqual(code, 2)
            broken = Path(d) / "broken"; broken.symlink_to(Path(d) / "nope")
            code, env, _ = run_json(["inspect", str(broken), "--to", "nes"])
            self.assertEqual(code, 2); self.assertIn("broken", env["errors"][0])

    def test_file_as_src_exit2(self):
        code, env, _ = run_json(["inspect", "showcases/blockcraft-nes/source-spec.yaml", "--to", "nes"])
        self.assertEqual(code, 2)

    def test_invalid_pack_missing_platform(self):
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(ROOT / "targets/nes", Path(d) / "nes")
            (Path(d) / "badpack").mkdir()
            code, env, _ = run_json(["inspect", "showcases/blockcraft-nes", "--to", "badpack",
                                     "--targets-dir", d])
            self.assertEqual(code, 1)
            self.assertEqual((env["rows"][0]["status"], env["rows"][0]["reason"]), ("invalid", "bad_pack"))

    def test_missing_display_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(ROOT / "targets/nes", Path(d) / "nes")
            pack = Path(d) / "nodisp"; pack.mkdir()
            txt = (ROOT / "targets/nes/platform.yaml").read_text()
            txt = txt.replace("display:\n  ui_paradigm: tilemap", "display: {}")
            (pack / "platform.yaml").write_text(txt)
            code, env, _ = run_json(["inspect", "showcases/blockcraft-nes", "--to", "nodisp",
                                     "--targets-dir", d])
            self.assertEqual(code, 1); self.assertEqual(env["rows"][0]["status"], "invalid")

    def test_zero_writes(self):
        def digest(p):
            h = hashlib.sha256()
            for f in sorted(Path(p).rglob("*")):
                if f.is_file() and not f.is_symlink(): h.update(str(f.relative_to(p)).encode() + f.read_bytes())
            return h.hexdigest()
        before = (digest("showcases"), digest("targets"))
        run_json(["inspect", "showcases/blockcraft-nes", "--to", "gameboy,nes"])
        self.assertEqual(before, (digest("showcases"), digest("targets")))

    def test_relocation_determinism(self):
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "copy"
            shutil.copytree(ROOT / "showcases/blockcraft-nes", dst)
            _, a, _ = run_json(["inspect", "showcases/blockcraft-nes", "--to", "gameboy,snes,nes"])
            _, b, _ = run_json(["inspect", str(dst), "--to", "gameboy,snes,nes"])
            self.assertEqual(a, b)

    def test_human_errors_to_stderr(self):
        code, out, err = run(["inspect", "showcases/blockcraft-nes", "--to", "nes,nes"])
        self.assertEqual(code, 2); self.assertNotIn("duplicate", out); self.assertIn("duplicate", err)


if __name__ == "__main__":
    unittest.main()
