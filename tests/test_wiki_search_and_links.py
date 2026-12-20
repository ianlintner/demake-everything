"""Stage-5 wiki search index, UI wiring and link integrity tests (roadmap G7)."""
from __future__ import annotations

import html
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from dmk.wiki import (WIKI_STAGE, FEATURE_DEATH_PAGES, _expected_search_index,
                      _search_plain_text, build_wiki, check_wiki)
from dmk.web import build_web_showcase

REPO = Path(__file__).resolve().parent.parent
INDEX_FIELDS = {"id", "title", "kind", "url", "summary", "keywords", "text"}
VALID_KINDS = {"platform", "card", "death", "guide", "matrix"}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class SearchTextTests(unittest.TestCase):
    def test_main_is_extracted_and_script_and_tags_are_dropped(self) -> None:
        page = (
            "<html><head><style>x{color:red}</style></head><body>"
            "<header>Header text</header><main><h1>BlockCraft &amp; Play</h1>"
            "<script>bad()</script><p>One &lt;two&gt; three</p></main></body></html>"
        )
        self.assertEqual(_search_plain_text(page), "BlockCraft & Play One <two> three")

    def test_body_fallback(self) -> None:
        self.assertEqual(_search_plain_text("<body><p>fallback</p></body>"), "fallback")


