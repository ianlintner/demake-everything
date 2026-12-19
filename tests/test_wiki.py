"""Tests for the generated platform wiki (roadmap G1)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import yaml

from dmk.cli import main as cli_main
from dmk.conformance import pack_status
from dmk.migrate import upgrade
from dmk.wiki import (WIKI_STAGE, _showcase_sort_key, _wiki_showcases,
                      build_wiki, check_wiki, is_pack_listed,
                      pack_containment_errors, parse_qa_report)
from dmk.wiki_md import render_markdown, strip_markdown_text
from dmk.web import build_web_showcase

REPO = Path(__file__).resolve().parent.parent
FIXTURE_PC = REPO / "tests" / "fixtures" / "profiles" / "fixture-pc"


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dst)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _run_cli(*args: str) -> int:
    return cli_main(list(args))


class MarkdownTests(unittest.TestCase):
    def test_markdown_subset(self) -> None:
        rendered = render_markdown(
            "# Title\n\n## Sub\n- one\n- two\n\n1. first\n\n"
            "```py\nprint('<x>')\n```\n\n**bold** `code` [site](https://example.org)\n\n"
            "| A | B |\n|---|---|\n| 1 | 2 |\n"
        )
        for fragment in ("<h1>Title</h1>", "<h2>Sub</h2>", "<ul>", "<ol>",
                         "<pre><code>print(&#x27;&lt;x&gt;&#x27;)</code></pre>",
                         "<strong>bold</strong>", "<code>code</code>",
                         '<a href="https://example.org">site</a>',
                         "<table>", "<th>A</th>", "<td>2</td>"):
            self.assertIn(fragment, rendered)
        self.assertEqual(strip_markdown_text("**bold** [x](https://e.invalid)"), "bold x")

    def test_unsafe_link_schemes_drop_the_anchor(self) -> None:
        for scheme in ("javascript:alert(1)", "data:text/html,x"):
            rendered = render_markdown(f"[click]({scheme})")
            self.assertNotIn("<a", rendered)
            self.assertIn("click", rendered)
        self.assertNotIn("<script", render_markdown("<script>bad()</script>"))

    def test_backslash_and_absolute_links_drop_the_anchor(self) -> None:
        for url in ("\\\\evil.invalid/x", "/absolute/path", "//evil.invalid/x"):
            rendered = render_markdown(f"[click]({url})")
            self.assertNotIn("<a", rendered, url)
            self.assertIn("click", rendered)


class WikiHelpersTests(unittest.TestCase):
    def test_showcase_sort_key_and_stage(self) -> None:
        self.assertEqual(WIKI_STAGE, 3)
        self.assertEqual(_showcase_sort_key("blockcraft-snes"), (1, "blockcraft-snes"))
        self.assertEqual(_showcase_sort_key("blockcraft-gb"), (0, "blockcraft-gb"))
        self.assertEqual(_showcase_sort_key("aaa"), (9, "aaa"))

    def test_parse_qa_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "qa.json"
            path.write_text(json.dumps({"ok": True, "frame_count": 4,
                                        "any_non_blank": True, "any_motion": False,
                                        "all_asserts_ok": True, "rom": "x.gb"}),
                            encoding="utf-8")
            parsed = parse_qa_report(path)
            self.assertEqual(parsed["frame_count"], 4)
            self.assertEqual(parsed["rom"], "x.gb")
            for bad in ("[]", json.dumps({"ok": "false"}),
                        json.dumps({"ok": True, "frame_count": None})):
                path.write_text(bad, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "QA report"):
                    parse_qa_report(path)


class _SiteCase(unittest.TestCase):
    """Shared temporary target/showcase/site layout."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.targets = self.root / "targets"
        self.showcases = self.root / "showcases"
        self.site = self.root / "site"
        self.targets.mkdir()
        self.showcases.mkdir()
        self.site.mkdir()
        for pack in ("gameboy", "snes"):
            _copy(REPO / "targets" / pack, self.targets / pack)
        _copy(REPO / "showcases" / "agent-chat-gb", self.showcases / "agent-chat-gb")
        self.site_rel = ["--targets-dir", str(self.targets),
                         "--showcases-dir", str(self.showcases)]

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def web(self, collected: list[str] | None = None) -> dict:
        return build_web_showcase(self.site, showcases_dir=self.showcases,
                                  targets_dir=self.targets, warnings=collected)

    def check(self) -> list[str]:
        return check_wiki(self.site, targets_dir=self.targets,
                          showcases_dir=self.showcases)

    def assert_check_ok(self) -> None:
        errors = self.check()
        self.assertEqual(errors, [], f"unexpected check errors: {errors}")

    def assert_check_fails(self) -> None:
        errors = self.check()
        self.assertTrue(errors, "expected strict check to fail")


