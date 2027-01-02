import contextlib, copy, hashlib, io, json, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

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


def plan_row(env, rid):
    return [r for r in env["rows"] if r["id"] == rid]


def work_by_id(row):
    return {w["id"]: w for w in row["work"]}


def copy_showcase(src, dst, edit=None):
    shutil.copytree(ROOT / src, dst)
    if edit:
        edit(Path(dst))
    return Path(dst)


def edit_yaml(path, old, new):
    text = path.read_text()
    assert old in text, old
    path.write_text(text.replace(old, new, 1))


class PlanTests(unittest.TestCase):
    def test_forward_target_only_and_reverse_source_only(self):
        code, env, err = run_json(["plan", NES, "--to", "snes", "--against", SNES])
        self.assertEqual(code, 1, env); self.assertEqual(err, ""); self.assertFalse(env["ok"])
        self.assertEqual(env["operation"], "plan")
        self.assertEqual(set(env), {"version", "operation", "ok", "source", "rows", "errors", "warnings", "changes"})
        row = env["rows"][0]
        self.assertEqual(row["status"], "listed"); self.assertEqual(row["profile"], None)
        comp = row["comparison"]
        self.assertEqual(set(comp), {"revision", "controls"})
        self.assertEqual(comp["revision"], env["rows"][0]["comparison"]["revision"])
        snes_env = run_json(["inspect", SNES, "--to", "snes"])[1]
        self.assertEqual(comp["revision"], snes_env["source"]["revision"])
        self.assertEqual(comp["controls"], snes_env["source"]["controls"])
        kinds = {}
        for w in row["work"]:
            self.assertEqual(set(w), {"id", "relation", "from", "to", "review"})
            kinds[w["relation"]] = kinds.get(w["relation"], 0) + 1
        self.assertEqual(kinds, {"shared": 13, "target_only": 5})
        self.assertEqual([w["id"] for w in row["work"]], sorted(w["id"] for w in row["work"]))
        ws = work_by_id(row)
        for fid in ("crafting_stations", "tool_tiers"):
            self.assertEqual(ws[fid]["relation"], "target_only")
            self.assertIsNone(ws[fid]["from"]); self.assertIsNotNone(ws[fid]["to"])
            self.assertEqual(ws[fid]["review"][0], "definition")
            self.assertIn("core_drop", ws[fid]["review"])
        self.assertEqual(ws["gravity_blocks"]["review"], ["definition", "decision", "controls"])
        self.assertNotIn("core_drop", ws["gravity_blocks"]["review"])
        self.assertEqual(ws["block_mining"]["review"], ["decision", "controls"])
        self.assertTrue(row["next"].startswith("review "))
        first = row["work"][0]
        self.assertEqual(row["next"], f"review {first['id']}: {first['review'][0]}")
        self.assertEqual(first["id"], "block_mining")
        # shared definitions have equal definitions and carry both rationales
        self.assertEqual(ws["procedural_terrain"]["from"]["definition"], ws["procedural_terrain"]["to"]["definition"])
        self.assertEqual(ws["procedural_terrain"]["from"]["disposition"]["feature_id"], "procedural_terrain")

        code, rev, err = run_json(["plan", SNES, "--to", "nes", "--against", NES])
        self.assertEqual(code, 1, rev); self.assertEqual(err, "")
        kinds = {}
        for w in rev["rows"][0]["work"]:
            kinds[w["relation"]] = kinds.get(w["relation"], 0) + 1
        self.assertEqual(kinds, {"shared": 13, "source_only": 5})
        ws = work_by_id(rev["rows"][0])
        for fid in ("crafting_stations", "tool_tiers"):
            self.assertEqual(ws[fid]["relation"], "source_only")
            self.assertIsNone(ws[fid]["to"]); self.assertIn("core_drop", ws[fid]["review"])

    def test_self_comparison_passes_exit0(self):
        code, env, err = run_json(["plan", NES, "--to", "nes", "--against", NES])
        self.assertEqual(code, 0, env); self.assertEqual(err, ""); self.assertTrue(env["ok"])
        row = env["rows"][0]
        self.assertEqual(len(row["work"]), 13)
        self.assertTrue(all(w["relation"] == "shared" and w["review"] == [] for w in row["work"]))
        self.assertEqual(row["next"], "no structural differences")
        self.assertEqual(row["comparison"]["controls"], env["source"]["controls"])

    def test_unchanged_controls_and_shared_without_difference(self):
        with tempfile.TemporaryDirectory() as d:
            alt = copy_showcase(NES, Path(d) / "alt", lambda p: p.joinpath("demake-plan.yaml").write_text(
                p.joinpath("demake-plan.yaml").read_text()))
            code, env, _ = run_json(["plan", NES, "--to", "nes", "--against", str(alt)])
            self.assertEqual(code, 0, env)

    def test_changed_definition_same_id(self):
        with tempfile.TemporaryDirectory() as d:
            def edit(p):
                edit_yaml(p / "source-spec.yaml", "Breaks targeted solid blocks and adds harvested items to player inventory.",
                          "Breaks targeted solid blocks and adds harvested items directly to the hotbar.")
            alt = copy_showcase(NES, Path(d) / "alt", edit)
            code, env, _ = run_json(["plan", NES, "--to", "nes", "--against", str(alt)])
            self.assertEqual(code, 1, env)
            ws = work_by_id(env["rows"][0])
            self.assertEqual(ws["block_mining"]["relation"], "changed")
            self.assertEqual(ws["block_mining"]["review"][0], "definition")
            self.assertNotIn("definition", ws["block_placement"]["review"])
            self.assertEqual(env["rows"][0]["next"], "review block_mining: definition")

    def test_dropped_core_marked_core_drop(self):
        with tempfile.TemporaryDirectory() as d:
            def edit(p):
                plan = p / "demake-plan.yaml"
                text = plan.read_text()
                i = text.index("feature_id: hotbar_inventory")
                j = text.index("action:", i)
                k = text.index("rationale:", i)
                text = text[:j] + "action: drop\n    " + text[k:]
                plan.write_text(text)
            alt = copy_showcase(NES, Path(d) / "alt", edit)
            code, env, _ = run_json(["plan", NES, "--to", "nes", "--against", str(alt)])
            self.assertEqual(code, 1, env)
            ws = work_by_id(env["rows"][0])
            self.assertEqual(ws["hotbar_inventory"]["review"], ["decision", "core_drop"])
            self.assertEqual(ws["hotbar_inventory"]["relation"], "shared")
            self.assertIn("hotbar_inventory", ws)
            self.assertNotEqual(ws["hotbar_inventory"]["from"]["disposition"]["action"], "drop")
            self.assertEqual(ws["hotbar_inventory"]["to"]["disposition"]["action"], "drop")
            self.assertTrue(all("core_drop" not in w["review"] for k, w in ws.items()
                                if k != "hotbar_inventory"))

    def test_rationale_differs_same_action(self):
        with tempfile.TemporaryDirectory() as d:
            def edit(p):
                edit_yaml(p / "demake-plan.yaml",
                          "Deterministic LCG heightmap + trees + stone + ore + bedrock fits in under 1 KB of the 2 KB CPU RAM.",
                          "A different rationale that keeps the same action.")
            alt = copy_showcase(NES, Path(d) / "alt", edit)
            code, env, _ = run_json(["plan", NES, "--to", "nes", "--against", str(alt)])
            self.assertEqual(code, 1, env)
            ws = work_by_id(env["rows"][0])
            self.assertEqual(ws["procedural_terrain"]["review"], ["decision"])
            self.assertEqual([w["id"] for w in env["rows"][0]["work"] if w["review"]], ["procedural_terrain"])

    def test_ab_control_swap_flags_every_item(self):
        with tempfile.TemporaryDirectory() as d:
            def edit(p):
                plan = p / "demake-plan.yaml"
                import yaml
                doc = yaml.safe_load(plan.read_text())
                controls = doc["controls"]
                for c in controls:
                    if c.get("button") == "A" and "Jump" in c.get("action", ""):
                        c["button"] = "B"
                    elif c.get("button") == "B" and "hotbar" in c.get("action", ""):
                        c["button"] = "A"
                doc["controls"] = controls
                plan.write_text(yaml.safe_dump(doc, sort_keys=False))
            alt = copy_showcase(SNES, Path(d) / "alt", edit)
            code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", str(alt)])
            self.assertEqual(code, 1, env)
            row = env["rows"][0]
            self.assertTrue(row["work"])
            for w in row["work"]:
                self.assertIn("controls", w["review"], w["id"])

    def test_controls_reordered_is_not_equal(self):
        with tempfile.TemporaryDirectory() as d:
            def edit(p):
                plan = p / "demake-plan.yaml"
                import yaml
                doc = yaml.safe_load(plan.read_text())
                doc["controls"] = list(reversed(doc["controls"]))
                plan.write_text(yaml.safe_dump(doc, sort_keys=False))
            alt = copy_showcase(NES, Path(d) / "alt", edit)
            code, env, _ = run_json(["plan", NES, "--to", "nes", "--against", str(alt)])
            self.assertEqual(code, 1, env)
            self.assertTrue(all("controls" in w["review"] for w in env["rows"][0]["work"]))

    def test_omitted_core_in_named_comparison(self):
        with tempfile.TemporaryDirectory() as d:
            def edit(p):
                plan = p / "demake-plan.yaml"
                text = plan.read_text()
                i = text.index("feature_id: voxel_world_3d")
                j = text.index("action:", i)
                text = text[:j] + "action: drop\n    " + text[text.index("rationale:", i):]
                plan.write_text(text)
            alt = copy_showcase(SNES, Path(d) / "alt", edit)
            code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", str(alt)])
            self.assertEqual(code, 1, env)
            ws = work_by_id(env["rows"][0])
            # source (NES) and SNES share voxel_world_3d definitions; only a dropped core
            # on a comparison-side core item produces core_drop
            self.assertIn(ws["voxel_world_3d"]["relation"], ("shared", "changed"))
            core_items = [k for k, w in ws.items() if w["to"] and w["to"]["definition"].get("priority") == "core"]
            for k in core_items:
                if ws[k]["to"]["disposition"]["action"] == "drop":
                    self.assertIn("core_drop", ws[k]["review"])
            self.assertTrue(any("core_drop" in w["review"] for w in ws.values()), ws)

    def test_unlisted_ineligible_missing_rows_keep_work_empty(self):
        code, env, err = run_json(["plan", NES, "--to", "snes,sms,gameboy,tty-asr33",
                                   "--against", SNES])
        self.assertEqual(code, 1, env); self.assertEqual(err, "")
        rows = {r["id"]: r for r in env["rows"]}
        self.assertEqual([r["id"] for r in env["rows"]], ["snes", "sms", "gameboy", "tty-asr33"])
        self.assertTrue(rows["snes"]["work"]); self.assertIsNotNone(rows["snes"]["comparison"])
        self.assertEqual(rows["sms"]["status"], "missing"); self.assertEqual(rows["sms"]["work"], [])
        self.assertIsNone(rows["sms"]["comparison"])
        self.assertEqual(rows["tty-asr33"]["status"], "ineligible"); self.assertEqual(rows["tty-asr33"]["work"], [])
        self.assertIsNone(rows["tty-asr33"]["comparison"])
        # gameboy requested but not covered by the comparison: unmapped
        gb = rows["gameboy"]
        self.assertEqual(gb["status"], "listed")
        self.assertIsNone(gb["comparison"])
        self.assertTrue(gb["work"])
        for w in gb["work"]:
            self.assertEqual(w["relation"], "unmapped")
            self.assertEqual(w["review"], ["definition", "decision", "controls"])
            self.assertIsNone(w["to"]); self.assertIsNotNone(w["from"])

    def test_comparison_valid_for_unlisted_or_ineligible_requested_destination(self):
        # a comparison for a requested destination that resolves to a non-ROM pack row
        # stays invalid only if the bundle itself fails; row eligibility is checked first
        code, env, _ = run_json(["plan", NES, "--to", "nes", "--against", NES])
        self.assertEqual(code, 0, env)
        # unrequested comparison machine is a usage error
        code, env, _ = run_json(["plan", NES, "--to", "tty-asr33", "--against", NES])
        self.assertEqual(code, 2, env)
        self.assertEqual(env["errors"], ["AGAINST[1]: target not requested"])

    def test_bad_against_bundles_exit2(self):
        code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", "showcases/missing-snes"])
        self.assertEqual(code, 2, env); self.assertIsNone(env["source"]); self.assertEqual(env["rows"], [])
        code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", SNES, "--against", SNES])
        self.assertEqual(code, 2, env)
        code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", "showcases/agent-chat-gb"])
        self.assertEqual(code, 2, env)
        code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", NES])
        self.assertEqual(code, 2, env)
        code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", FIXTURE.name])
        self.assertEqual(code, 2, env)
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad"; bad.mkdir()
            (bad / "source-spec.yaml").write_text("id: [broken")
            code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", str(bad)])
            self.assertEqual(code, 2, env)
            self.assertIn("invalid showcase", env["errors"][0])
            self.assertTrue(env["errors"][0].startswith("AGAINST[1]: ") or "AGAINST[1]" in env["errors"][0])
            # comparison whose own pack is absent from chosen targets root
            empty = Path(d) / "empty"; empty.mkdir()
            code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", SNES,
                                     "--targets-dir", str(empty)])
            self.assertEqual(code, 2, env); self.assertTrue(any("invalid showcase" in e for e in env["errors"]) or env["errors"] == ["source: invalid showcase"])
            # comparison bundle is valid but its own pack is unlisted -> invalid comparison
            # symlink rejected before resolving
            link = Path(d) / "link"; link.symlink_to(ROOT / SNES)
            code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", str(link)])
            self.assertEqual(code, 2, env)
            broken = Path(d) / "broken"; broken.symlink_to(Path(d) / "nope")
            code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", str(broken)])
            self.assertEqual(code, 2, env); self.assertIn("broken", env["errors"][0])
            real = Path(d) / "real"; real.mkdir()
            code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", str(real), "--against", str(real)])
            self.assertEqual(code, 2, env)

    def test_repeated_scalar_flags_and_dossier_against_exit2(self):
        for extra in (["--dossier", "--dossier"], ["--to", "nes"],
                      ["--targets-dir", "targets", "--targets-dir", "targets"]):
            code, _, _ = run(["plan", NES, "--to", "nes"] + extra)
            self.assertEqual(code, 2, extra)
        code, out, _ = run(["plan", NES, "--to", "nes", "--json", "--json"])
        self.assertEqual(code, 2); self.assertIn("repeated flag --json", out)
        code, env, _ = run_json(["plan", str(FIXTURE), "--dossier", "--to", "gameboy", "--against", NES])
        self.assertEqual(code, 2, env)
        code, env, _ = run_json(["plan", FIXTURE.name, "--dossier", "--to", "gameboy", "--against", SNES])
        self.assertEqual(code, 2, env)
        code, _, _ = run(["plan", NES, "--to", "nes", "--diff", FIXTURE.name, "--diff", FIXTURE.name])
        self.assertEqual(code, 2)
        code, _, _ = run(["plan", NES, "--to", "nes", "--against", SNES])
        self.assertEqual(code, 2)

    def test_dossier_plan_unmapped_and_controls(self):
        code, env, err = run_json(["plan", str(FIXTURE), "--dossier", "--to", "gameboy,snes"])
        self.assertEqual(code, 1, env); self.assertEqual(err, "")
        self.assertEqual(env["source"]["form"], "external-dossier")
        for row in env["rows"]:
            self.assertEqual(row["status"], "listed"); self.assertIsNone(row["comparison"])
            self.assertEqual([w["id"] for w in row["work"]], ["count", "reset"])
            for w in row["work"]:
                self.assertEqual(w["relation"], "unmapped"); self.assertIsNone(w["to"])
                self.assertIsNotNone(w["from"]); self.assertEqual(w["review"], ["definition", "decision", "controls"])
                self.assertNotIn("core_drop", w["review"])
            self.assertEqual(row["next"], "review count: definition")
        self.assertEqual(env["rows"][0]["work"], env["rows"][1]["work"])
        # dossier plan --diff: identical prior -> no changes; edited rationale -> one record
        code, out, _ = run(["plan", str(FIXTURE), "--dossier", "--to", "gameboy", "--json"])
        prior = json.loads(out)
        prior["source"]["features"][0]["disposition"] = {"action": "keep", "feature_id": "count", "rationale": "x"}
        prior["rows"][0]["work"][0]["from"]["disposition"] = prior["source"]["features"][0]["disposition"]
        with tempfile.TemporaryDirectory() as d:
            pp = Path(d) / "p.json"; pp.write_text(json.dumps(prior))
            code, env2, err = run_json(["plan", str(FIXTURE), "--dossier", "--to", "gameboy", "--diff", str(pp)])
        self.assertEqual(code, 1, env2); self.assertEqual(err, "")
        self.assertEqual(env2["changes"], [{"id": "gameboy", "profile": None, "feature": "count", "kind": "changed"}])

    def test_root_normalization_against_and_prior(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "prior.json"
            argv = ["plan", str(ROOT / NES), "--to", "snes", "--against", str(ROOT / SNES), "--json"]
            code, text, err = run(argv)
            out.write_text(text)
            code2, text2, _ = run(["plan", str(ROOT / NES), "--to", "snes", "--against", str(ROOT / SNES),
                                   "--diff", str(out), "--json"])
            self.assertEqual(err, "")
            code3, text3, _ = run(["plan", str(ROOT / NES), "--to", "snes", "--against",
                                   "showcases/blockcraft-snes", "--against", str(ROOT / SNES), "--json"])
            self.assertEqual(code3, 2); self.assertNotIn(str(ROOT), text3)
            bad = Path(d) / "bad"; bad.mkdir()
            code4, text4, _ = run(["plan", "showcases/blockcraft-nes", "--to", "snes",
                                   "--against", str(bad), "--json"])
            env = json.loads(text4)
            self.assertEqual(code4, 2, env); self.assertTrue(any("invalid showcase" in e for e in env["errors"]))
            self.assertNotIn(str(ROOT), text4)
            code_ok, env_ok, _ = run_json(["plan", NES, "--to", "snes", "--against", SNES])
            self.assertEqual(code_ok, 1); self.assertEqual(env_ok["rows"][0]["status"], "listed")
            code5, text5, _ = run(["plan", "showcases/blockcraft-nes", "--to", "snes",
                                   "--against", str(bad), "--json"])
            self.assertEqual(code5, 2); self.assertTrue(env["errors"])
            self.assertNotIn(str(ROOT), text5)
            code6, text6, _ = run(["plan", "showcases/blockcraft-nes", "--to", "snes",
                                   "--against", SNES, "--diff", str(ROOT / "missing-prior.json"), "--json"])
            env = json.loads(text6)
            self.assertEqual(code6, 2); self.assertEqual(env["errors"], ["PRIOR: missing"])
            self.assertNotIn(str(ROOT), text6)

    def test_zero_writes_and_stderr(self):
        def digest(root):
            return {str(x.relative_to(root)): hashlib.sha256(x.read_bytes()).hexdigest()
                    for x in sorted(Path(root).rglob("*")) if x.is_file()}
        before = digest(ROOT / "showcases")
        code, out, err = run(["plan", NES, "--to", "snes", "--against", SNES, "--json"])
        self.assertEqual(code, 1); self.assertEqual(err, ""); self.assertEqual(out.count("\n"), 1)
        self.assertEqual(before, digest(ROOT / "showcases"))
        code, out, err = run(["plan", NES, "--to", "nes", "--against", NES, "--json"])
        self.assertEqual(err, ""); self.assertEqual(code, 0); self.assertTrue(json.loads(out)["rows"])
        self.assertEqual(code, 0)
        code, out, err = run(["plan", NES, "--to", "nes"])
        self.assertEqual(code, 1); self.assertIn("nes", out); self.assertIn("review ", out)
        self.assertEqual(err, "warning: pack nes: unsupported art format\n")

    def test_docs_plan_commands(self):
        text = (ROOT / "docs/CONSOLE-PORT.md").read_text()
        for cmd in (
            "python3 -B -m dmk port plan showcases/blockcraft-nes --to snes --against showcases/blockcraft-snes --json > \"$OUT/prior.json\"",
            "python3 -B -m dmk port plan showcases/blockcraft-nes --to snes --against showcases/blockcraft-snes --diff \"$OUT/prior.json\" --json",
            "python3 -B -m dmk port plan showcases/blockcraft-snes --to nes --against showcases/blockcraft-nes --json",
            "python3 -B -m dmk port plan showcases/blockcraft-nes --to nes --against showcases/blockcraft-nes --json",
        ):
            self.assertIn(cmd, text)
        self.assertLessEqual(len(text.splitlines()), 300)

    def test_one_sided_items_flag_decision(self):
        code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", SNES])
        self.assertEqual(code, 1, env)
        for w in env["rows"][0]["work"]:
            if w["relation"] == "target_only":
                self.assertIn("decision", w["review"], w["id"])
        code, env, _ = run_json(["plan", SNES, "--to", "nes", "--against", NES])
        for w in env["rows"][0]["work"]:
            if w["relation"] == "source_only":
                self.assertIn("decision", w["review"], w["id"])

    def test_load_comparisons_multi_profile_and_duplicate(self):
        from dmk.port import plan as plan_mod
        record = {"id": "blockcraft", "machine": "snes", "profiles": ["pal", "ntsc"],
                  "features": [], "controls": []}
        with mock.patch.object(plan_mod, "_check_tree"), \
             mock.patch.object(plan_mod.inventory, "load_source",
                               return_value=(record, [], [])), \
             mock.patch.object(plan_mod, "_pack_valid", return_value=True):
            found, _ = plan_mod.load_comparisons([("AGAINST[1]", Path("x"))],
                                                 "blockcraft", Path("targets"), ["snes"])
            self.assertEqual(set(found), {("snes", "pal"), ("snes", "ntsc")})
            with self.assertRaises(plan_mod.ComparisonError):
                plan_mod.load_comparisons([("AGAINST[1]", Path("x")),
                                           ("AGAINST[2]", Path("y"))],
                                          "blockcraft", Path("targets"), ["snes"])

    def test_human_output_shows_missing_decisions_and_changes(self):
        code, out, err = run(["plan", NES, "--to", "snes", "--against", SNES])
        self.assertEqual(code, 1)
        self.assertIn("missing decision:", out)
        with tempfile.TemporaryDirectory() as d:
            pp = Path(d) / "p.json"
            code, out2, _ = run(["plan", NES, "--to", "snes", "--against", SNES, "--json"])
            pp.write_text(out2)
            code, out3, _ = run(["plan", NES, "--to", "snes", "--against", SNES,
                                 "--diff", str(pp)])
            self.assertNotIn("change:", out3)
            # identical prior: no changes; a doctored prior must surface changes
            doc = json.loads(out2)
            doc["source"]["rights"] = "different-rights"
            pp.write_text(json.dumps(doc))
            code, out4, _ = run(["plan", NES, "--to", "snes", "--against", SNES,
                                 "--diff", str(pp)])
            self.assertIn("change: snes", out4)

    def test_valid_comparison_for_unlisted_destination_warns(self):
        # Comparison bundle loads fine; the destination row itself is unlisted.
        row = {"id": "snes", "profile": None, "status": "unlisted", "reason": "no_receipt",
               "next": "obtain passing conformance", "capabilities": None,
               "sdk": "not_measured", "build": "not_measured", "gameplay": "not_measured", "work": []}
        with mock.patch.object(cli.targets_mod, "inspect_targets",
                               return_value=([dict(row)], [])):
            code, env, _ = run_json(["plan", NES, "--to", "snes", "--against", SNES])
        self.assertEqual(code, 1, env)
        self.assertEqual(env["rows"][0]["status"], "unlisted"); self.assertEqual(env["rows"][0]["work"], []); self.assertIsNone(env["rows"][0]["comparison"])
        self.assertTrue(any("could not be used" in w for w in env["warnings"]), env["warnings"])

    def test_inspect_unchanged_rows_lack_comparison(self):
        code, env, _ = run_json(["inspect", NES, "--to", "nes"])
        self.assertEqual(code, 0); self.assertNotIn("comparison", env["rows"][0])
        code, env, _ = run_json(["plan", NES, "--to", "nes"])
        self.assertEqual(code, 1, env)
        row = env["rows"][0]
        self.assertIsNone(row["comparison"])
        for w in row["work"]:
            self.assertEqual(w["relation"], "unmapped")
            self.assertEqual(w["review"], ["definition", "decision", "controls"])


if __name__ == "__main__":
    unittest.main()
