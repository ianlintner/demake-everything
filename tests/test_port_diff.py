import contextlib, copy, io, json, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dmk.port import cli  # noqa: E402

FIXTURE = ROOT / "tests/fixtures/port/counter.json"
NES = "showcases/blockcraft-nes"
SNES = "showcases/blockcraft-snes"


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def run_json(argv):
    code, out, err = run(argv + ["--json"])
    return code, json.loads(out), err


class DiffTests(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.d = Path(self._d.name)
        code, out, _ = run(["plan", NES, "--to", "snes", "--against", SNES, "--json"])
        self.assertEqual(code, 1)
        self.prior = json.loads(out)
        self.prior_path = self.d / "prior.json"
        self.write(self.prior)

    def tearDown(self):
        self._d.cleanup()

    def write(self, doc, name="prior.json"):
        p = self.d / name
        p.write_text(json.dumps(doc))
        return p

    def diff(self, prior_path, extra=()):
        return run_json(["plan", NES, "--to", "snes", "--against", SNES,
                         "--diff", str(prior_path)] + list(extra))

    def test_same_file_twice_empty_changes(self):
        code, env, err = self.diff(self.prior_path)
        self.assertEqual(code, 1, env); self.assertEqual(err, ""); self.assertEqual(env["changes"], [])
        self.assertEqual(env["rows"], self.prior["rows"])
        self.assertEqual(env["warnings"], self.prior["warnings"])

    def test_single_rationale_edit_one_record(self):
        doc = copy.deepcopy(self.prior)
        doc["source"]["features"][0]["disposition"]["rationale"] = "Edited rationale."
        doc["rows"][0]["work"][0]["from"]["disposition"]["rationale"] = "Edited rationale."
        code, env, _ = self.diff(self.write(doc))
        self.assertEqual(code, 1)
        self.assertEqual(env["changes"], [{"id": "snes", "profile": None,
                                           "feature": "block_mining", "kind": "changed"}])
        # work item rationale is also part of the record
        self.assertEqual(env["changes"], [{"id": "snes", "profile": None, "feature": "block_mining", "kind": "changed"}])
        self.assertEqual(env["rows"][0]["work"][0]["from"]["disposition"]["rationale"].startswith("First"), False)

    def test_added_removed_row_single_null_feature_record(self):
        doc = copy.deepcopy(self.prior)
        doc["rows"].append(dict(copy.deepcopy(doc["rows"][0]), id="gameboy"))
        code, env, _ = self.diff(self.write(doc))
        self.assertEqual(code, 1)
        self.assertEqual(env["changes"], [{"id": "gameboy", "profile": None, "feature": None, "kind": "removed"}])
        # prior had an extra target: now absent -> one removed null-feature record
        code, out, _ = run(["plan", NES, "--to", "snes,gameboy", "--against", SNES, "--json"])
        p = self.write(json.loads(out), "two.json")
        code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", SNES, "--diff", str(p)])
        self.assertEqual(code, 1)
        self.assertEqual(env["changes"], [{"id": "gameboy", "profile": None, "feature": None, "kind": "removed"}])

    def test_revision_only_churn_and_target_order_ignored(self):
        doc = copy.deepcopy(self.prior)
        doc["source"]["revision"] = "0" * 64
        doc["rows"][0]["comparison"]["revision"] = "1" * 64
        doc["rows"][0]["next"] = "stale derived message"
        doc["changes"] = [{"id": "x", "profile": None, "feature": None, "kind": "changed"}]
        code, env, _ = self.diff(self.write(doc))
        self.assertEqual(code, 1); self.assertEqual(env["changes"], [])
        # source details.revision churn ignored for dossier
        code, out, _ = run(["plan", str(FIXTURE), "--dossier", "--to", "gameboy", "--json"])
        dd = json.loads(out); dd["source"]["details"]["source"]["revision"] = "other"
        dd["source"]["revision"] = "other"
        p = self.write(dd, "dd.json")
        code, env, err = run_json(["plan", str(FIXTURE), "--dossier", "--to", "gameboy",
                                   "--diff", str(p)])
        self.assertEqual(code, 1, env); self.assertEqual(env["changes"], [])

    def test_source_controls_rights_details_change_recorded(self):
        doc = copy.deepcopy(self.prior)
        doc["source"]["controls"] = doc["source"]["controls"][:-1] or [{"button": "X"}]
        code, env, _ = self.diff(self.write(doc))
        self.assertIn({"id": "snes", "profile": None, "feature": None, "kind": "changed"}, env["changes"])
        doc = copy.deepcopy(self.prior)
        doc["source"]["rights"] = "unverified\n"
        doc["source"]["details"] = {"note": 1}
        code, env, _ = self.diff(self.write(doc))
        self.assertEqual(env["changes"], [{"id": "snes", "profile": None, "feature": None, "kind": "changed"}])
        doc = copy.deepcopy(self.prior)
        doc["rows"][0]["comparison"]["controls"] = doc["rows"][0]["comparison"]["controls"][:-1]
        code, env, _ = self.diff(self.write(doc))
        self.assertEqual(env["changes"], [{"id": "snes", "profile": None, "feature": None, "kind": "changed"}])

    def test_row_metadata_change_and_target_order(self):
        doc = copy.deepcopy(self.prior)
        doc["rows"][0]["capabilities"] = {"display": {}}
        code, env, _ = self.diff(self.write(doc))
        self.assertEqual(env["changes"], [{"id": "snes", "profile": None, "feature": None, "kind": "changed"}])
        code, out, _ = run(["plan", NES, "--to", "gameboy,snes", "--against", SNES, "--json"])
        p1 = json.loads(out)
        p1["rows"] = list(reversed(p1["rows"]))
        code, env, _ = run_json(["plan", NES, "--to", "gameboy,snes", "--against", SNES,
                                 "--diff", str(self.write(p1, "order.json"))])
        self.assertEqual(env["changes"], [])

    def test_rejected_priors_exit2(self):
        def bad(doc):
            p = self.write(doc)
            code, env, err = self.diff(p)
            self.assertEqual(code, 2, env); self.assertIsNone(env["source"]); self.assertEqual(env["rows"], [])
            self.assertEqual(err, "")
        cases = []
        d = copy.deepcopy(self.prior); d["version"] = "port-report/0"; cases.append(d)
        d = copy.deepcopy(self.prior); d["operation"] = "inspect"; cases.append(d)
        d = copy.deepcopy(self.prior); d["errors"] = ["boom"]; cases.append(d)
        d = copy.deepcopy(self.prior); d["source"] = None; cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"] = []; cases.append(d)
        d = copy.deepcopy(self.prior); d["extra"] = 1; cases.append(d)
        d = copy.deepcopy(self.prior); d["source"]["machine"] = "snes"; cases.append(d)
        d = copy.deepcopy(self.prior); d["source"]["form"] = "external-dossier"; cases.append(d)
        d = copy.deepcopy(self.prior); d["source"]["id"] = "other"; cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"][0]["work"] = []; cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"][0]["work"][0]["extra"] = 1; cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"][0]["work"][0]["from"]["id"] = "other"; cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"][0]["work"][0]["reason"] = "x"; cases.append(d)
        d = copy.deepcopy(self.prior); del d["rows"][0]["work"][0]["review"]; cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"][0]["work"][0]["review"] = ["bogus"]; cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"][0]["work"][0].pop("relation"); cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"][0]["comparison"]["extra"] = 1; cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"][0]["status"] = "weird"; cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"][0]["sdk"] = "installed"; cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"].append(copy.deepcopy(d["rows"][0])); cases.append(d)
        d = copy.deepcopy(self.prior); d["rows"][0]["work"][0]["review"] = ["controls", "definition"]; cases.append(d)
        for i, doc in enumerate(cases):
            with self.subTest(i=i):
                bad(doc)
        self.prior_path.write_text(json.dumps(self.prior)[:200])
        for text in ("", "{}", json.dumps(self.prior)[:200], "[1,2]"):
            p = self.d / "bad.json"; p.write_text(text)
            with self.subTest(text=text[:10]):
                code, env, _ = self.diff(p)
                self.assertEqual(code, 2, env)
        # different source profile selection
        doc = copy.deepcopy(self.prior); doc["source"]["profiles"] = ["x"]
        code, env, _ = self.diff(self.write(doc))
        self.assertEqual(code, 2, env)
        # symlink / missing / broken
        link = self.d / "link.json"; link.symlink_to(self.prior_path)
        code, env, _ = self.diff(link); self.assertEqual(code, 2, env)
        code, env, _ = self.diff(self.d / "nope.json"); self.assertEqual(code, 2, env)
        broken = self.d / "broken.json"; broken.symlink_to(self.d / "nope.json")
        code, env, _ = self.diff(broken); self.assertEqual(code, 2, env); self.assertIn("broken", env["errors"][0])

    def test_decision_inconsistent_priors_rejected(self):
        def bad(doc):
            code, env, err = self.diff(self.write(doc))
            self.assertEqual(code, 2, env); self.assertIsNone(env["source"])
            self.assertEqual(env["rows"], []); self.assertEqual(err, "")
        # spurious decision: force identical dispositions, keep decision flag
        d = copy.deepcopy(self.prior)
        w = d["rows"][0]["work"][0]
        w["to"]["disposition"] = copy.deepcopy(w["from"]["disposition"])
        self.assertIn("decision", w["review"])
        bad(d)
        # missing decision: differing dispositions, drop decision flag
        d = copy.deepcopy(self.prior)
        w = d["rows"][0]["work"][0]
        self.assertNotEqual(w["from"]["disposition"], w["to"]["disposition"])
        w["review"] = [r for r in w["review"] if r != "decision"]
        bad(d)
        # decision with both dispositions None (equal, so no decision)
        d = copy.deepcopy(self.prior)
        w = d["rows"][0]["work"][0]
        w["from"]["disposition"] = None
        w["to"]["disposition"] = None
        self.assertIn("decision", w["review"])
        bad(d)
        # missing decision on a one-sided (target_only) item
        d = copy.deepcopy(self.prior)
        w = next(x for x in d["rows"][0]["work"] if x["relation"] == "target_only")
        self.assertIn("decision", w["review"])
        w["review"] = [r for r in w["review"] if r != "decision"]
        bad(d)
        # missing decision on a one-sided (source_only) item, via reverse report
        code, out, _ = run(["plan", SNES, "--to", "nes", "--against", NES, "--json"])
        rev = json.loads(out)
        w = next(x for x in rev["rows"][0]["work"] if x["relation"] == "source_only")
        self.assertIn("decision", w["review"])
        w["review"] = [r for r in w["review"] if r != "decision"]
        p = self.write(rev, "rev.json")
        code, env, _ = run_json(["plan", SNES, "--to", "nes", "--against", NES,
                                 "--diff", str(p)])
        self.assertEqual(code, 2, env)

    def test_controls_inconsistent_priors_rejected(self):
        def bad(doc):
            code, env, err = self.diff(self.write(doc))
            self.assertEqual(code, 2, env); self.assertIsNone(env["source"])
            self.assertEqual(env["rows"], []); self.assertEqual(err, "")
        # drop controls flag on a shared item (source vs comparison differ)
        d = copy.deepcopy(self.prior)
        w = d["rows"][0]["work"][0]
        self.assertIn("controls", w["review"])
        w["review"] = [r for r in w["review"] if r != "controls"]
        bad(d)
        # drop controls flag on a one-sided (target_only) item
        d = copy.deepcopy(self.prior)
        w = next(x for x in d["rows"][0]["work"] if x["relation"] == "target_only")
        self.assertIn("controls", w["review"])
        w["review"] = [r for r in w["review"] if r != "controls"]
        bad(d)
        # spurious controls: make comparison controls equal to source controls
        d = copy.deepcopy(self.prior)
        d["rows"][0]["comparison"]["controls"] = copy.deepcopy(d["source"]["controls"])
        bad(d)

    def test_prior_with_gaps_is_accepted(self):
        code, out, _ = run(["plan", NES, "--to", "snes,sms", "--against", SNES, "--json"])
        p = self.write(json.loads(out), "gaps.json")
        code, env, _ = run_json(["plan", NES, "--to", "snes,sms", "--against", SNES, "--diff", str(p)])
        self.assertEqual(code, 1, env); self.assertEqual(env["changes"], [])

    def test_prior_retains_current_work_and_does_not_mutate_prior(self):
        doc = copy.deepcopy(self.prior)
        doc["rows"][0]["capabilities"] = {"display": {}}
        p = self.write(doc)
        before = p.read_text()
        code, env, _ = self.diff(p)
        self.assertEqual(code, 1, env); self.assertEqual(p.read_text(), before)
        self.assertEqual(env["changes"], [{"id": "snes", "profile": None, "feature": None, "kind": "changed"}])
        trial = copy.deepcopy(self.prior)
        trial["rows"][0]["work"][0]["to"]["disposition"]["rationale"] = "Tampered rationale."
        code, env, _ = self.diff(self.write(trial, "trial.json"))
        self.assertEqual(code, 1, env)
        self.assertEqual(env["changes"], [{"id": "snes", "profile": None, "feature": "block_mining", "kind": "changed"}])
        self.assertEqual(env["rows"][0]["work"][0]["review"], ["decision", "controls"])

    def test_added_row_single_null_feature_record(self):
        # current has a row the prior lacks -> one added null-feature record
        code, out, _ = run(["plan", NES, "--to", "snes,gameboy", "--against", SNES, "--json"])
        two = json.loads(out)
        code, env, _ = run_json(["plan", NES, "--to", "snes,gameboy", "--against", SNES,
                                 "--diff", str(self.write(self.prior, "one.json"))])
        self.assertEqual(code, 1, env)
        self.assertEqual(env["changes"], [{"id": "gameboy", "profile": None,
                                           "feature": None, "kind": "added"}])

    def test_changes_sorted_lexically(self):
        code, out, _ = run(["plan", NES, "--to", "snes,gameboy", "--against", SNES, "--json"])
        b = json.loads(out)
        code, out, _ = run(["inspect", NES, "--to", "snes,gameboy", "--json"])
        caps = {r["id"]: r["capabilities"] for r in json.loads(out)["rows"]}
        b["source"]["features"][0]["disposition"]["rationale"] = "edited rationale"
        for row in b["rows"]:
            for w in row["work"]:
                if w["id"] == "block_mining":
                    w["from"]["disposition"]["rationale"] = "edited rationale"
                    if w["to"]:
                        w["to"]["disposition"]["rationale"] = "edited rationale"
                        w["review"] = [r for r in w["review"] if r != "decision"]
        b["rows"][1]["capabilities"] = {**caps["gameboy"], "bogus": True}
        for r in b["rows"]:
            if r["id"] == "snes":
                r["capabilities"] = {**caps["snes"], "bogus": True}
                r["next"] = "stale"
        code, env, _ = run_json(["plan", NES, "--to", "gameboy,snes", "--against", SNES,
                                 "--diff", str(self.write(b, "b.json"))])
        keys = [(c["id"], c["profile"] or "", c["feature"] or "") for c in env["changes"]]
        self.assertEqual(keys, sorted(keys))
        for c in env["changes"]:
            if c["feature"] is not None:
                self.assertEqual((c["feature"], c["kind"]), ("block_mining", "changed"))
                self.assertIn(c["id"], ("gameboy", "snes"))
            else:
                self.assertEqual(c["kind"], "changed")
        self.assertEqual({c["id"] for c in env["changes"]}, {"gameboy", "snes"})
        self.assertIn(("gameboy", None), {(c["id"], c["feature"]) for c in env["changes"]})
        self.assertIn(("snes", None), {(c["id"], c["feature"]) for c in env["changes"]})
        self.assertTrue(all(c["kind"] == "changed" for c in env["changes"]))
        self.assertEqual(len(env["changes"]), 4, env["changes"])
        keys = [(c["id"], c["profile"] or "", c["feature"] or "") for c in env["changes"]]
        self.assertEqual(keys, sorted(keys)); self.assertTrue(env["changes"])


if __name__ == "__main__":
    unittest.main()