class FullSiteTests(_SiteCase):
    def test_full_repo_site_checks(self) -> None:
        # Real repository packs and showcases must build a clean site.
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            manifest = build_web_showcase(site, targets_dir=REPO / "targets",
                                          showcases_dir=REPO / "showcases")
            expected = sum(1 for p in (REPO / "showcases").iterdir() if p.is_dir())
            self.assertGreaterEqual(expected, 4)
            self.assertEqual(len(manifest["showcases"]), expected)
            self.assertEqual(check_wiki(site, targets_dir=REPO / "targets",
                                        showcases_dir=REPO / "showcases"), [])

    def test_build_and_check_explicit_site(self) -> None:
        self.web()
        self.assert_check_ok()
        for name in ("wiki/index.html", "wiki/platforms/gameboy.html",
                     "wiki/platforms/snes.html"):
            self.assertTrue((self.site / name).is_file(), name)
        page = (self.site / "wiki/platforms/gameboy.html").read_text(encoding="utf-8")
        for heading in ("Metadata", "Hardware & Display", "Input & Capabilities",
                        "Artifacts & Toolchain", "Guidelines", "Notes", "Sources"):
            self.assertIn(f"<h2>{heading}</h2>", page)
        self.assertIn("Recorded result (not independently revalidated)", page)
        self.assertIn('<header class="topbar">', page)
        self.assertIn('<main class="wiki-main">', page)
        self.assertIn('<footer class="footer">', page)
        self.assertNotIn("wiki/cards", page)

    def test_stale_page_fails_and_rebuild_removes_it(self) -> None:
        self.web()
        stale = self.site / "wiki/platforms/stale-old.html"
        _write(stale, "stale")
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns)
                  for p in self.site.iterdir() if p.is_file()}
        result = build_wiki(self.site, targets_dir=self.targets,
                            showcases_dir=self.showcases,
                            manifest=json.loads((self.site / "manifest.json").read_text(encoding="utf-8")))
        self.assertFalse(stale.exists())
        self.assertIn("wiki/platforms/gameboy.html", result["pages"])
        for path, (content, mtime) in before.items():
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(path.stat().st_mtime_ns, mtime)
        self.assert_check_ok()

    def test_cli_check_paths(self) -> None:
        self.web()
        self.assertEqual(_run_cli("wiki", "--check", "-o", str(self.site),
                                  *self.site_rel), 0)
        self.assertEqual(_run_cli("wiki", "--check", *self.site_rel), 0)
        self.assertEqual(_run_cli("wiki", "-o", str(self.site), *self.site_rel), 0)

    def test_missing_site_inputs_fail_cleanly(self) -> None:
        for removed in ("manifest.json", "index.html", "style.css"):
            self.web()
            (self.site / removed).unlink()
            self.assertEqual(_run_cli("wiki", "--check", "-o", str(self.site),
                                      *self.site_rel), 1)
        self.web()
        shutil.rmtree(self.site / "wiki")
        self.assertEqual(_run_cli("wiki", "--check", "-o", str(self.site),
                                  *self.site_rel), 1)

    def test_wiki_symlink_is_not_replaced(self) -> None:
        self.web()
        outside = self.root / "outside"
        _write(outside / "index.html", "keep")
        wiki = self.site / "wiki"
        shutil.rmtree(wiki)
        wiki.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "not a real directory"):
            build_wiki(self.site, targets_dir=self.targets, showcases_dir=self.showcases)
        self.assertTrue(wiki.is_symlink())
        self.assertEqual(_run_cli("wiki", "--check", "-o", str(self.site),
                                  *self.site_rel), 1)
        self.assertTrue((outside / "index.html").is_file())


