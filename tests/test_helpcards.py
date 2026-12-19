"""Tests for G3 help cards, manifest identity checks and hub inspector wiring."""
from __future__ import annotations

import contextlib
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import jsonschema
import yaml

from dmk.conformance import pack_status
from dmk.helpcards import (TARGET_KEY_LEGENDS, build_help_card,
                           render_help_card_html)
from dmk.validator import validate_demake
from dmk.web import build_web_showcase
from dmk.wiki import build_wiki, check_wiki

REPO = Path(__file__).resolve().parent.parent
MIXED_TARGETS = REPO / "tests" / "fixtures" / "mixed-controls-targets"
MIXED_SHOWCASES = REPO / "tests" / "fixtures" / "mixed-controls-showcases"
SHIPPED_ROM = REPO / "showcases" / "agent-chat-gb" / "build" / "agent-chat-89.gb"
GB_CONFORMANCE = REPO / "targets" / "gameboy" / "conformance"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@contextlib.contextmanager
def mixed_controls_fixture(*, include_shipped: bool = False):
    """Yield (targets_dir, showcases_dir) for the mixed-controls test packs."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        targets = root / "targets"
        showcases = root / "showcases"
        if include_shipped:
            shutil.copytree(REPO / "targets", targets)
            shutil.copytree(REPO / "showcases", showcases)
        else:
            targets.mkdir()
            showcases.mkdir()
        shutil.copytree(MIXED_TARGETS / "mixed-pc", targets / "mixed-pc")
        shutil.copytree(MIXED_SHOWCASES / "mixed-controls-showcase",
                        showcases / "mixed-controls-showcase")
        show = showcases / "mixed-controls-showcase"
        (show / "build").mkdir(parents=True, exist_ok=True)
        shutil.copy2(SHIPPED_ROM, show / "build" / "mixed.gb")
        pack = targets / "mixed-pc"
        conformance = pack / "conformance"
        (conformance / "build").mkdir(parents=True, exist_ok=True)
        shutil.copy2(GB_CONFORMANCE / "source-spec.yaml",
                     conformance / "source-spec.yaml")
        plan_text = (GB_CONFORMANCE / "demake-plan.yaml").read_text(encoding="utf-8")
        plan_text = plan_text.replace("id: conformance-gameboy", "id: conformance-mixed-pc")
        plan_text = plan_text.replace('title: "Game Boy conformance skeleton"',
                                      'title: "Mixed-PC conformance skeleton"')
        plan_text = plan_text.replace("target_id: gameboy", "target_id: mixed-pc")
        _write(conformance / "demake-plan.yaml", plan_text)
        shutil.copy2(SHIPPED_ROM, conformance / "build" / "conformance.gb")
        for folder in (conformance, show):
            result = validate_demake(folder, targets_dir=targets)
            assert result.ok, (folder, result.errors)
        sha = hashlib.sha256((conformance / "build" / "conformance.gb").read_bytes()).hexdigest()
        result_path = conformance / "results" / "default.json"
        _write(result_path, json.dumps({
            "schema_version": "2.0", "target": "mixed-pc", "profile": None,
            "ok": True, "artifact_sha256": sha, "qa_run_id": "fixture-qa-001",
            "adapter": "emu_qa",
            "probes": {"builds": "pass", "boots": "pass", "input": "pass",
                       "draws": "pass", "save": "pass", "sound": "weak"},
        }, indent=2) + "\n")
        assert pack_status(pack)[0], pack_status(pack)
        yield targets, showcases


def _card(targets: Path, showcases: Path) -> tuple[dict, dict, dict, dict]:
    from dmk.validator import load_showcase_ir
    source, plan, platform = load_showcase_ir(showcases / "mixed-controls-showcase",
                                              targets_dir=targets)
    return source, plan, platform, build_help_card(source, plan, platform)


class HelpCardUnitTests(unittest.TestCase):
    def test_schema_is_draft_2020_12_and_closed(self) -> None:
        path = REPO / "schemas" / "help-card.schema.json"
        schema = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertFalse(schema["additionalProperties"])
        for name in ("controls", "key_legend", "quick_commands", "screens"):
            self.assertFalse(schema["properties"][name]["items"]["additionalProperties"])
            self.assertIn(name, schema["required"])

    def test_target_key_legends_are_pinned(self) -> None:
        self.assertIn("gameboy", TARGET_KEY_LEGENDS)
        self.assertIn("gbc", TARGET_KEY_LEGENDS)
        self.assertIn("snes", TARGET_KEY_LEGENDS)
        self.assertIs(TARGET_KEY_LEGENDS["gameboy"], TARGET_KEY_LEGENDS["gbc"])
        gb = {row["physical"]: row["target_input"] for row in TARGET_KEY_LEGENDS["gameboy"]}
        self.assertEqual(gb["KeyW"], "UP")
        self.assertEqual(gb["KeyX"], "A")
        self.assertEqual(gb["KeyZ"], "B")
        self.assertEqual(gb["Enter"], "START")
        self.assertEqual(gb["Tab"], "SELECT")
        self.assertIn("#gb-canvas has focus", next(
            row["note"] for row in TARGET_KEY_LEGENDS["gameboy"]
            if row["physical"] == "Tab"))
        snes = {row["physical"]: row["target_input"] for row in TARGET_KEY_LEGENDS["snes"]}
        self.assertEqual(snes["KeyS"], "Y")
        self.assertEqual(snes["KeyA"], "X")
        self.assertEqual(snes["KeyQ"], "L")
        self.assertEqual(snes["KeyE"], "R")

    def test_mixed_controls_card_matches_schema(self) -> None:
        with mixed_controls_fixture() as (targets, showcases):
            source, plan, platform, card = _card(targets, showcases)
            schema = json.loads((REPO / "schemas" / "help-card.schema.json").read_text())
            jsonschema.Draft202012Validator(schema).validate(card)
            self.assertEqual(card["schema_version"], "1.0")
            self.assertEqual(card["id"], plan["id"])
            self.assertEqual(card["title"], plan["title"])
            self.assertEqual(card["target_id"], plan["target_id"])
            self.assertEqual(card["target_name"], platform["name"])
            self.assertEqual(card["era"], platform["era"])
            self.assertEqual(card["wiki_url"], "wiki/platforms/mixed-pc.html")
            self.assertEqual(card["device_kind"], "mixed")
            self.assertEqual([c["input_type"] for c in card["controls"]],
                             ["button", "key", "pointer", "text"])
            self.assertEqual([c["input"] for c in card["controls"]],
                             ["A", "ENTER", "LEFT", "line"])
            self.assertFalse(any("replaces" in c for c in card["controls"]))
            self.assertEqual(card["quick_commands"], [
                {"command": "ENTER", "summary": "Submit command"},
                {"command": "text:line", "summary": "Type command line"},
            ])
            self.assertEqual(card["key_legend"], [
                {"physical": "Target input (no browser binding)",
                 "target_input": value,
                 "note": "Fallback legend for mixed-pc: no browser key mapping asserted"}
                for value in ("A", "ENTER", "LEFT", "line")
            ])
            self.assertEqual([s["id"] for s in card["screens"]], ["main"])

    def test_unrecognised_control_is_a_diagnostic_not_a_crash(self) -> None:
        platform = {"name": "Fixture", "era": "1989"}
        base = {"id": "x", "title": "X", "target_id": "gameboy",
                "screens": [{"id": "a", "title": "A", "purpose": "p"}]}
        for controls in ([{"action": "no input kind"}], []):
            plan = dict(base, controls=controls)
            with self.assertRaisesRegex(ValueError, "help card"):
                build_help_card({}, plan, platform)

    def test_single_type_device_kinds(self) -> None:
        source = {"name": "fixture"}
        platform = {"name": "Fixture", "era": "1989"}
        plan = {"id": "x", "title": "X", "target_id": "gameboy",
                "controls": [{"button": "A", "action": "jump"}],
                "screens": [{"id": "a", "title": "A", "purpose": "p"}]}
        self.assertEqual(build_help_card(source, plan, platform)["device_kind"], "gamepad")
        plan["controls"] = [{"key": "Enter", "action": "go"}]
        self.assertEqual(build_help_card(source, plan, platform)["device_kind"], "keyboard")
        plan["target_id"] = "snes"
        self.assertEqual(len(build_help_card(source, plan, platform)["key_legend"]),
                         len(TARGET_KEY_LEGENDS["snes"]))

    def test_render_help_card_html_escapes_and_links(self) -> None:
        with mixed_controls_fixture() as (targets, showcases):
            _source, _plan, _platform, card = _card(targets, showcases)
            card["title"] = '<img src=x onerror="boom">'
            page = render_help_card_html(card, showcase_slug="mixed-controls-showcase")
        self.assertIn('<main class="wiki-main"><article class="card help-card">',
                      page.replace("\n", ""))
        self.assertIn('<nav class="help-card-nav">', page)
        self.assertIn('href="../../index.html#mixed-controls-showcase"', page)
        self.assertIn('href="../platforms/mixed-pc.html"', page)
        self.assertIn('href="../../style.css"', page)
        self.assertIn("&lt;img src=x onerror=&quot;boom&quot;&gt;", page)
        self.assertNotIn("<img src=x", page)
        self.assertIn("<h2>Controls</h2>", page)
        self.assertIn("<h2>Key Legend</h2>", page)
        self.assertIn("<h2>Quick Commands</h2>", page)
        self.assertIn("<h2>Screens</h2>", page)


class MixedSiteTests(unittest.TestCase):
    def setUp(self) -> None:
        self._ctx = mixed_controls_fixture()
        self.targets, self.showcases = self._ctx.__enter__()
        self.site = self.targets.parent / "site"
        self.manifest = build_web_showcase(self.site, showcases_dir=self.showcases,
                                           targets_dir=self.targets)

    def tearDown(self) -> None:
        self._ctx.__exit__(None, None, None)

    def entry(self) -> dict:
        return next(e for e in self.manifest["showcases"]
                    if e["slug"] == "mixed-controls-showcase")

    def save_manifest(self) -> None:
        _write(self.site / "manifest.json", json.dumps(self.manifest, indent=2) + "\n")

    def check(self) -> list[str]:
        return check_wiki(self.site, targets_dir=self.targets,
                          showcases_dir=self.showcases)

    def test_manifest_enrichment_and_generated_card(self) -> None:
        entry = self.entry()
        self.assertEqual(entry["max_rom_kb"], 32)
        self.assertIsNone(entry["profile_id"])
        self.assertEqual(entry["help_cards_url"], "wiki/cards/mixed-controls-showcase.html")
        self.assertEqual(entry["help_card"]["device_kind"], "mixed")
        self.assertEqual(self.check(), [])
        page = (self.site / "wiki/cards/mixed-controls-showcase.html").read_text()
        self.assertIn('<article class="card help-card">', page)
        self.assertIn("Target input (no browser binding)", page)
        index = (self.site / "wiki/index.html").read_text()
        self.assertIn("Showcase Help Cards", index)
        self.assertIn('href="cards/mixed-controls-showcase.html"', index)
        result = build_wiki(self.site, targets_dir=self.targets,
                            showcases_dir=self.showcases, manifest=self.manifest)
        self.assertIn("wiki/cards/mixed-controls-showcase.html", result["pages"])
        self.assertEqual(self.check(), [])

    def test_legacy_manifest_without_profile_id_warns_and_backfills(self) -> None:
        # A pre-help-card manifest (no profile_id) is backfilled in place and
        # persisted, so a single rebuild makes the site strictly verifiable.
        manifest = json.loads(json.dumps(self.manifest))
        entry = next(e for e in manifest["showcases"]
                     if e["slug"] == "mixed-controls-showcase")
        entry.pop("profile_id")
        result = build_wiki(self.site, targets_dir=self.targets,
                            showcases_dir=self.showcases, manifest=manifest)
        self.assertTrue(any("legacy manifest entry missing profile_id" in w
                            for w in result["warnings"]), result["warnings"])
        self.assertTrue((self.site / "wiki/cards/mixed-controls-showcase.html").is_file())
        # build_wiki backfills the in-memory entry with the effective profile.
        self.assertIsNone(entry["profile_id"])
        # ...and persists the corrected manifest so check_wiki passes.
        on_disk = json.loads((self.site / "manifest.json").read_text(encoding="utf-8"))
        disk_entry = next(e for e in on_disk["showcases"]
                          if e["slug"] == "mixed-controls-showcase")
        self.assertIn("profile_id", disk_entry)
        self.assertEqual(self.check(), [])

    def test_unrebuilt_legacy_manifest_fails_check(self) -> None:
        # check_wiki on a manifest that was never rebuilt (still missing
        # profile_id) reports the stale entry as an error.
        manifest = json.loads(json.dumps(self.manifest))
        entry = next(e for e in manifest["showcases"]
                     if e["slug"] == "mixed-controls-showcase")
        entry.pop("profile_id")
        (self.site / "manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )
        errors = self.check()
        self.assertTrue(any("legacy manifest entry missing profile_id" in e for e in errors),
                        errors)

    def test_profile_id_disagreement_checks_without_missing_page(self) -> None:
        # A disagreeing profile_id skips the card (build does not emit its page)
        # and check_wiki reports the disagreement but never a "missing page".
        manifest = json.loads(json.dumps(self.manifest))
        entry = next(e for e in manifest["showcases"]
                     if e["slug"] == "mixed-controls-showcase")
        entry["profile_id"] = "unexpected-profile"
        result = build_wiki(self.site, targets_dir=self.targets,
                            showcases_dir=self.showcases, manifest=manifest)
        self.assertTrue(any("disagrees" in w for w in result["warnings"]), result["warnings"])
        self.assertNotIn("wiki/cards/mixed-controls-showcase.html", result["pages"])
        self.assertFalse((self.site / "wiki/cards/mixed-controls-showcase.html").exists())
        (self.site / "manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )
        errors = self.check()
        self.assertTrue(any("profile_id" in e for e in errors), errors)
        self.assertFalse(any("missing wiki page wiki/cards/mixed-controls-showcase.html"
                             in e for e in errors), errors)

    def test_tampered_card_payload_fails_check(self) -> None:
        entry = self.entry()
        entry["help_card"] = dict(entry["help_card"], title="Tampered")
        self.save_manifest()
        self.assertTrue(any("help_card disagrees" in e for e in self.check()))

    def test_invalid_card_payload_fails_schema(self) -> None:
        entry = self.entry()
        entry["help_card"] = dict(entry["help_card"])
        entry["help_card"]["device_kind"] = "super-mixed"
        self.save_manifest()
        errors = self.check()
        self.assertTrue(any("schema error" in e for e in errors), errors)

    def test_wrong_card_url_fails_check(self) -> None:
        self.entry()["help_cards_url"] = "wiki/cards/other.html"
        self.save_manifest()
        self.assertTrue(any("help_cards_url" in e for e in self.check()))

    def test_broken_rom_url_fails_check(self) -> None:
        self.entry()["rom_url"] = "roms/missing/missing.gb"
        self.save_manifest()
        errors = self.check()
        self.assertTrue(any("rom_url is not a file" in e for e in errors), errors)

    def test_unsafe_rom_url_fails_check(self) -> None:
        self.entry()["rom_url"] = "../../outside.gb"
        self.save_manifest()
        self.assertTrue(self.check())

    def test_broken_contact_sheet_url_fails_check(self) -> None:
        self.entry()["contact_sheet_url"] = "qa/missing/sheet.png"
        self.save_manifest()
        errors = self.check()
        self.assertTrue(any("contact_sheet_url is not a file" in e for e in errors), errors)

    def test_deleted_card_page_fails_check(self) -> None:
        (self.site / "wiki/cards/mixed-controls-showcase.html").unlink()
        errors = self.check()
        self.assertTrue(any("wiki/cards/mixed-controls-showcase.html" in e for e in errors),
                        errors)


class HubWiringStaticTests(unittest.TestCase):
    def test_print_and_card_styles_present(self) -> None:
        css = (REPO / "web" / "style.css").read_text()
        for fragment in ("@media print", ".wiki-main", ".help-card",
                         ".help-card-nav", "break-inside: avoid",
                         "#hub-wiki-search", ".search-container"):
            self.assertIn(fragment, css)

    def test_showcase_js_controls_and_help_button(self) -> None:
        js = (REPO / "web" / "showcase.js").read_text()
        for fragment in ("btn-help-card", "encodeURI(sc.help_cards_url)",
                         "<th>Input</th><th>Type</th><th>Action</th>",
                         "Modern Core Loop", 'ui_paradigm === "text_grid"',
                         'ui_paradigm === "block_form"', "Not specified",
                         "audio channel(s)", "sc.max_rom_kb ?? 0"):
            self.assertIn(fragment, js)
        self.assertNotIn("Replaces", js)

    def test_index_has_help_button_and_ticket5_hooks(self) -> None:
        html_text = (REPO / "web" / "index.html").read_text()
        self.assertIn('<a id="btn-help-card" class="btn hidden" href="#">Help Card</a>', html_text)
        self.assertIn('class="emu-toolbar"', html_text)
        self.assertIn('id="hub-wiki-search"', html_text)
        self.assertIn('data-index-url="wiki/search-index.json"', html_text)
        self.assertIn('<script src="./wiki-search.js"></script>', html_text)
        self.assertIn('id="nav-wiki"', html_text)


if __name__ == "__main__":
    unittest.main()