class Stage5SiteTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.site = self.root / "site"
        self.manifest = build_web_showcase(
            self.site, targets_dir=REPO / "targets", showcases_dir=REPO / "showcases"
        )
        self.index = json.loads(
            (self.site / "wiki" / "search-index.json").read_text(encoding="utf-8")
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def check(self) -> list[str]:
        return check_wiki(self.site, targets_dir=REPO / "targets",
                          showcases_dir=REPO / "showcases")

    def test_stage_and_clean_site(self) -> None:
        self.assertEqual(WIKI_STAGE, 5)
        self.assertEqual(self.check(), [])

    def test_index_schema_and_coverage(self) -> None:
        self.assertTrue(isinstance(self.index, list) and self.index)
        ids = [e["id"] for e in self.index]
        self.assertEqual(len(ids), len(set(ids)))
        cards = [s["slug"] for s in self.manifest["showcases"]]
        expected_ids = {
            f"platform:{p.name}" for p in (REPO / "targets").iterdir() if p.is_dir()
        } | {f"card:{slug}" for slug in cards} | {f"death:{slug}" for slug, _ in FEATURE_DEATH_PAGES} \
          | {"guide:add-target", "guide:glossary", "guide:timeline", "matrix:matrix"}
        self.assertEqual(set(ids), expected_ids)
        for entry in self.index:
            self.assertEqual(set(entry), INDEX_FIELDS, entry["id"])
            self.assertIn(entry["kind"], VALID_KINDS)
            self.assertEqual(entry["id"], f"{entry['kind']}:{entry['id'].split(':', 1)[1]}")
            self.assertTrue(entry["url"].endswith(".html"), entry["id"])
            self.assertFalse(Path(entry["url"]).is_absolute())
            self.assertNotIn("..", Path(entry["url"]).parts)
            self.assertTrue((self.site / "wiki" / entry["url"]).is_file(), entry["url"])
            self.assertEqual(len(entry["summary"]), min(180, len(entry["text"])))
            self.assertEqual(entry["summary"], entry["text"][:180])
            self.assertEqual(entry["keywords"], sorted(set(entry["keywords"])))
            self.assertTrue(all(c.islower() or c.isdigit() or c == "-"
                                for keyword in entry["keywords"] for c in keyword))
            self.assertNotIn("&amp;", entry["text"])

    def test_exact_kind_urls_and_special_ids(self) -> None:
        by_id = {e["id"]: e for e in self.index}
        slug = "blockcraft-gb"
        self.assertEqual(by_id[f"card:{slug}"]["url"], f"cards/{slug}.html")
        self.assertEqual(by_id["card:blockcraft-gb"]["kind"], "card")
        self.assertEqual(by_id["platform:gameboy"]["url"], "platforms/gameboy.html")
        self.assertEqual(by_id["death:auth"]["url"], "deaths/auth.html")
        self.assertEqual(by_id["matrix:matrix"]["url"], "matrix.html")
        for guide in ("add-target", "glossary", "timeline"):
            self.assertEqual(by_id[f"guide:{guide}"]["url"], f"{guide}.html")
        card = by_id[f"card:{slug}"]
        for token in (*slug.split("-"), "gb", "gameboy", "card"):
            self.assertIn(token, card["keywords"])

    def test_text_and_keywords_match_emitted_page(self) -> None:
        for entry in self.index:
            page = (self.site / "wiki" / entry["url"]).read_text(encoding="utf-8")
            self.assertEqual(entry["text"], _search_plain_text(page), entry["id"])
            title = page.split("<title>", 1)[1].split("</title>", 1)[0]
            self.assertEqual(entry["title"], html.unescape(title), entry["id"])
            ident = entry["id"]
            expected = set()
            for value in [ident, entry["title"], ident.split(":", 1)[1]]:
                import re
                expected |= set(re.findall(r"[a-z0-9]+", value.lower()))
            self.assertTrue(expected <= set(entry["keywords"]), entry["id"])

    def test_index_ui_wiring_and_site_root_script(self) -> None:
        self.assertTrue((self.site / "wiki-search.js").is_file())
        self.assertFalse((self.site / "wiki" / "wiki-search.js").exists())
        self.assertNotIn("wiki-search.js", (self.site / "wiki" / "search-index.json").read_text(encoding="utf-8"))
        index_page = (self.site / "wiki" / "index.html").read_text(encoding="utf-8")
        for needle in (
            '<div id="wiki-search" data-wiki-search data-index-url="search-index.json">',
            '<label for="wiki-search-input">Search Wiki</label>',
            '<div id="wiki-search-status" role="status" aria-live="polite"></div>',
            '<ul id="wiki-search-results"></ul>',
            '<script src="../wiki-search.js"></script>',
        ):
            self.assertIn(needle, index_page)
        hub = (self.site / "index.html").read_text(encoding="utf-8")
        for needle in ('id="hub-wiki-search"', 'data-index-url="wiki/search-index.json"',
                       'id="nav-wiki"', '<script src="./wiki-search.js"></script>'):
            self.assertIn(needle, hub)
        script = (REPO / "web" / "wiki-search.js").read_text(encoding="utf-8")
        self.assertIn("window.dmkSearchWiki", script)
        self.assertNotIn("innerHTML", script)

    def test_check_detects_stale_and_extra_index_entries(self) -> None:
        index_path = self.site / "wiki" / "search-index.json"
        original = index_path.read_text(encoding="utf-8")
        try:
            index_path.write_text("[]\n", encoding="utf-8")
            errors = self.check()
            self.assertTrue(any("search-index.json" in e for e in errors), errors)
            stale = json.loads(original)
            stale.append(dict(stale[0], id="card:not-a-page"))
            _write(index_path, json.dumps(stale))
            errors = self.check()
            self.assertTrue(any("unexpected entry" in e for e in errors), errors)
            stale = json.loads(original)
            stale[0]["url"] = "cards/missing.html"
            _write(index_path, json.dumps(stale))
            errors = self.check()
            self.assertTrue(any("disagrees" in e or "broken URL" in e for e in errors), errors)
        finally:
            _write(index_path, original)
        self.assertEqual(self.check(), [])

    def test_check_requires_root_search_script(self) -> None:
        script = self.site / "wiki-search.js"
        content = script.read_bytes()
        script.unlink()
        try:
            self.assertTrue(any("wiki-search.js" in e for e in self.check()))
        finally:
            _write(script, content.decode("utf-8"))
        self.assertEqual(self.check(), [])

    def test_no_broken_internal_links(self) -> None:
        missing: list[str] = []
        unsafe: list[str] = []
        for path in self.site.rglob("*.html"):
            text = path.read_text(encoding="utf-8")
            import re
            for href in re.findall(r'(?:href|src)=["\']([^"\']+)["\']', text):
                if href.startswith("javascript:"):
                    # Never allow a script scheme to slip past the link check.
                    unsafe.append(f"{path.relative_to(self.site)} -> {href}")
                    continue
                if href.startswith(("http:", "https:", "mailto:", "data:", "#")):
                    continue
                target = (path.parent / href.split("#", 1)[0].split("?", 1)[0]).resolve()
                if not target.exists():
                    missing.append(f"{path.relative_to(self.site)} -> {href}")
        self.assertEqual(unsafe, [])
        self.assertEqual(missing, [])

    def test_wiki_only_build_never_copies_the_search_script(self) -> None:
        other = self.root / "wiki-only"
        other.mkdir()
        shutil.copy2(self.site / "manifest.json", other / "manifest.json")
        build_wiki(other, targets_dir=REPO / "targets", showcases_dir=REPO / "showcases")
        self.assertTrue((other / "wiki" / "search-index.json").is_file())
        self.assertFalse((other / "wiki-search.js").exists())
        self.assertFalse((other / "wiki" / "wiki-search.js").exists())
        errors = check_wiki(other, targets_dir=REPO / "targets",
                            showcases_dir=REPO / "showcases")
        self.assertTrue(any("wiki-search.js" in e for e in errors), errors)

    def test_expected_index_helper_is_deterministic(self) -> None:
        packs = [p for p in (REPO / "targets").iterdir() if p.is_dir()]
        cards = [s["slug"] for s in self.manifest["showcases"]]
        expected = _expected_search_index(self.site, packs, cards, self.manifest["showcases"])
        self.assertEqual(expected, self.index)


if __name__ == "__main__":
    unittest.main()
