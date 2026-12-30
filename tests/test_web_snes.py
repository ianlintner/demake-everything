"""The hub plays SNES showcases on a canvas through the vendored LakeSnes core.

No third-party player, host or CDN may remain anywhere in the repo or the built site.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path

from dmk.validator import REPO_ROOT
from dmk.web import build_web_showcase, compute_display_policy

# Assembled so this file does not itself contain the forbidden word.
FORBIDDEN = "emulator" + "js"
SKIP_DIRS = {".git", "site", "__pycache__", ".scratch", ".worktrees", "node_modules"}


def _repo_files():
    for path in REPO_ROOT.rglob("*"):
        if path.is_file() and not (set(path.relative_to(REPO_ROOT).parts) & SKIP_DIRS):
            yield path


_BROWSER_NAMES = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")


def _is_executable_file(path: Path) -> bool:
    """True only for a readable, executable regular file (broken symlinks fail)."""
    try:
        resolved = path.resolve()
        return resolved.is_file() and os.access(resolved, os.R_OK | os.X_OK)
    except (OSError, RuntimeError):
        # ELOOP (broken symlink loop) or other filesystem error: skip gracefully.
        return False


def _playwright_revision(path: Path) -> tuple[int, str]:
    """Numeric revision of a Playwright chromium-* directory, with name tie-break."""
    name = path.parent.parent.name
    suffix = name.rsplit("-", 1)[-1]
    return (int(suffix), name) if suffix.isdigit() else (0, name)


def _find_chromium(env: Mapping[str, str] | None = None) -> str | None:
    """Find an executable Chromium/Chrome binary, most explicit source first.

    Priority: DMK_CHROMIUM, then PATH browser names, then a Playwright browser
    directory (PLAYWRIGHT_BROWSERS_PATH or /opt/playwright, newest revision wins).
    """
    if env is None:
        env = os.environ
    path_env = env.get("PATH", "")

    explicit = env.get("DMK_CHROMIUM")
    if explicit:
        direct = Path(explicit)
        if _is_executable_file(direct):
            return str(direct)
        found = shutil.which(explicit, path=path_env)
        if found and _is_executable_file(Path(found)):
            return found

    for name in _BROWSER_NAMES:
        found = shutil.which(name, path=path_env)
        if found and _is_executable_file(Path(found)):
            return found

    pw_root = Path(env.get("PLAYWRIGHT_BROWSERS_PATH") or "/opt/playwright")
    if pw_root.is_dir():
        patterns = (
            "chromium-*/chrome-linux64/chrome",
            "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell",
        )
        for pattern in patterns:
            for p in sorted(pw_root.glob(pattern), key=_playwright_revision, reverse=True):
                if _is_executable_file(p):
                    return str(p)
    return None


CHROMIUM = _find_chromium()


class TestChromiumDiscovery(unittest.TestCase):
    """Ungated unit tests for browser discovery; no real browser is needed."""

    def _exe(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n", encoding="utf-8")
        path.chmod(0o755)

    def test_dmk_chromium_takes_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            explicit = root / "explicit" / "chrome"
            self._exe(explicit)
            on_path = root / "bin" / "chromium"
            self._exe(on_path)
            pw = root / "pw" / "chromium-9999" / "chrome-linux64" / "chrome"
            self._exe(pw)
            env = {"DMK_CHROMIUM": str(explicit), "PATH": str(root / "bin"),
                   "PLAYWRIGHT_BROWSERS_PATH": str(root / "pw")}
            self.assertEqual(_find_chromium(env), str(explicit))

    def test_path_lookup_finds_executable_chromium(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            on_path = root / "bin" / "chromium"
            self._exe(on_path)
            env = {"PATH": str(root / "bin"),
                   "PLAYWRIGHT_BROWSERS_PATH": str(root / "empty-pw")}
            self.assertEqual(_find_chromium(env), str(on_path))

    def test_playwright_discovery_picks_highest_revision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pw = root / "pw"
            for rev in ("chromium-999", "chromium-1000"):
                self._exe(pw / rev / "chrome-linux64" / "chrome")
            env = {"PATH": "", "PLAYWRIGHT_BROWSERS_PATH": str(pw)}
            self.assertEqual(
                _find_chromium(env), str(pw / "chromium-1000" / "chrome-linux64" / "chrome")
            )

    def test_broken_symlink_on_path_falls_through_to_next_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            broken = bin_dir / "chromium"
            broken.symlink_to(bin_dir / "missing")  # valid symlink, broken target
            loop = bin_dir / "chromium-browser"
            loop.symlink_to(loop)  # ELOOP
            good = root / "second" / "chromium"
            self._exe(good)
            pw = root / "pw" / "chromium-1" / "chrome-linux64" / "chrome"
            self._exe(pw)
            env = {"PATH": os.pathsep.join([str(bin_dir), str(good.parent)]),
                   "PLAYWRIGHT_BROWSERS_PATH": str(root / "pw")}
            self.assertEqual(_find_chromium(env), str(good))

    def test_returns_none_when_no_browser_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "empty-pw"
            empty.mkdir()
            self.assertIsNone(_find_chromium({"PATH": "", "PLAYWRIGHT_BROWSERS_PATH": str(empty)}))


class TestDisplayPolicy(unittest.TestCase):
    def test_handheld_and_tube_tv_policies(self) -> None:
        gameboy = {"id": "gameboy", "display": {
            "width": 160, "height": 144, "ui_paradigm": "tilemap"}}
        snes = {"id": "snes", "display": {
            "width": 256, "height": 224, "ui_paradigm": "tilemap"}}
        self.assertEqual(compute_display_policy(gameboy), {
            "shell": "handheld", "allow_zoom": True, "native_width": 160,
            "native_height": 144, "default_scale": 2, "max_integer_scale": 4,
        })
        self.assertEqual(compute_display_policy(snes), {
            "shell": "tube_tv", "allow_zoom": True, "native_width": 256,
            "native_height": 224, "default_scale": 2, "max_integer_scale": 3,
        })
        # platform.get("id", "") fallback and explicit target overrides.
        no_id = {"display": {"width": 256, "height": 224, "ui_paradigm": "tilemap"}}
        self.assertEqual(compute_display_policy(no_id)["shell"], "standard")
        self.assertEqual(compute_display_policy(snes, target_id="nes")["shell"], "tube_tv")
        self.assertEqual(compute_display_policy(snes, target_id="nes")["native_height"], 224)
        self.assertEqual(compute_display_policy(snes, target_id="gameboy")["shell"], "handheld")
        self.assertEqual(compute_display_policy(snes, target_id="gameboy")["max_integer_scale"], 3)

    def test_wide_standard_and_line_printer_policies(self) -> None:
        wide = {"id": "dos", "display": {
            "width": 320, "height": 240, "ui_paradigm": "bitmap"}}
        self.assertEqual(compute_display_policy(wide), {
            "shell": "standard", "allow_zoom": True, "native_width": 320,
            "native_height": 240, "default_scale": 1, "max_integer_scale": 2,
        })
        too_wide = {"id": "dos", "display": {
            "width": 640, "height": 240, "ui_paradigm": "bitmap"}}
        self.assertEqual(compute_display_policy(too_wide)["allow_zoom"], False)
        self.assertEqual(compute_display_policy(too_wide)["max_integer_scale"], 1)
        line_printer = {"id": "tty", "display": {
            "width": 80, "height": 25, "ui_paradigm": "line_printer"}}
        self.assertEqual(compute_display_policy(line_printer)["allow_zoom"], False)
        text_grid = {"id": "tty", "display": {
            "width": 80, "height": 25, "ui_paradigm": "text_grid"}}
        self.assertEqual(compute_display_policy(text_grid)["allow_zoom"], False)
        self.assertEqual(compute_display_policy({}, target_id="dos")["shell"], "standard")
        self.assertEqual(compute_display_policy({}, target_id="dos")["allow_zoom"], False)

    def test_manifest_emits_display_policy(self) -> None:
        keys = {"shell", "allow_zoom", "native_width", "native_height",
                "default_scale", "max_integer_scale"}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            build_web_showcase(out)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertTrue(manifest["showcases"])
            for sc in manifest["showcases"]:
                policy = sc["display_policy"]
                self.assertEqual(set(policy), keys, sc["slug"])
                self.assertLessEqual(1, policy["default_scale"], sc["slug"])
                self.assertLessEqual(policy["default_scale"], policy["max_integer_scale"], sc["slug"])


class TestNoThirdPartyPlayer(unittest.TestCase):
    def test_repo_never_mentions_the_old_player(self) -> None:
        hits = [
            str(p.relative_to(REPO_ROOT))
            for p in _repo_files()
            if FORBIDDEN.encode() in p.read_bytes().lower()
        ]
        self.assertEqual(hits, [])

    def test_iframe_player_page_is_gone(self) -> None:
        self.assertFalse((REPO_ROOT / "web" / "snes-player.html").exists())

    def test_built_site_has_no_old_player_and_no_cdn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            build_web_showcase(out)
            self.assertFalse((out / "snes-player.html").exists())
            for path in out.rglob("*"):
                if not path.is_file():
                    continue
                blob = path.read_bytes().lower()
                self.assertNotIn(FORBIDDEN.encode(), blob, str(path))
                if path.suffix in (".html", ".js", ".css"):
                    self.assertNotRegex(
                        blob.decode("utf-8", "ignore"), r"https?://cdn\.", str(path)
                    )


class TestSnesCanvasWiring(unittest.TestCase):
    def setUp(self) -> None:
        self.html = (REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.snes_js = (REPO_ROOT / "web" / "snes.js").read_text(encoding="utf-8")
        self.hub_js = (REPO_ROOT / "web" / "showcase.js").read_text(encoding="utf-8")

    def test_snes_stage_is_a_canvas_not_an_iframe(self) -> None:
        self.assertNotIn("<iframe", self.html)
        self.assertRegex(self.html, r'<canvas[^>]*id="snes-canvas"[^>]*width="256"[^>]*height="224"')

    def test_scripts_are_loaded_from_the_local_site(self) -> None:
        for src in ("./vendor/lakesnes.js", "./snes.js", "./showcase.js"):
            self.assertIn(f'src="{src}"', self.html)

    def test_legend_matches_the_key_map(self) -> None:
        legend = re.search(r'<div class="snes-keys">(.*?)</div>', self.html, re.S).group(1)
        for needle in ("Arrows", "<kbd>X</kbd> B", "<kbd>Z</kbd> A", "<kbd>S</kbd> Y",
                       "<kbd>A</kbd> X", "<kbd>Q</kbd>/<kbd>E</kbd>", "Enter", "Shift"):
            self.assertIn(needle, legend)
        self.assertNotIn("<kbd>V</kbd>", legend)
        for code in ("ShiftLeft", "ShiftRight", "Enter", "KeyQ", "KeyE", "KeyX", "KeyZ", "KeyS", "KeyA"):
            self.assertIn(code, self.snes_js)

    def test_player_behaviour_is_present(self) -> None:
        for needle in ("imageSmoothingEnabled", "visibilitychange", "getGamepads",
                       "localStorage", "AudioContext", "_ls_battery_read", "_ls_battery_write"):
            self.assertIn(needle, self.snes_js)
        self.assertIn("pixelated", (REPO_ROOT / "web" / "style.css").read_text(encoding="utf-8"))

    def test_battery_ram_is_keyed_by_slug(self) -> None:
        self.assertRegex(self.snes_js, r"dmk\.sram\.")

    def test_hub_tears_down_players_on_switch(self) -> None:
        self.assertIn("snesPlayer.destroy()", self.hub_js)

    def test_snes_touch_pad_markup_and_wiring(self) -> None:
        self.assertIn('id="snes-touch-pad"', self.html)
        self.assertIn('id="btn-touch-pad"', self.html)
        self.assertIn('data-touch-pad="auto"', self.html)
        for btn in ("up", "down", "left", "right", "a", "b", "x", "y", "l", "r", "start", "select"):
            self.assertIn(f'data-snes-btn="{btn}"', self.html)
        for needle in ("setButton", "releaseAllButtons"):
            self.assertIn(needle, self.snes_js)
            self.assertIn(needle, self.hub_js)
        self.assertIn('getElementById("btn-touch-pad")', self.hub_js)
        self.assertIn("SNES_BTN_TO_BIT", self.snes_js)
        # Review fixes: touch-only release (pause / pad hide), single-binding of
        # d-pad elements, and autorepeat guards on both players.
        self.assertIn("releaseTouchButtons", self.snes_js)
        self.assertIn("releaseSnesTouchOnly", self.hub_js)
        self.assertIn("releaseSnesTouchOnly()", self.hub_js)
        self.assertIn("ev.repeat", self.hub_js)
        self.assertIn("ev.repeat", self.snes_js)

    def test_tube_tv_cabinet_and_crt_toggle(self) -> None:
        css = (REPO_ROOT / "web" / "style.css").read_text(encoding="utf-8")
        for needle in ("tube-tv-cabinet", 'data-shell="tube_tv"', 'data-crt="subtle"',
                       "crt-overlay", 'id="btn-crt"'):
            self.assertIn(needle, self.html)
        self.assertIn(".tube-tv-cabinet", css)
        self.assertIn(".crt-overlay", css)
        self.assertIn('id="nav-tty"', self.html)
        self.assertIn('./tty/', self.html)
        self.assertIn('id="nav-punch"', self.html)
        self.assertIn('./punch/', self.html)
        self.assertIn("dmg-shell", self.html)
        self.assertIn('id="clip-stage"', self.html)
        self.assertIn('getElementById("btn-crt")', self.hub_js)
        self.assertIn('snesStage.dataset.crt', self.hub_js)


@unittest.skipUnless(
    os.environ.get("DMK_BROWSER_TESTS") == "1" and CHROMIUM and shutil.which("node"),
    "set DMK_BROWSER_TESTS=1 with chromium (or DMK_CHROMIUM / PLAYWRIGHT_BROWSERS_PATH) and node installed",
)
class TestHeadlessVerify(unittest.TestCase):
    def test_verify_script_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            res = subprocess.run(
                ["node", str(REPO_ROOT / "tools" / "verify_web_snes.mjs"), "--site", str(site),
                 "--out", str(Path(tmp) / "shots"), "--all", "--chromium", CHROMIUM],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_hub_switch_regressions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            res = subprocess.run(
                ["node", str(REPO_ROOT / "tests" / "browser" / "hub_regressions.mjs"), "--site", str(site),
                 "--chromium", CHROMIUM],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_allow_zoom_disabled_in_browser(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            targets = Path(tmp) / "targets"
            showcases = Path(tmp) / "showcases"
            targets.mkdir()
            showcases.mkdir()
            for target, showcase in (("snes", "blockcraft-snes"), ("gameboy", "blockcraft-gb")):
                shutil.copytree(REPO_ROOT / "targets" / target, targets / target)
                shutil.copytree(REPO_ROOT / "showcases" / showcase, showcases / showcase)
                platform = targets / target / "platform.yaml"
                text = platform.read_text(encoding="utf-8")
                text = re.sub(r"(?m)^  width: \d+$", "  width: 640", text, count=1)
                text = re.sub(r"(?m)^  height: \d+$", "  height: 240", text, count=1)
                platform.write_text(text, encoding="utf-8")
            site = Path(tmp) / "site"
            manifest = build_web_showcase(site, targets_dir=targets, showcases_dir=showcases)
            for sc in manifest["showcases"]:
                self.assertFalse(sc["display_policy"]["allow_zoom"], sc["slug"])
            res = subprocess.run(
                ["node", str(REPO_ROOT / "tests" / "browser" / "hub_regressions.mjs"),
                 "--site", str(site), "--allow-zoom-false-only", "--chromium", CHROMIUM],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_mobile_and_tv_verify_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            res = subprocess.run(
                ["node", str(REPO_ROOT / "tools" / "verify_web_mobile.mjs"), "--site", str(site),
                 "--out", str(Path(tmp) / "shots"), "--chromium", CHROMIUM],
                capture_output=True, text=True, timeout=900,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            report = json.loads((Path(tmp) / "shots" / "mobile-report.json").read_text(encoding="utf-8"))
            self.assertIs(report["ok"], True)
            self.assertTrue(report["scenarios"], "mobile report has no scenarios")
            for scenario in report["scenarios"]:
                self.assertEqual(scenario["problems"], [], scenario)

    def test_wiki_headless(self) -> None:
        from tests.test_helpcards import mixed_controls_fixture

        with mixed_controls_fixture(include_shipped=True) as (targets_dir, showcases_dir):
            with tempfile.TemporaryDirectory() as tmp:
                site = Path(tmp) / "site"
                build_web_showcase(site, targets_dir=targets_dir, showcases_dir=showcases_dir)
                res = subprocess.run(
                    ["node", str(REPO_ROOT / "tests" / "browser" / "test_wiki.mjs"),
                     "--site", str(site), "--chromium", CHROMIUM],
                    capture_output=True, text=True, timeout=600,
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestSnesPlayerUnit(unittest.TestCase):
    def test_node_unit_tests_pass(self) -> None:
        res = subprocess.run(
            ["node", "--test", str(REPO_ROOT / "tests" / "js" / "snes_player.test.mjs")],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_wiki_search_and_keyboard_rules_pass(self) -> None:
        """CI-executable (chromium-free) verification of G7 search + keyboard rules.

        The full CDP browser proof (tests/browser/test_wiki.mjs) is exercised by
        TestHeadlessVerify.test_wiki_headless, but that gate needs chromium so it is
        skipped on hosts without a browser.  To keep the G7 behaviour from being
        permanently unverified in CI, this test re-runs the same assertions that are
        expressible without a browser -- the pure ranking/normalisation/cap/tie-break
        contract of window.dmkSearchWiki and the keyboard-ownership rules of
        web/snes.js (Tab is not a joypad key, a focused canvas still binds direction
        keys, and a key released inside an excluded control never clears other held
        keys) -- through the always-available `node --test` runner.
        """
        script = _WIKI_KEYBOARD_NODE_TEST  # written to a fresh temp file, below
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wiki_keyboard.test.mjs"
            path.write_text(script, encoding="utf-8")
            res = subprocess.run(
                ["node", "--test", str(path)],
                capture_output=True, text=True, timeout=120,
                cwd=str(REPO_ROOT),
            )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


# Node unit test for the G7 search algorithm and keyboard-ownership rules.  It loads
# web/wiki-search.js and web/snes.js in minimal `vm` contexts (the same technique as
# tests/js/snes_player.test.mjs) so no browser or CDP endpoint is required.  It is
# written to a temp file by TestSnesPlayerUnit.test_wiki_search_and_keyboard_rules_pass
# and executed with `node --test`; keep it free of any reference to the retired
# third-party player and of any CDN URL.
_WIKI_KEYBOARD_NODE_TEST = r'''import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = (p) => readFileSync(new URL(p, 'file://' + process.cwd() + '/'), 'utf8');
const WIKI = read('web/wiki-search.js');
const SNES = read('web/snes.js');

function wikiEnv() {
  // wiki-search.js assigns window.dmkSearchWiki before its DOM wiring, and the wiring
  // only runs for [data-wiki-search] containers (none here).  Provide just enough of a
  // DOM so the IIFE reaches the exported function.
  const window = {};
  const document = {
    readyState: 'complete',
    addEventListener() {},
    querySelectorAll: () => [],
  };
  vm.runInNewContext(WIKI, { window, document, URL, fetch: () => {} });
  return window.dmkSearchWiki;
}

const FIXTURES = [
  { id: 'card:blockcraft', title: 'BlockCraft', kind: 'card', url: 'cards/blockcraft.html', summary: 'a', keywords: ['blockcraft', 'gameboy'], text: 'blocks gameboy' },
  { id: 'card:alpha', title: 'Alpha', kind: 'card', url: 'cards/alpha.html', summary: 'b', keywords: ['beta', 'gamma'], text: 'alpha beta gamma' },
  { id: 'card:beta', title: 'Beta', kind: 'card', url: 'cards/beta.html', summary: 'c', keywords: ['alpha'], text: 'beta' },
  { id: 'guide:beta', title: 'Beta', kind: 'guide', url: 'beta.html', summary: 'd', keywords: [], text: 'beta' },
  { id: 'death:gamma', title: 'Gamma Death', kind: 'death', url: 'deaths/gamma.html', summary: 'e', keywords: ['alpha', 'beta'], text: 'nothing' },
];

test('dmkSearchWiki normalizes case and whitespace, dedupes tokens, and ranks', () => {
  const search = wikiEnv();
  // ids() returns values from inside the vm context; copy into the host realm so
  // assert.deepStrictEqual compares arrays with the same Array prototype.
  const ids = (q) => Array.from(search(FIXTURES, q).map((e) => e.id));
  assert.deepEqual(ids('  BLOCKCRAFT  '), ['card:blockcraft']);
  assert.deepEqual(ids('BlockCraft'), ['card:blockcraft']);
  assert.deepEqual(ids('blockcraft blockcraft'), ['card:blockcraft']);
  assert.deepEqual(ids('alpha beta'), ['card:alpha', 'card:beta', 'death:gamma']);
  assert.deepEqual(ids('beta'), ['card:beta', 'guide:beta', 'card:alpha', 'death:gamma']);
  assert.deepEqual(ids(''), []);
  assert.deepEqual(ids('   '), []);
  assert.deepEqual(ids('not-in-index'), []);
});

test('dmkSearchWiki returns original entries, not wrappers, and caps at 20', () => {
  const search = wikiEnv();
  const first = search(FIXTURES, 'BLOCKCRAFT')[0];
  assert.deepEqual(Array.from(Object.keys(first)).sort(), ['id', 'keywords', 'kind', 'summary', 'text', 'title', 'url']);
  const many = Array.from({ length: 32 }, (_, i) => ({ id: `card:x${String(i).padStart(2, '0')}`, title: 'X ' + i, kind: 'card', url: 'x.html', summary: '', keywords: ['match'], text: 'match' }));
  assert.equal(search(many, 'match').length, 20);
});

// Keyboard ownership of web/snes.js, using the minimal-DOM mock from snes_player.test.mjs.
function snesEnv() {
  const listeners = { window: {}, document: {} };
  const reg = (bag) => (type, fn) => { (bag[type] ??= new Set()).add(fn); };
  const unreg = (bag) => (type, fn) => { bag[type]?.delete(fn); };
  const window = { addEventListener: reg(listeners.window), removeEventListener: unreg(listeners.window), localStorage: { getItem: () => null, setItem() {} }, devicePixelRatio: 1 };
  const document = { hidden: false, addEventListener: reg(listeners.document), removeEventListener: unreg(listeners.document) };
  const buttons = [];
  const mod = {
    HEAPU8: new Uint8Array(1 << 20), HEAP16: new Int16Array(1 << 19),
    _ls_create: () => 1, _malloc: () => 1024, _free() {}, _ls_load_rom: () => 1,
    _ls_battery_read: () => 0, _ls_battery_write() {}, _ls_video: () => 0, _ls_destroy() {}, _ls_reset() {},
    _ls_frame() {}, _ls_button: (p, bit, v) => buttons.push([bit, v]),
  };
  const ctx = { createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }), putImageData() {} };
  const canvas = { getContext: () => ctx, style: {}, parentElement: null };
  const sandbox = { window, document, navigator: {}, console, atob, btoa, requestAnimationFrame: () => 1, cancelAnimationFrame() {}, createLakeSnes: () => Promise.resolve(mod) };
  vm.runInNewContext(SNES, sandbox);
  const fire = (type, ev) => { for (const fn of [...(listeners.window[type] ?? [])]) fn(ev); };
  return { Snes: window.DmkSnes, canvas, buttons, fire };
}

test('snes.js keeps Tab native: not a joypad key, arrows still bind on a focused canvas', async () => {
  const { Snes, canvas, buttons, fire } = snesEnv();
  assert.equal(Object.keys(Snes.KEY_TO_BIT).includes('Tab'), false);
  const player = await Snes.start({ canvas, slug: 'x' }, new ArrayBuffer(8));
  fire('keydown', { code: 'ArrowRight', preventDefault() {}, target: { tagName: 'CANVAS' } });
  player.applyInput();
  assert.deepEqual(buttons.filter(([bit]) => bit === 7).at(-1), [7, 1]);
  fire('keyup', { code: 'ArrowRight', preventDefault() {}, target: { tagName: 'CANVAS' } });
  player.applyInput();
  assert.deepEqual(buttons.filter(([bit]) => bit === 7).at(-1), [7, 0]);
  player.destroy();
});

test('snes.js ignores key events delivered to excluded controls', async () => {
  const { Snes, canvas, buttons, fire } = snesEnv();
  const player = await Snes.start({ canvas, slug: 'x' }, new ArrayBuffer(8));
  let prevented = false;
  const ev = { code: 'ArrowRight', preventDefault: () => { prevented = true; }, target: { tagName: 'INPUT', closest: () => ({}) } };
  fire('keydown', ev);
  player.applyInput();
  assert.equal(prevented, false, 'keydown inside an input was prevented');
  assert.equal(buttons.some(([bit, v]) => bit === 7 && v === 1), false, 'keydown inside an input pressed a joypad bit');
  fire('keyup', { code: 'ArrowRight', preventDefault() {}, target: { tagName: 'INPUT' } });
  player.applyInput();
  assert.deepEqual(buttons.filter(([bit]) => bit === 7).at(-1), [7, 0]);
  player.destroy();
});
''';


if __name__ == "__main__":
    unittest.main()