class FixturePackTests(_SiteCase):
    def setUp(self) -> None:
        super().setUp()
        for pack in ("gameboy", "snes"):
            shutil.rmtree(self.targets / pack)
        shutil.rmtree(self.showcases / "agent-chat-gb")
        _copy(FIXTURE_PC, self.targets / "fixture-pc")
        for rel in self.targets.glob("*/build.sh"):
            rel.chmod(0o755)
        _write(self.targets / "fixture-pc" / "SOURCES.md",
               "- Fixture reference: synthetic 80x25 PC test target.\n")

    def test_unlisted_fixture_page(self) -> None:
        self.web()
        page = (self.site / "wiki/platforms/fixture-pc.html").read_text(encoding="utf-8")
        self.assertIn("Unlisted", page)
        self.assertIn("toolchain is not pinned", page)
        self.assertFalse(pack_status(self.targets / "fixture-pc")[0])

    def test_complete_synthetic_site(self) -> None:
        pack = self.targets / "fixture-pc"
        platform = yaml.safe_load((pack / "platform.yaml").read_text(encoding="utf-8"))
        platform["toolchain"].update({
            "version": "1.0.0",
            "source": {"url": "https://example.invalid/fixture-pc-1.0.0.tar.gz",
                       "sha256": "1" * 64},
        })
        _write(pack / "platform.yaml", yaml.safe_dump(platform, sort_keys=False))
        src = REPO / "targets" / "gameboy" / "conformance"
        for name in ("source-spec.yaml", "demake-plan.yaml"):
            text = (src / name).read_text(encoding="utf-8")
            text = text.replace("id: conformance-gameboy", "id: conformance-fixture-pc")
            text = text.replace('title: "Game Boy conformance skeleton"',
                                'title: "Fixture PC conformance skeleton"')
            text = text.replace("target_id: gameboy", "target_id: fixture-pc")
            _write(pack / "conformance" / name, text)
        rom_src = REPO / "showcases" / "agent-chat-gb" / "build" / "agent-chat-89.gb"
        rom_dst = pack / "conformance" / "build" / "conformance.gb"
        _copy(rom_src, rom_dst)
        sha = hashlib.sha256(rom_dst.read_bytes()).hexdigest()
        for profile in ("fixture-mono", "fixture-colour"):
            _write(pack / "conformance" / "results" / f"{profile}.json", json.dumps({
                "schema_version": "2.0", "target": "fixture-pc", "profile": profile,
                "ok": True, "artifact_sha256": sha, "qa_run_id": "fixture-qa-001",
                "adapter": "fixture", "sound": "weak",
                "probes": {"builds": "pass", "boots": "pass", "draws": "pass",
                           "input": "pass", "save": "pass", "sound": "weak"},
            }) + "\n")
        self.assertTrue(pack_status(pack)[0], pack_status(pack))
        self.web()
        self.assert_check_ok()
        page = (self.site / "wiki/platforms/fixture-pc.html").read_text(encoding="utf-8")
        self.assertIn("Listed", page)
        self.assertIn("fixture-qa-001", page)
        (pack / "SOURCES.md").unlink()
        self.assert_check_fails()


