"""Stage-3 wiki tests: feature disposition matrix and feature-death essays."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from dmk.conformance import pack_status
from dmk.web import build_web_showcase
from dmk.wiki import (FEATURE_DEATH_PAGES, WIKI_STAGE, _capability_columns,
                      _showcase_header, build_wiki, check_wiki)

REPO = Path(__file__).resolve().parent.parent
CAPS = _capability_columns()


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dst)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class _SiteCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.targets = self.root / "targets"
        self.showcases = self.root / "showcases"
        self.site = self.root / "site"
        for pack in ("gameboy", "gbc", "snes"):
            _copy(REPO / "targets" / pack, self.targets / pack)
        for slug in ("blockcraft-gb", "blockcraft-gbc", "blockcraft-snes",
                     "agent-chat-gb"):
            _copy(REPO / "showcases" / slug, self.showcases / slug)
        self.site.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def build(self) -> dict:
        return build_web_showcase(self.site, showcases_dir=self.showcases,
                                  targets_dir=self.targets)

    def rebuild(self) -> None:
        manifest = json.loads((self.site / "manifest.json").read_text(encoding="utf-8"))
        build_wiki(self.site, targets_dir=self.targets,
                   showcases_dir=self.showcases, manifest=manifest)

    def matrix(self) -> str:
        return (self.site / "wiki" / "matrix.html").read_text(encoding="utf-8")

    def check(self) -> list[str]:
        return check_wiki(self.site, targets_dir=self.targets,
                          showcases_dir=self.showcases)

    def source_section(self, source_id: str) -> str:
        matrix = self.matrix()
        marker = f"<h2>Source: {source_id}</h2>"
        self.assertIn(marker, matrix)
        rest = matrix.split(marker, 1)[1]
        return rest.split("</section>", 1)[0]


class MatrixTests(_SiteCase):
    def test_stage_and_generated_routes(self) -> None:
        self.assertEqual(WIKI_STAGE, 3)
        self.build()
        for slug, _title in FEATURE_DEATH_PAGES:
            self.assertTrue((self.site / "wiki" / "deaths" / f"{slug}.html").is_file())
        self.assertTrue((self.site / "wiki" / "matrix.html").is_file())
        self.assertEqual(self.check(), [])
        index = (self.site / "wiki" / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="matrix.html"', index)
        for slug, _title in FEATURE_DEATH_PAGES:
            self.assertIn(f'href="deaths/{slug}.html"', index)
        for unmerged in ("add-target.html", "glossary.html", "timeline.html",
                         "search-index.json", "wiki-search.js"):
            self.assertNotIn(unmerged, index)

    def test_exact_capability_columns_match_schema(self) -> None:
        schema = json.loads((REPO / "schemas" / "source-spec.schema.json").read_text(
            encoding="utf-8"))
        expected = schema["properties"]["features"]["items"]["properties"]["requires"]["items"]["enum"]
        self.assertEqual(expected, CAPS)
        self.assertEqual(len(CAPS), 12)
        self.build()
        matrix = self.matrix()
        section = matrix.split("<h2>Platform Capability Matrix</h2>", 1)[1]
        headers = [h.split("</th>", 1)[0] for h in section.split("<th>")[1:]]
        self.assertEqual(headers, ["Pack", "Listing", *CAPS])
        # Every valid pack has a row with its authoritative listing badge.
        for pack in ("gameboy", "gbc", "snes"):
            row = section.split(f"<td>{pack}</td><td>", 1)[1]
            listed, _reason = pack_status(self.targets / pack)
            self.assertTrue(row.startswith("Listed</td>" if listed else "Unlisted</td>"))

    def test_listed_showcase_and_bare_pack_headers(self) -> None:
        self.build()
        voxel = self.source_section("voxel-sandbox-3d")
        for header in ("blockcraft-gb (gameboy)", "blockcraft-snes (snes)",
                       "blockcraft-gbc (gbc)"):
            self.assertIn(f"<th>{header}</th>", voxel)
        chat = self.source_section("agent-chat-2026")
        self.assertIn("<th>agent-chat-gb (gameboy)</th>", chat)
        self.assertIn("<th>gbc</th>", chat)
        self.assertIn("<th>snes</th>", chat)
        self.assertNotIn("<th>gbc (gbc)</th>", chat)

    def test_profile_qualified_header_format(self) -> None:
        # The header format is `slug (target_id)` or, when the selected
        # platform carries a profile, `slug (target_id/profile_id)`.
        plan = {"target_id": "gameboy"}
        self.assertEqual(_showcase_header("blockcraft-gb", plan, None),
                         "blockcraft-gb (gameboy)")
        self.assertEqual(_showcase_header("blockcraft-gb", plan, "dmg-classic"),
                         "blockcraft-gb (gameboy/dmg-classic)")
        self.build()
        matrix = self.matrix()
        self.assertIn("<th>blockcraft-gb (gameboy)</th>", matrix)
        self.assertNotIn("<th>blockcraft-gb (gameboy/None)</th>", matrix)

    def test_voxel_regression_missing_features_and_no_selected_port(self) -> None:
        self.build()
        voxel = self.source_section("voxel-sandbox-3d")
        for fid in ("tool_tiers", "crafting_stations", "health_hunger",
                    "dynamic_lighting", "gravity_blocks"):
            row = voxel.split(f"<td>{fid}</td>", 1)[1].split("</tr>", 1)[0]
            self.assertEqual(row.count("Feature not declared in this port"), 2)
            self.assertIn(f"<td>{fid}</td>", voxel)
        # Remove the GBC/GB voxel ports; gbc then becomes an existing pack with
        # no selected voxel-sandbox-3d port and must render the bare header.
        for slug in ("blockcraft-gb", "blockcraft-gbc"):
            shutil.rmtree(self.showcases / slug)
        self.build()
        voxel = self.source_section("voxel-sandbox-3d")
        self.assertIn("<th>gbc</th>", voxel)
        self.assertIn("<th>gameboy</th>", voxel)
        self.assertIn("No selected port", voxel)
        self.assertNotIn("Feature not declared in this port", voxel.split("</section>", 1)[0])

    def test_metadata_conflict_is_visible(self) -> None:
        base = self.showcases / "agent-chat-gb"
        for slug in ("agent-chat-gb", "agent-chat-gb-conflict"):
            if slug != "agent-chat-gb":
                _copy(base, self.showcases / slug)
            source_path = self.showcases / slug / "source-spec.yaml"
            source = yaml.safe_load(source_path.read_text(encoding="utf-8"))
            if slug.endswith("conflict"):
                for feature in source["features"]:
                    if feature["id"] == "typed_routing":
                        feature["name"] = "Conflicting tier routing name"
                        feature["priority"] = "flavor"
                        feature["requires"] = ["filesystem"]
            _write(source_path, yaml.safe_dump(source, sort_keys=False))
        self.build()
        matrix = self.matrix()
        self.assertIn("Metadata conflict for feature &#x27;typed_routing&#x27;", matrix)
        chat = self.source_section("agent-chat-2026")
        self.assertIn("Conflicting tier routing name", chat)
        self.assertIn("agent-chat-gb-conflict (gameboy)", chat)
        # Each column retains its own disposition/rationale and metadata.
        self.assertIn("Deterministic tier/confidence routing", chat)
        self.assertIn("Feature: Conflicting tier routing name [flavor] requires: filesystem", chat)
        self.assertIn("Feature: Typed Skill &amp; Tier Router [core] requires: none", chat)

    def test_invalid_pack_gets_diagnostic_not_invented_capabilities(self) -> None:
        _write(self.targets / "broken" / "platform.yaml", "schema_version: [bad\n")
        self.build()
        section = self.matrix().split("<h2>Platform Capability Matrix</h2>", 1)[1]
        self.assertIn("Diagnostic: invalid pack input", section)

    def test_negative_check_wiki(self) -> None:
        self.build()
        self.assertEqual(self.check(), [])
        (self.site / "wiki" / "matrix.html").unlink()
        errors = self.check()
        self.assertTrue(any("wiki/matrix.html" in e for e in errors), errors)
        self.rebuild()
        self.assertEqual(self.check(), [])
        death = self.site / "wiki" / "deaths" / "gpu.html"
        death.unlink()
        index = self.site / "wiki" / "index.html"
        text = index.read_text(encoding="utf-8")
        index.write_text(text.replace('<li><a href="deaths/gpu.html">How GPU Dies</a></li>', ""),
                         encoding="utf-8")
        errors = self.check()
        self.assertTrue(any("wiki/deaths/gpu.html" in e for e in errors), errors)


class DeathEssayTests(unittest.TestCase):
    H2 = ("## Mapped source-spec capability", "## Era Substitutes",
          "## Shipped Examples")

    def essay(self, slug: str) -> str:
        path = REPO / "docs" / "wiki" / "feature-deaths" / f"{slug}.md"
        self.assertTrue(path.is_file(), str(path))
        return path.read_text(encoding="utf-8")

    def test_titles_headings_and_capability_mapping(self) -> None:
        mapping = {
            "networking": ("How Networking Dies", "network"),
            "auth": ("How Auth Dies", "auth"),
            "touch": ("How Touch Dies", "pointer"),
            "gpu": ("How GPU Dies", "gpu_3d"),
            "notifications": ("How Notifications Dies", "multitasking"),
        }
        for slug, (title, cap) in mapping.items():
            text = self.essay(slug)
            self.assertEqual(text.splitlines()[0], "# " + title)
            for heading in self.H2:
                self.assertIn(heading, text)
            self.assertIn(cap, text)
            if slug == "notifications":
                self.assertIn("realtime_clock", text)
        self.assertIn("`network`", self.essay("networking"))
        self.assertIn("`auth`", self.essay("auth"))
        self.assertIn("`pointer`", self.essay("touch"))
        self.assertIn("`gpu_3d`", self.essay("gpu"))
        notifications = self.essay("notifications")
        self.assertIn("`multitasking`", notifications)
        self.assertIn("`realtime_clock`", notifications)

    def test_era_coverage_in_every_essay(self) -> None:
        for slug, _title in FEATURE_DEATH_PAGES:
            text = self.essay(slug).split("## Era Substitutes", 1)[1].split("## Shipped Examples", 1)[0]
            lowered = text.lower()
            for needle in ("8-bit", "16-bit", "text / teleprinter", "handheld", "pc"):
                self.assertIn(needle, lowered, (slug, needle))
            # Every essay cites at least one real shipped showcase slug.
            self.assertTrue(any(slug_name in self.essay(slug) for slug_name in
                                ("agent-chat-gb", "blockcraft-gb", "blockcraft-gbc",
                                 "blockcraft-snes")), slug)

    def test_gpu_ladder_and_legality_boundary(self) -> None:
        text = self.essay("gpu")
        lowered = text.lower()
        for marker in ("2d side-view", "axonometric", "wizardry", "hblank",
                       "mode 7", "hdma", "quad_tile", "dmg 40×32", "chr",
                       "mode x", "mode 13h", "bsp", "wireframe", "ascii",
                       "text/menu", "super fx 2", "sa-1", "mmc5",
                       "external-mcu display-streaming"):
            self.assertIn(marker, lowered, marker)
        for n in range(1, 10):
            self.assertIn(f"{n}. ", text)

    def test_notifications_clock_absence_and_multitasking_examples(self) -> None:
        text = self.essay("notifications")
        lowered = text.lower()
        self.assertIn("No shipped `realtime_clock` showcase exists today", text)
        self.assertIn("telemetry_obs", text)
        self.assertIn("local instrument stats", lowered)
        self.assertIn("inngest_durable_runs", text)
        self.assertIn("plans execute synchronously across VBlank frames", text)

    def test_shipped_examples_are_real(self) -> None:
        plans = {}
        for path in (REPO / "showcases").glob("*/demake-plan.yaml"):
            plans[path.parent.name] = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.assertTrue(any(d["feature_id"] == "sse_streaming"
                            for d in plans["agent-chat-gb"]["dispositions"]))
        self.assertTrue(any(d["feature_id"] == "tool_tiers"
                            for d in plans["blockcraft-snes"]["dispositions"]))
        # Every slug cited in the essays must exist as a real shipped showcase.
        for slug, _title in FEATURE_DEATH_PAGES:
            cited = {line.split("`")[1] for line in self.essay(slug).splitlines()
                     if line.startswith("- `") and "`" in line[1:]}
            self.assertTrue(cited <= set(plans), (slug, cited - set(plans)))


if __name__ == "__main__":
    unittest.main()
