"""Stage-4 wiki guide, catalogue and timeline tests (roadmap G4-G6)."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from dmk.web import build_web_showcase
from dmk.wiki import (WIKI_STAGE, _load_catalog, _qa_qualifies, _timeline_rows,
                      build_wiki, check_wiki)

REPO = Path(__file__).resolve().parent.parent
DOC = REPO / "docs" / "wiki"
CATALOG = DOC / "catalog.yaml"


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dst)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _roadmap_ids() -> list[str]:
    text = (REPO / "docs" / "ROADMAP.md").read_text(encoding="utf-8")
    part = text.split("## Part 1", 1)[1].split("## Part 2", 1)[0]
    ids: list[str] = []
    for line in part.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not cells or cells[0].lower() == "id" or all(
                re.fullmatch(r":?-{1,}:?", c) for c in cells):
            continue
        parts = [p.strip().strip("`").strip() for p in cells[0].split("/")]
        prefix = parts[0].rsplit("-", 1)[0] if "-" in parts[0] else parts[0]
        ids.extend(f"{prefix}{p}" if p.startswith("-") else p for p in parts)
    return ids


class CatalogTests(unittest.TestCase):
    def test_stage_and_roadmap_ids(self) -> None:
        self.assertEqual(WIKI_STAGE, 4)
        expected = _roadmap_ids()
        self.assertEqual(len(expected), 82)
        self.assertEqual(len(set(expected)), 82)
        catalog = _load_catalog()
        self.assertEqual([e["id"] for e in catalog], expected)

    def test_years_waves_statuses_and_pc_profiles(self) -> None:
        catalog = _load_catalog()
        by_id = {e["id"]: e for e in catalog}
        pairs = [(e["year"], e["id"]) for e in catalog]
        self.assertTrue(all(type(year) is int for year, _ in pairs))
        self.assertEqual(min(pairs), (1950, "tty-baudot"))
        for ident, decade in (("tty-baudot", "1950s"), ("lineprinter", "1960s"),
                              ("rt11", "1970s"), ("rsx11", "1970s")):
            self.assertEqual(by_id[ident]["year_label"], decade)
            self.assertEqual(by_id[ident]["year"], int(decade[:4]))
        self.assertNotIn("year_label", by_id["snes"])
        for ident, wave, notes in (("pc-gui16", "3", "owner call D3"),
                                   ("ps1", "stretch", "owner call D5"),
                                   ("n64", "stretch", "owner call D5"),
                                   ("saturn", "stretch", "owner call D5")):
            self.assertEqual(by_id[ident]["wave"], wave)
            self.assertEqual(by_id[ident]["notes"], notes)
        for ident in ("bsd-211", "bsd-43"):
            self.assertEqual(by_id[ident]["status"], "blocked")
            self.assertIn("Blocked:", by_id[ident]["defining_limits"])
        for ident in ("gameboy", "snes", "gbc"):
            self.assertEqual(by_id[ident]["status"], "shipped")
        for entry in catalog:
            if entry["id"].startswith("pc-"):
                self.assertEqual(entry["pack_id"], "dos")
                self.assertEqual(entry["profile_id"], entry["id"])
                self.assertEqual(entry["toolchain"], "OpenWatcom v2")
                self.assertEqual(entry["qa_emulator"], "DOSBox-X")
        self.assertEqual(by_id["tty-asr33"]["qa_emulator"], "terminal")
        self.assertEqual(by_id["unix-v6"]["qa_emulator"], "SIMH")
        self.assertIsNone(by_id["unix-v6"]["toolchain"])

    def test_guide_headings_and_cli_flags(self) -> None:
        guide = (DOC / "add-target.md").read_text(encoding="utf-8")
        for heading in ("Prerequisites", "1. Scaffold with dmk new-target",
                        "2. Fill platform.yaml and SOURCES.md",
                        "3. Implement conformance probes",
                        "4. Verify toolchain and listing"):
            self.assertIn(f"## {heading}", guide)
        for flag in ("--paradigm", "--artifact", "--profiles", "--into",
                     "--targets-dir", "--download", "--containers", "--qa", "--json"):
            self.assertIn(flag, guide)
        glossary = (DOC / "glossary.md").read_text(encoding="utf-8")
        headings = re.findall(r"^## (.+)$", glossary, re.M)
        self.assertEqual(headings, ["artifact", "conformance", "cut sheet",
                                    "disposition", "era replacement", "listed pack",
                                    "profile", "target pack", "ui_paradigm", "verifier"])


class _Site(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.targets = self.root / "targets"
        self.showcases = self.root / "showcases"
        self.site = self.root / "site"
        self.catalog_path = self.root / "catalog.yaml"
        self.targets.mkdir()
        self.showcases.mkdir()
        self.site.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def pack(self, ident: str) -> None:
        _copy(REPO / "targets" / ident, self.targets / ident)

    def showcase(self, slug: str) -> None:
        _copy(REPO / "showcases" / slug, self.showcases / slug)

    def catalog(self, *entries: dict) -> None:
        _write(self.catalog_path, yaml.safe_dump(list(entries), sort_keys=False))

    def web(self) -> dict:
        return build_web_showcase(self.site, targets_dir=self.targets,
                                  showcases_dir=self.showcases)

    def build(self) -> dict:
        manifest = json.loads((self.site / "manifest.json").read_text(encoding="utf-8"))
        return build_wiki(self.site, targets_dir=self.targets,
                          showcases_dir=self.showcases, manifest=manifest,
                          catalog_path=self.catalog_path)

    def check(self) -> list[str]:
        return check_wiki(self.site, targets_dir=self.targets,
                          showcases_dir=self.showcases, catalog_path=self.catalog_path)

    def timeline(self) -> str:
        return (self.site / "wiki" / "timeline.html").read_text(encoding="utf-8")

    def entry(self, ident: str, **overrides) -> dict:
        entry = {"id": ident, "machine": "Test machine", "year": 1989, "wave": "1",
                 "defining_limits": "test limits", "status": "planned"}
        entry.update(overrides)
        return entry


class GeneratedSiteTests(_Site):
    def test_all_routes_and_no_unbuilt_timeline_links(self) -> None:
        self.pack("gameboy")
        self.pack("snes")
        self.showcase("blockcraft-gb")
        self.showcase("blockcraft-snes")
        self.catalog(self.entry("gameboy", status="shipped"),
                     self.entry("snes", status="shipped"))
        self.web()
        self.assertEqual(self.build()["warnings"], [])
        self.assertEqual(self.check(), [])
        page = self.timeline()
        for heading in ("Year", "Target / Pack", "Machine", "Defining Limits",
                        "Status", "Links"):
            self.assertIn(f"<th>{heading}</th>", page)
        self.assertIn("not a live verification run", page)
        for target in re.findall(r'href="([^"]+)"', page):
            self.assertTrue((self.site / "wiki" / target).is_file(), target)
        for ticket_five in ("search-index.json", "wiki-search.js"):
            self.assertNotIn(ticket_five, (self.site / "wiki" / "index.html").read_text(
                encoding="utf-8"))

    def test_listed_pack_without_showcase_and_stale_status(self) -> None:
        self.pack("gameboy")
        self.catalog(self.entry("gbc", status="listed", pack_id="gameboy"))
        self.web()
        warnings = self.build()["warnings"]
        self.assertEqual(warnings, [])
        self.assertIn("Listed pack; showcase/QA not evidenced", self.timeline())
        self.catalog(self.entry("gbc", status="shipped", pack_id="gameboy"))
        self.assertIn("stale catalog status", " ".join(self.build()["warnings"]))
        self.assertTrue(any("stale catalog status" in e for e in self.check()))
        self.catalog(self.entry("gbc", status="listed"))
        self.assertIn("stale catalog status", " ".join(self.build()["warnings"]))
        self.assertTrue(any("stale catalog status" in e for e in self.check()))

    def test_underclaimed_shipped_pack_renders_shipped_without_failure(self) -> None:
        self.pack("gameboy")
        self.showcase("blockcraft-gb")
        self.catalog(self.entry("gameboy", status="listed"))
        self.web()
        self.assertEqual(self.build()["warnings"], [])
        self.assertIn("<td>Shipped</td>", self.timeline())
        self.assertEqual(self.check(), [])

    def test_profile_id_without_pack_id_fails(self) -> None:
        self.pack("gameboy")
        self.catalog(self.entry("pc-mda", status="planned", profile_id="pc-mda"))
        self.web()
        self.assertTrue(any("requires an explicit pack_id" in w
                            for w in self.build()["warnings"]))
        self.assertTrue(any("requires an explicit pack_id" in e for e in self.check()))

    def test_dos_planned_profile_rules(self) -> None:
        # A synthetic dos pack with two declared profiles but no showcase.
        source = REPO / "tests" / "fixtures" / "profiles" / "fixture-pc"
        _copy(source, self.targets / "dos")
        platform_path = self.targets / "dos" / "platform.yaml"
        platform = yaml.safe_load(platform_path.read_text(encoding="utf-8"))
        platform["id"] = "dos"
        _write(platform_path, yaml.safe_dump(platform, sort_keys=False))
        for path in (self.targets / "dos" / "profiles").glob("*.yaml"):
            profile = yaml.safe_load(path.read_text(encoding="utf-8"))
            profile["pack"] = "dos"
            _write(path, yaml.safe_dump(profile, sort_keys=False))
        _write(self.targets / "dos" / "SOURCES.md", "- Fixture source\n")
        self.catalog(self.entry("pc-cga", status="planned", wave="1",
                                pack_id="dos", profile_id="pc-cga"))
        self.web()
        self.assertTrue(any("missing wave-1/shipped profile" in e for e in self.check()))
        self.catalog(self.entry("pc-cga", status="planned", wave="2",
                                pack_id="dos", profile_id="pc-cga"))
        self.assertEqual(self.build()["warnings"], [])
        self.assertIn("Planned (wave 2)", self.timeline())
        self.assertEqual(self.check(), [])
        self.catalog(self.entry("pc-cga", status="planned", wave="3",
                                pack_id="dos", profile_id="pc-cga"))
        self.build()
        self.assertIn("Planned (wave 3)", self.timeline())
        self.assertEqual(self.check(), [])


class QaEvidenceTests(unittest.TestCase):
    def _fixture(self, qa_rom: str, plan_rom: str) -> tuple[Path, dict, dict]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        showcase = root / "showcase"
        rom = showcase / plan_rom
        _write(rom, "MZ")
        _write(showcase / "qa" / "qa-report.json", json.dumps({
            "ok": True, "frame_count": 4, "any_non_blank": True,
            "any_motion": True, "all_asserts_ok": True, "rom": qa_rom,
        }))
        plan = {"artifacts": [{"kind": "rom", "path": plan_rom}]}
        platform = {"profile": "fixture-colour"}
        return showcase, plan, platform

    def test_wrong_profile_rom_does_not_qualify_other_profile(self) -> None:
        showcase, plan, platform = self._fixture("rom-fixture-mono.com",
                                                 "build/rom-fixture-mono.com")
        self.assertTrue(_qa_qualifies(showcase, plan, platform))
        platform = {"profile": "fixture-colour"}
        plan = {"artifacts": [{"kind": "rom",
                               "path": "build/rom-fixture-colour.com"}]}
        self.assertFalse(_qa_qualifies(showcase, plan, platform))

    def test_only_profile_matched_rom_is_shipped(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        mono = root / "mono"
        colour = root / "colour"
        for slug, profile in (("mono", "fixture-mono"), ("colour", "fixture-colour")):
            directory = mono if slug == "mono" else colour
            _write(directory / "build" / f"rom-{profile}.com", "MZ")
            _write(directory / "qa" / "qa-report.json",
                   json.dumps({"ok": True, "frame_count": 4, "any_non_blank": True,
                               "any_motion": True, "all_asserts_ok": True,
                               "rom": f"rom-{profile}.com"}))
        resolved = {
            "mono": ({}, {"artifacts": [{"kind": "rom",
                                         "path": "build/rom-fixture-mono.com"}]},
                     {"profile": "fixture-mono"}),
            "colour": ({}, {"artifacts": [{"kind": "rom",
                                           "path": "build/rom-fixture-colour.com"}]},
                       {"profile": "fixture-colour"}),
        }
        manifest = [{"slug": "mono", "target_id": "fixture-pc", "profile_id": "fixture-mono"},
                    {"slug": "colour", "target_id": "fixture-pc", "profile_id": "fixture-colour"}]
        packs = {"fixture-pc": {"profiles": ["fixture-mono", "fixture-colour"]}}
        for profile, slug, dir_ in (("fixture-mono", "mono", mono),
                                    ("fixture-colour", "colour", colour)):
            entries = [{"id": profile, "year": 1981, "wave": "shipped",
                        "status": "planned", "pack_id": "fixture-pc",
                        "profile_id": profile, "machine": "M", "defining_limits": "L"}]
            rows = _timeline_rows(entries, packs, {"fixture-pc"}, {"mono", "colour"},
                                  root, resolved, manifest, [])
            self.assertEqual(rows[0][4], "Shipped", profile)
        # A report naming another profile's ROM cannot ship the colour row.
        _write(colour / "qa" / "qa-report.json", json.dumps({
            "ok": True, "frame_count": 4, "any_non_blank": True,
            "any_motion": True, "all_asserts_ok": True, "rom": "rom-fixture-mono.com"}))
        entries = [{"id": "fixture-colour", "year": 1981, "wave": "shipped",
                    "status": "planned", "pack_id": "fixture-pc",
                    "profile_id": "fixture-colour", "machine": "M", "defining_limits": "L"}]
        rows = _timeline_rows(entries, packs, {"fixture-pc"}, {"mono", "colour"},
                              root, resolved, manifest, [])
        self.assertEqual(rows[0][4], "Listed pack; showcase/QA not evidenced")
