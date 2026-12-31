import contextlib, copy, hashlib, io, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dmk.port import cli  # noqa: E402

FIXTURE = ROOT / "tests/fixtures/port/counter.json"


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def run_json(argv):
    code, out, err = run(argv + ["--json"])
    return code, json.loads(out), err


def base():
    return json.loads(FIXTURE.read_text())


def with_doc(doc, raw=None):
    d = tempfile.TemporaryDirectory()
    p = Path(d.name) / "dossier.json"
    p.write_text(raw if raw is not None else json.dumps(doc), encoding="utf-8")
    return d, p


class DossierTests(unittest.TestCase):
    def test_counter_fixture_exit0(self):
        code, env, err = run_json(["inspect", str(FIXTURE), "--dossier", "--to", "gameboy,snes"])
        self.assertEqual(code, 0, env); self.assertTrue(env["ok"]); self.assertEqual(err, "")
        s = env["source"]
        self.assertEqual((s["form"], s["id"], s["revision"], s["rights"], s["machine"]),
                         ("external-dossier", "tally-counter", "counter-1", "redistributable", "tally-box"))
        self.assertEqual(s["profiles"], [])
        self.assertEqual([f["id"] for f in s["features"]], ["count", "reset"])
        self.assertTrue(all(f["disposition"] is None for f in s["features"]))
        self.assertEqual(s["features"][0]["definition"], {"id": "count", "requirement": "core", "statement": "Each press advances the tally by one."})
        self.assertEqual(s["controls"], base()["input"])
        self.assertEqual(s["details"]["source"], base()["source"])
        self.assertEqual(s["details"]["state"], base()["state"])
        self.assertEqual(s["details"]["media"], base()["media"])
        self.assertTrue(all(r["status"] == "listed" for r in env["rows"]))
        # sorted keys on stdout via subprocess
        r = subprocess.run([sys.executable, "-B", "-m", "dmk", "port", "inspect", str(FIXTURE), "--dossier", "--to", "gameboy,snes", "--json"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0); self.assertEqual(r.stderr, "")
        self.assertEqual(list(json.loads(r.stdout).keys()), sorted(json.loads(r.stdout).keys()))

    def test_private_test_valid_external_machine(self):
        doc = base(); doc["source"]["rights"] = "private-test"
        doc["media"]["assets"][0]["rights"] = "private-test"
        d, p = with_doc(doc)
        with d:
            code, env, _ = run_json(["inspect", str(p), "--dossier", "--to", "gameboy"])
            self.assertEqual(code, 0, env); self.assertEqual(env["source"]["rights"], "private-test")

    def mut(self, fn):
        doc = base(); fn(doc)
        d, p = with_doc(doc)
        with d:
            code, env, err = run_json(["inspect", str(p), "--dossier", "--to", "gameboy"])
            self.assertEqual(code, 2, (fn, env)); self.assertIsNone(env["source"]); self.assertEqual(env["rows"], []); self.assertEqual(err, "")

    def test_mutations(self):
        cases = [
            lambda d: d.update(version="port-source/0.2"),
            lambda d: d.pop("state"),
            lambda d: d.update(extra=1),
            lambda d: d["source"].pop("evidence"),
            lambda d: d["source"].update(extra=1),
            lambda d: d["behaviors"][0].update(extra=1),
            lambda d: d["behaviors"][0].pop("statement"),
            lambda d: d["input"][0].update(extra=1),
            lambda d: d["input"][0].pop("edge"),
            lambda d: d["state"][0].update(extra=1),
            lambda d: d["state"][0].pop("unit"),
            lambda d: d["media"].update(extra=1),
            lambda d: d["media"]["display"].update(extra=1),
            lambda d: d["media"]["display"].pop("unit"),
            lambda d: d["media"]["persistence"].update(extra=1),
            lambda d: d["media"]["assets"][0].update(extra=1),
            lambda d: d["source"].pop("clock"),
            lambda d: d.pop("media"),
            lambda d: d["media"].pop("persistence"),
            lambda d: d["media"]["assets"][0].pop("rights"),
            lambda d: d["source"]["clock"].update(extra=1),
            lambda d: d["source"].update(id="bad\n"),
            lambda d: d["source"].update(machine="bad\n"),
            lambda d: d["behaviors"][0].update(id="bad\n"),
            lambda d: d["input"][0].update(feature="count\n"),
            lambda d: d["media"].update(cues=["cue\n"]),
            lambda d: d["media"]["persistence"].update(fields=["bad\n"]),
            lambda d: d["source"].update(id="Bad ID"),
            lambda d: d["source"].update(machine="Bad-Machine"),
            lambda d: d["behaviors"][0].update(id="Bad"),
            lambda d: d["input"][0].update(context="Bad Context"),
            lambda d: d["input"][0].update(action=""),
            lambda d: d["source"].update(language="  "),
            lambda d: d["source"]["clock"].update(numerator=0),
            lambda d: d["source"]["clock"].update(denominator=-1),
            lambda d: d["media"]["display"].update(width=0),
            lambda d: d["media"]["display"].update(height=-2),
            lambda d: d["state"][0].update(tolerance=-1),
            lambda d: d["source"]["clock"].update(basis="guessed"),
            lambda d: d["behaviors"][0].update(requirement="must"),
            lambda d: d["input"][0].update(edge="tap"),
            lambda d: d["media"]["persistence"].update(mode="saved"),
            lambda d: d["source"].update(rights="public"),
            lambda d: d["media"]["assets"][0].update(rights="unknown"),
            lambda d: d.update(behaviors=[]),
            lambda d: d.update(input=[]),
            lambda d: d.update(state=[]),
            lambda d: d["behaviors"][0].update(requirement="optional"),
            lambda d: d["behaviors"].append(dict(d["behaviors"][0])),
            lambda d: d["media"]["assets"].append(dict(d["media"]["assets"][0])),
            lambda d: d["state"].append(dict(d["state"][0])),
            lambda d: d["media"].update(cues=["cue-a", "cue-a"]),
            lambda d: d["input"][0].update(feature="unknown"),
            lambda d: d["input"].append(dict(d["input"][0])),
            lambda d: d["input"].append({"context": "counting", "action": "tally", "feature": "count", "control": "button-b", "edge": "press"}),
            lambda d: d["media"]["persistence"].update(mode="persistent", fields=[]),
            lambda d: d["media"]["persistence"].update(mode="persistent", fields=["tally-value", "tally-value"]),
            lambda d: d["media"]["persistence"].update(mode="persistent", fields=["nope"]),
            lambda d: d["media"]["persistence"].update(mode="volatile", fields=["tally-value"]),
            lambda d: d["media"]["assets"][0].update(rights="private-test"),
            lambda d: d["source"].update(revision=42),
        ]
        for fn in cases:
            with self.subTest(fn=fn): self.mut(fn)

    def raw_mut(self, raw):
        d, p = with_doc(None, raw=raw)
        with d:
            code, env, _ = run_json(["inspect", str(p), "--dossier", "--to", "gameboy"])
            self.assertEqual(code, 2, env)

    def _valid_raw(self):
        return json.dumps(base(), indent=1)

    def test_loader_negatives_otherwise_valid(self):
        valid = self._valid_raw()
        self.raw_mut(valid.replace('"id": "tally-counter",', '"id": "tally-counter",\n "id": "tally-counter",', 1))
        for tok in ("NaN", "Infinity", "-Infinity"):
            self.raw_mut(valid.replace('"tolerance": 0', '"tolerance": ' + tok, 1))
        self.raw_mut(valid.replace('"tolerance": 0', '"tolerance": 1.00000000000000001', 1))
        d, p = with_doc(None, raw="{}")
        with d:
            p.write_bytes(valid.replace("owner-declared-counter-notes", "owner-declared-\xff-notes", 1).encode("latin-1"))
            self.assertEqual(run_json(["inspect", str(p), "--dossier", "--to", "gameboy"])[0], 2)
        doc = base(); doc["source"]["evidence"] = "x" * (2 * 1024 * 1024)
        d, p = with_doc(doc)
        with d: self.assertEqual(run_json(["inspect", str(p), "--dossier", "--to", "gameboy"])[0], 2)

    def test_padded_multiline_free_text_and_generic_error(self):
        doc = base(); doc["source"]["revision"] = "  counter-1\nsecond line  "
        d, p = with_doc(doc)
        with d:
            code, env, _ = run_json(["inspect", str(p), "--dossier", "--to", "gameboy"])
            self.assertEqual(code, 0, env)
            self.assertEqual(env["source"]["revision"], "  counter-1\nsecond line  ")
        doc = base(); doc["version"] = "port-source/0.2"
        d, p = with_doc(doc)
        with d:
            q = Path(p).parent / "invalid"; p.rename(q)
            code, env, _ = run_json(["inspect", str(q), "--dossier", "--to", "gameboy"])
            self.assertEqual(code, 2); self.assertEqual(env["errors"], ["SRC: invalid dossier"])


    def test_file_dir_symlink_repeated(self):
        self.assertEqual(run_json(["inspect", str(FIXTURE), "--to", "gameboy"])[0], 2)
        self.assertEqual(run_json(["inspect", "showcases/blockcraft-nes", "--dossier", "--to", "gameboy"])[0], 2)
        self.assertEqual(run_json(["inspect", str(FIXTURE), "--dossier", "--dossier", "--to", "gameboy"])[0], 2)
        with tempfile.TemporaryDirectory() as d:
            link = Path(d) / "link.json"; link.symlink_to(FIXTURE)
            self.assertEqual(run_json(["inspect", str(link), "--dossier", "--to", "gameboy"])[0], 2)
            broken = Path(d) / "broken.json"; broken.symlink_to(Path(d) / "nope.json")
            code, env, _ = run_json(["inspect", str(broken), "--dossier", "--to", "gameboy"])
            self.assertEqual(code, 2); self.assertIn("broken", env["errors"][0])

    def test_evidence_not_opened_and_zero_writes(self):
        doc = base()
        d, p = with_doc(doc)
        evidence = Path(d.name) / "evidence.bin"; evidence.write_bytes(b"secret")
        doc["source"]["evidence"] = str(evidence)
        p.write_text(json.dumps(doc))
        def digest(root):
            return {str(x.relative_to(root)): hashlib.sha256(x.read_bytes()).hexdigest() for x in sorted(Path(root).rglob("*")) if x.is_file()}
        opened = []
        real_open = os.open
        def spy(path, *a, **k):
            opened.append(str(path))
            return real_open(path, *a, **k)
        with d:
            before = digest(d.name)
            os.open = spy
            try:
                code, env, _ = run_json(["inspect", str(p), "--dossier", "--to", "gameboy"])
            finally:
                os.open = real_open
            self.assertEqual(code, 0, env)
            self.assertNotIn(str(evidence), opened)
            self.assertEqual(before, digest(d.name))

    def test_docs_fenced_command(self):
        self.assertIn("python3 -B -m dmk port inspect tests/fixtures/port/counter.json --dossier --to gameboy,snes --json", (ROOT / "docs/CONSOLE-PORT.md").read_text())

    def test_persistent_valid(self):
        doc = base(); doc["media"]["persistence"] = {"mode": "persistent", "fields": ["tally-value"]}
        d, p = with_doc(doc)
        with d: self.assertEqual(run_json(["inspect", str(p), "--dossier", "--to", "gameboy"])[0], 0)

    def test_has_float_in_dict_keys(self):
        from dmk.port import dossier
        self.assertTrue(dossier._has_float({1.5: "x"}))
        self.assertTrue(dossier._has_float({"a": [{1.5: "x"}]}))
        self.assertFalse(dossier._has_float({"1.5": 1, "a": [1, "x"]}))

    def test_normalize_word_vs_path(self):
        self.assertEqual(cli._normalize("SRC: invalid dossier", [("invalid", "SRC")]),
                         "SRC: invalid dossier")
        self.assertEqual(cli._normalize("SRC: ordinary dossier", [("ordinary", "SRC")]),
                         "SRC: ordinary dossier")
        self.assertEqual(cli._normalize("leak /tmp/secret/dossier.json end", [("/tmp/secret/dossier.json", "SRC")]),
                         "leak SRC end")
        self.assertEqual(cli._normalize("leak rel/dossier.json", [("rel/dossier.json", "SRC")]),
                         "leak SRC")


if __name__ == "__main__":
    unittest.main()