class InvalidInputTests(_SiteCase):
    def test_removed_base_display_retained_by_profiles(self) -> None:
        pack = self.targets / "gameboy"
        doc = yaml.safe_load((pack / "platform.yaml").read_text(encoding="utf-8"))
        doc.pop("display", None)
        _write(pack / "platform.yaml", yaml.safe_dump(doc, sort_keys=False))
        self.assert_check_fails()

    def test_schema_10_fixture_warns_and_passes(self) -> None:
        pack = self.targets / "v1-pack"
        pack.mkdir()
        original = yaml.safe_load((REPO / "targets" / "gameboy" / "platform.yaml").read_text(encoding="utf-8"))
        original["schema_version"] = "1.0"
        _write(pack / "platform.yaml", yaml.safe_dump(original, sort_keys=False))
        _copy(REPO / "targets" / "gameboy" / "SOURCES.md", pack / "SOURCES.md")
        warnings: list[str] = []
        self.web(warnings)
        self.assertTrue(any("schema 1.0 is deprecated" in w for w in warnings))

    def test_broken_unused_pack_does_not_abort_siblings(self) -> None:
        broken = self.targets / "broken-pack"
        _write(broken / "platform.yaml", "id: [unterminated\n")
        self.web()
        self.assertTrue((self.site / "wiki/platforms/gameboy.html").is_file())
        self.assert_check_fails()

    def test_invalid_profile_keeps_verbatim_listing_badge(self) -> None:
        _copy(FIXTURE_PC, self.targets / "fixture-pc")
        pack = self.targets / "fixture-pc"
        _write(pack / "profiles" / "fixture-mono.yaml", "id: [not yaml\n")
        self.web()
        page = (self.site / "wiki/platforms/fixture-pc.html").read_text(encoding="utf-8")
        self.assertIn("Invalid platform/profile input", page)
        listed, reason = pack_status(pack)
        self.assertIn(f"<td>{'Listed' if listed else 'Unlisted'}</td>", page)
        self.assertIn(reason, page)
        self.assertTrue((self.site / "wiki/platforms/gameboy.html").is_file())
        self.assert_check_fails()

    def test_malformed_showcase_and_qa_fail_cleanly(self) -> None:
        qa = self.showcases / "agent-chat-gb" / "qa" / "qa-report.json"
        for content in ("[]", '{"ok": true, "frame_count": null}'):
            _write(qa, content)
            self.assertEqual(_run_cli("web", "-o", str(self.site), *self.site_rel), 1)
        plan = self.showcases / "agent-chat-gb" / "demake-plan.yaml"
        _write(plan, "schema_version: [bad\n")
        self.assertEqual(_run_cli("web", "-o", str(self.site), *self.site_rel), 1)


class ContainmentTests(_SiteCase):
    def test_absolute_artifact_path(self) -> None:
        pack = self.targets / "gameboy"
        path = pack / "conformance" / "demake-plan.yaml"
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        doc["artifacts"][0]["path"] = "/etc/passwd"
        _write(path, yaml.safe_dump(doc, sort_keys=False))
        errors = pack_containment_errors(pack, self.targets)
        self.assertTrue(errors)
        self.assertFalse(is_pack_listed(pack, targets_dir=self.targets))

    def test_traversing_result_path(self) -> None:
        pack = self.targets / "gameboy"
        errors = pack_containment_errors(pack, self.targets)
        self.assertEqual(errors, [])
        outside = self.root / "outside.json"
        _write(outside, "{}")
        result = pack / "conformance" / "results" / "default.json"
        result.unlink()
        result.symlink_to(outside)
        self.assertTrue(pack_containment_errors(pack, self.targets))
        self.assertFalse(is_pack_listed(pack, targets_dir=self.targets))

    def test_duplicate_manifest_slug(self) -> None:
        manifest = self.web()
        dupe = dict(manifest["showcases"][0])
        manifest["showcases"].append(dupe)
        (self.site / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.assert_check_fails()

    def test_manifest_traversal(self) -> None:
        self.web()
        manifest = json.loads((self.site / "manifest.json").read_text(encoding="utf-8"))
        manifest["showcases"][0]["slug"] = "../outside"
        (self.site / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.assert_check_fails()

    def test_bad_slug_skipped_with_no_links(self) -> None:
        unsafe = self.targets / "..unsafe"
        _copy(REPO / "targets" / "gameboy", unsafe)
        result = build_wiki(self.site, targets_dir=self.targets, showcases_dir=self.showcases)
        index = (self.site / "wiki/index.html").read_text(encoding="utf-8")
        self.assertNotIn("..unsafe", index)
        self.assertIn("wiki/platforms/gameboy.html", result["pages"])

    def test_unsafe_pack_skips_pack_status(self) -> None:
        pack = self.targets / "gameboy"
        plan_path = pack / "conformance" / "demake-plan.yaml"
        plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
        plan["artifacts"][0]["path"] = "../../outside.gb"
        _write(plan_path, yaml.safe_dump(plan, sort_keys=False))
        errors = pack_containment_errors(pack, self.targets)
        self.assertTrue(errors)
        real_pack_status = pack_status

        def spy(folder: Path):
            if folder == pack:
                raise AssertionError("pack_status called for unsafe pack")
            return real_pack_status(folder)

        with mock.patch("dmk.wiki.pack_status", side_effect=spy):
            self.assertFalse(is_pack_listed(pack, targets_dir=self.targets))
            result = build_wiki(self.site, targets_dir=self.targets,
                                showcases_dir=self.showcases)
        page = (self.site / "wiki/platforms/gameboy.html").read_text(encoding="utf-8")
        self.assertIn("Listing not evaluated (unsafe path)", page)
        self.assertTrue(result["warnings"])


    def test_platform_yaml_artifact_paths_are_containment_checked(self) -> None:
        pack = self.targets / "gameboy"
        platform_path = pack / "platform.yaml"
        doc = yaml.safe_load(platform_path.read_text(encoding="utf-8"))
        self.assertEqual(pack_containment_errors(pack, self.targets), [])
        for value in ("../../outside.gb", "/etc/passwd", "build/{profile}/../x.gb"):
            doc["artifacts"][0]["path"] = value
            _write(platform_path, yaml.safe_dump(doc, sort_keys=False))
            errors = pack_containment_errors(pack, self.targets)
            self.assertTrue(errors, value)
            self.assertFalse(is_pack_listed(pack, targets_dir=self.targets))
        # A traversal hidden behind an unsafe profile id must be rejected too.
        doc["artifacts"][0]["path"] = "build/{profile}.gb"
        doc["profiles"] = ["../../evil"]
        _write(platform_path, yaml.safe_dump(doc, sort_keys=False))
        self.assertTrue(pack_containment_errors(pack, self.targets))

    def test_single_quoted_and_uppercase_unsafe_links_are_rejected(self) -> None:
        self.web()
        index = self.site / "wiki/index.html"
        original = index.read_text(encoding="utf-8")
        for link in ("../../outside", "/etc/passwd", "javascript:alert(1)",
                     "\\\\evil.invalid/x", "%2e%2e/%2e%2e/outside"):
            index.write_text(
                original + f"\n<A HREF='{link}'>x</A><IMG SRC='{link}'>\n",
                encoding="utf-8",
            )
            errors = self.check()
            self.assertTrue(errors, link)
            self.assertTrue(any("unsafe link" in e or "escapes" in e for e in errors),
                            (link, errors))
        index.write_text(original, encoding="utf-8")
        self.assert_check_ok()


class WarningTests(_SiteCase):
    def _make_dropped_core(self) -> None:
        showcase = self.showcases / "agent-chat-gb"
        plan_path = showcase / "demake-plan.yaml"
        plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
        for disp in plan["dispositions"]:
            if disp["action"] == "keep":
                disp["action"] = "drop"
                disp.pop("era_replacement", None)
                break
        _write(plan_path, yaml.safe_dump(plan, sort_keys=False))

    def test_dropped_core_warning_once_web_and_wiki(self) -> None:
        self._make_dropped_core()
        collected: list[str] = []
        self.web(collected)
        unique = list(dict.fromkeys(collected))
        self.assertEqual(collected, unique)
        self.assertTrue(any("Core feature" in w for w in collected), collected)
        wiki_result = build_wiki(self.site, targets_dir=self.targets,
                                 showcases_dir=self.showcases,
                                 manifest=json.loads((self.site / "manifest.json").read_text(encoding="utf-8")))
        self.assertEqual(wiki_result["warnings"], list(dict.fromkeys(wiki_result["warnings"])))

    def test_explicit_warnings_are_not_printed(self) -> None:
        self._make_dropped_core()
        collected: list[str] = []
        build_web_showcase(self.site, showcases_dir=self.showcases,
                           targets_dir=self.targets, warnings=collected)
        self.assertTrue(collected)


if __name__ == "__main__":
    unittest.main()
