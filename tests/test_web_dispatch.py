"""Hub player dispatch: manifest `player`/`rom_ext`/`clip_url`, adapter clip download, no-player stage.

The Chromium tests run whenever chromium and node are installed (CI included); set
DMK_BROWSER_TESTS=0 to skip them. ffmpeg is optional (a stub clip is used without it).
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from dmk.adapters.emu_qa import _server_url, is_valid_mp4, run_emu_qa
from dmk.validator import REPO_ROOT
from dmk import web as dmk_web
from dmk.web import build_web_showcase

_REAL_URLOPEN = urllib.request.urlopen  # captured at import, before any test can patch it
CHROMIUM = os.environ.get("DMK_CHROMIUM") or next(
    (p for p in map(shutil.which, ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")) if p), None)
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
GOOD_MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\0" * 4096
STUB_MP4 = b"\x00" * 2600  # what emu-qa returns for a 1-capture run: no ftyp box


class FakeEmuQa:
    """A local stand-in for the emu-qa HTTP API (response keys match the live server)."""

    def __init__(self, clip: bytes | None, *, with_mp4_url: bool = True) -> None:
        outer = self
        self.requests: list[str] = []
        self.clip = clip
        self.with_mp4_url = with_mp4_url

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *a: object) -> None:  # silence
                pass

            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("content-length") or 0))
                outer.requests.append(self.path)
                body = {"ok": True, "frame_count": 6, "contact_sheet_url": "/a/contact_sheet.png"}
                if outer.with_mp4_url:
                    body["mp4_url"] = "/a/clip.mp4"
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                outer.requests.append(self.path)
                data = PNG if self.path.endswith(".png") else outer.clip
                if data is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class TestAdapterClipDownload(unittest.TestCase):
    def setUp(self) -> None:
        # tests/test_doctor_round2.py patches urllib.request.urlopen from two threads at once; the
        # unpatch order is racy and can leave its mock installed for every later test in the process.
        # These tests talk to a real local server, so pin the real function for their duration.
        patcher = mock.patch("urllib.request.urlopen", _REAL_URLOPEN)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, clip: bytes | None, record: bool, with_mp4_url: bool = True) -> tuple[dict, Path, FakeEmuQa]:
        fake = FakeEmuQa(clip, with_mp4_url=with_mp4_url)
        self.addCleanup(fake.close)
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        rom = tmp / "game.gbc"
        rom.write_bytes(b"\0" * 64)
        out = tmp / "qa"
        return run_emu_qa(rom, [], out, record_mp4=record, emu_qa_url=fake.url), out, fake

    def test_valid_clip_is_saved_and_recorded(self) -> None:
        result, out, _ = self._run(GOOD_MP4, True)
        self.assertEqual((out / "qa-clip.mp4").read_bytes(), GOOD_MP4)
        self.assertEqual(result["local_clip"], "qa-clip.mp4")
        report = json.loads((out / "qa-report.json").read_text())
        self.assertEqual(report["local_clip"], "qa-clip.mp4")
        self.assertEqual(report["local_contact_sheet"], "qa-contact-sheet.png")

    def test_stub_without_ftyp_is_not_written(self) -> None:
        result, out, _ = self._run(STUB_MP4, True)
        self.assertFalse((out / "qa-clip.mp4").exists())
        self.assertNotIn("local_clip", result)
        self.assertIn("not a valid MP4", result["clip_warning"])
        self.assertIn("ftyp", result["clip_warning"])
        self.assertIn("clip_warning", json.loads((out / "qa-report.json").read_text()))

    def test_empty_clip_is_not_written(self) -> None:
        result, out, _ = self._run(b"", True)
        self.assertFalse((out / "qa-clip.mp4").exists())
        self.assertIn("clip_warning", result)

    def test_download_failure_is_a_warning_not_a_crash(self) -> None:
        result, out, _ = self._run(None, True)  # clip URL answers 404
        self.assertFalse((out / "qa-clip.mp4").exists())
        self.assertIn("clip download failed", result["clip_warning"])
        self.assertEqual(result["local_contact_sheet"], "qa-contact-sheet.png")

    def test_invalid_clip_removes_a_stale_good_one(self) -> None:
        fake = FakeEmuQa(STUB_MP4)
        self.addCleanup(fake.close)
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "qa").mkdir()
        (tmp / "qa" / "qa-clip.mp4").write_bytes(GOOD_MP4)
        rom = tmp / "g.gb"
        rom.write_bytes(b"\0" * 64)
        run_emu_qa(rom, [], tmp / "qa", record_mp4=True, emu_qa_url=fake.url)
        self.assertFalse((tmp / "qa" / "qa-clip.mp4").exists())

    def test_without_record_mp4_nothing_changes(self) -> None:
        result, out, fake = self._run(GOOD_MP4, False)
        self.assertFalse((out / "qa-clip.mp4").exists())
        self.assertNotIn("local_clip", result)
        self.assertNotIn("clip_warning", result)
        self.assertNotIn("/a/clip.mp4", fake.requests)
        self.assertEqual(result["local_contact_sheet"], "qa-contact-sheet.png")

    def test_no_clip_url_in_response_is_quiet(self) -> None:
        result, out, _ = self._run(GOOD_MP4, True, with_mp4_url=False)
        self.assertFalse((out / "qa-clip.mp4").exists())
        self.assertNotIn("local_clip", result)


class TestServerUrlContainment(unittest.TestCase):
    BASE = "http://emu-qa.example:8095"

    def test_absolute_path_is_joined(self) -> None:
        self.assertEqual(_server_url(self.BASE, "/a/clip.mp4"), self.BASE + "/a/clip.mp4")

    def test_everything_else_is_refused(self) -> None:
        for bad in ("file:///etc/passwd", "http://evil.example/x.mp4", "//evil.example/x", "a/b.mp4",
                    "/a\\..\\b", "/a\nb", "", None, 7, ["/a"]):
            self.assertIsNone(_server_url(self.BASE, bad), repr(bad))

    def test_ftyp_must_be_the_first_box(self) -> None:
        self.assertTrue(is_valid_mp4(GOOD_MP4))
        self.assertFalse(is_valid_mp4(b"\0" * 8 + b"ftyp" + b"\0" * 2))  # tag too late and tiny
        self.assertFalse(is_valid_mp4(b"\x00\x00\x00\x18junkisom" + b"\0" * 64))
        self.assertFalse(is_valid_mp4(b""))


class TestHostileServerResponse(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("urllib.request.urlopen", _REAL_URLOPEN)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run_with(self, body: dict) -> tuple[dict, Path]:
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *a: object) -> None:
                pass

            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("content-length") or 0))
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        rom = tmp / "g.gb"
        rom.write_bytes(b"\0" * 64)
        url = f"http://127.0.0.1:{server.server_address[1]}"
        return run_emu_qa(rom, [], tmp / "qa", record_mp4=True, emu_qa_url=url), tmp / "qa"

    def test_file_and_foreign_urls_are_warnings_not_crashes(self) -> None:
        for bad in ("file:///etc/hostname", "http://evil.example/c.mp4", "//evil.example/c.mp4"):
            result, out = self._run_with({"ok": True, "mp4_url": bad, "contact_sheet_url": bad})
            self.assertIn("same-origin", result["clip_warning"], bad)
            self.assertIn("same-origin", result["sheet_warning"], bad)
            self.assertNotIn("local_clip", result)
            self.assertNotIn("local_contact_sheet", result)
            self.assertFalse((out / "qa-clip.mp4").exists())
            self.assertFalse((out / "qa-contact-sheet.png").exists())

    def test_same_origin_download_failure_is_a_warning_not_a_crash(self) -> None:
        # The stub server only answers POST, so every GET is an HTTPError (501).
        result, out = self._run_with({"ok": True, "mp4_url": "/a/c.mp4", "contact_sheet_url": "/a/sheet.png"})
        self.assertIn("download failed", result["sheet_warning"])
        self.assertIn("download failed", result["clip_warning"])
        self.assertNotIn("local_contact_sheet", result)
        self.assertNotIn("local_clip", result)
        self.assertFalse((out / "qa-contact-sheet.png").exists())
        self.assertFalse((out / "qa-clip.mp4").exists())


class TestManifestDispatchFields(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp())
        cls.showcases = cls.tmp / "showcases"
        shutil.copytree(REPO_ROOT / "showcases", cls.showcases)
        (cls.showcases / "blockcraft-gb" / "qa" / "qa-clip.mp4").write_bytes(GOOD_MP4)
        cls.site = cls.tmp / "site"
        cls.manifest = build_web_showcase(cls.site, showcases_dir=cls.showcases)
        cls.by_slug = {s["slug"]: s for s in cls.manifest["showcases"]}

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_target_players_table(self) -> None:
        self.assertEqual(getattr(dmk_web, "TARGET_PLAYERS", None), {"gameboy": "binjgb", "gbc": "binjgb", "snes": "lakesnes"})

    def test_player_per_target(self) -> None:
        for slug, player in (("blockcraft-gb", "binjgb"), ("blockcraft-gbc", "binjgb"),
                             ("blockcraft-snes", "lakesnes")):
            self.assertEqual(self.by_slug[slug]["player"], player, slug)

    def test_every_entry_has_a_player(self) -> None:
        for sc in self.manifest["showcases"]:
            self.assertIn(sc["player"], ("binjgb", "lakesnes", "none"), sc["slug"])

    def test_rom_ext_is_the_artifact_suffix(self) -> None:
        for sc in self.manifest["showcases"]:
            self.assertEqual(sc["rom_ext"], Path(sc["rom_filename"]).suffix)
        self.assertEqual(self.by_slug["blockcraft-gbc"]["rom_ext"], ".gbc")
        self.assertEqual(self.by_slug["blockcraft-snes"]["rom_ext"], ".sfc")
        self.assertEqual(self.by_slug["blockcraft-gb"]["rom_ext"], ".gb")

    def test_clip_url_present_only_when_clip_exists_and_is_copied(self) -> None:
        sc = self.by_slug["blockcraft-gb"]
        self.assertEqual(sc["clip_url"], "qa/blockcraft-gb/qa-clip.mp4")
        self.assertEqual((self.site / sc["clip_url"]).read_bytes(), GOOD_MP4)
        self.assertIsNone(self.by_slug["blockcraft-gbc"]["clip_url"])
        self.assertIn("clip_url", self.by_slug["blockcraft-gbc"])

    def test_none_player_with_clip_copies_the_clip(self) -> None:
        """The `none` + `clip_url` combination, built for real (no browser needed)."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        showcases = tmp / "showcases"
        shutil.copytree(REPO_ROOT / "showcases", showcases)
        plan_path = showcases / "blockcraft-gb" / "demake-plan.yaml"
        self.assertIn("target_id: gameboy", plan_path.read_text(encoding="utf-8"))
        # A target without a browser core must come out as player "none"; the table is the contract.
        with mock.patch.dict(dmk_web.TARGET_PLAYERS, {"gameboy": "none"}):
            (showcases / "blockcraft-gb" / "qa" / "qa-clip.mp4").write_bytes(GOOD_MP4)
            manifest = build_web_showcase(tmp / "site", showcases_dir=showcases)
        sc = next(s for s in manifest["showcases"] if s["slug"] == "blockcraft-gb")
        self.assertEqual((sc["player"], sc["clip_url"]), ("none", "qa/blockcraft-gb/qa-clip.mp4"))
        self.assertEqual((tmp / "site" / sc["clip_url"]).read_bytes(), GOOD_MP4)

    def test_unlisted_target_defaults_to_none(self) -> None:
        self.assertEqual(dmk_web.TARGET_PLAYERS.get("nes", "none"), "none")

    def test_sort_order(self) -> None:
        slugs = [s["slug"] for s in self.manifest["showcases"]]
        order = {"blockcraft-gb": 0, "blockcraft-gbc": 1, "blockcraft-snes": 2, "blockcraft-nes": 3}
        self.assertEqual(slugs, sorted(slugs, key=lambda s: (order.get(s, 9), s)))
        self.assertLess(slugs.index("blockcraft-gb"), slugs.index("blockcraft-gbc"))
        self.assertLess(slugs.index("blockcraft-gbc"), slugs.index("blockcraft-snes"))


class TestHubSources(unittest.TestCase):
    def setUp(self) -> None:
        self.js = (REPO_ROOT / "web" / "showcase.js").read_text(encoding="utf-8")
        self.html = (REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")

    def test_dispatch_is_on_player_not_a_target_id_check(self) -> None:
        self.assertNotIn('const isSnes = sc.target_id === "snes"', self.js)
        self.assertIn("sc.player", self.js)
        for word in ('"binjgb"', '"lakesnes"', '"none"'):
            self.assertIn(word, self.js)

    def test_clip_stage_dom_contract(self) -> None:
        self.assertIn('id="clip-stage"', self.html)
        self.assertIn("clip-video", self.js)
        self.assertIn("LICENCES.md", self.js + self.html)
        self.assertIn('playerMode === "none" ? "none" : null', self.js)

    def test_headings_are_target_neutral(self) -> None:
        blob = self.js + self.html
        self.assertNotIn("DMG APU channels", blob)
        self.assertNotIn("DMG Button", blob)

    def test_architecture_doc_documents_dispatch(self) -> None:
        doc = (REPO_ROOT / "docs" / "WEB-ARCHITECTURE.md").read_text(encoding="utf-8")
        self.assertIn("Showcase player dispatch", doc)
        for word in ("binjgb", "lakesnes", "clip_url"):
            self.assertIn(word, doc)


def _stop_browser(proc: subprocess.Popen[bytes]) -> None:
    """Let the browser shut down its own helpers; kill it only if it does not exit."""
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)


def _remove_profile_tree(path: str, attempts: int = 10) -> None:
    """Remove the probe's temp tree while exiting profile writers may still touch it.

    Only the two errors that race produces are retried: a directory refilled before
    its rmdir, and an entry that vanished mid-walk.  The last attempt re-raises.
    """
    for attempt in range(1, attempts + 1):
        try:
            shutil.rmtree(path)
            return
        except OSError as exc:
            if exc.errno not in (errno.ENOTEMPTY, errno.ENOENT) or attempt == attempts:
                raise
            time.sleep(0.1 * attempt)


def _chromium_can_start() -> bool:
    """A chromium binary on PATH is not enough: hosted runners often ship one that
    cannot open a DevTools port (missing sandbox/libs, resource limits).  Probe it
    the same way the verifier scripts do so a broken browser skips these optional
    integration tests instead of turning every unrelated PR red."""
    tmp = tempfile.mkdtemp()
    try:
        profile = str(Path(tmp) / "profile")
        try:
            proc = subprocess.Popen(
                [CHROMIUM or "", "--headless=new", "--no-sandbox", "--disable-gpu",
                 "--no-first-run", "--mute-audio", "--disable-extensions",
                 "--disable-sync", "--disable-background-networking",
                 "--remote-debugging-port=0", f"--user-data-dir={profile}", "about:blank"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return False
        port_file = Path(profile) / "DevToolsActivePort"
        try:
            for _ in range(100):
                if port_file.is_file():
                    return True
                if proc.poll() is not None:
                    return False
                time.sleep(0.1)
            return False
        finally:
            _stop_browser(proc)
    finally:
        _remove_profile_tree(tmp)


BROWSER = unittest.skipUnless(
    os.environ.get("DMK_BROWSER_TESTS") != "0" and CHROMIUM and shutil.which("node")
    and _chromium_can_start(),
    "needs chromium (or DMK_CHROMIUM=path) that can start, and node; "
    "DMK_BROWSER_TESTS=0 disables",
)


def _make_clip(path: Path) -> None:
    """A real, decodable MP4 (ffmpeg testsrc), so the <video> element has something to load."""
    if shutil.which("ffmpeg"):
        for codec in (["-c:v", "libx264", "-pix_fmt", "yuv420p"], ["-c:v", "mpeg4"]):
            res = subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=160x144:rate=10",
                 "-t", "1", *codec, str(path)], capture_output=True, text=True, check=False)
            if res.returncode == 0 and path.stat().st_size:
                return
    path.write_bytes(GOOD_MP4)  # no encoder here: a valid-ftyp file still exercises serve + stage wiring


class FakeBrowserProc:
    """Stands in for the probe's Popen handle; `ignores_terminate` models a hung browser."""

    def __init__(self, *, ignores_terminate: bool = False) -> None:
        self.ignores_terminate = ignores_terminate
        self.calls: list[str] = []
        self.wait_timeouts: list[float | None] = []

    def poll(self) -> int | None:
        return None

    def terminate(self) -> None:
        self.calls.append("terminate")

    def kill(self) -> None:
        self.calls.append("kill")

    def wait(self, timeout: float | None = None) -> int:
        self.calls.append("wait")
        self.wait_timeouts.append(timeout)
        if self.ignores_terminate and "kill" not in self.calls:
            raise subprocess.TimeoutExpired("chromium", timeout or 0)
        return 0


class TestChromiumProbeCleanup(unittest.TestCase):
    """Browser profile writers can outlive the browser and race the profile removal."""

    def _probe(self, faults: list[OSError], proc: FakeBrowserProc | None = None) -> tuple[bool, list[Path]]:
        """Run the real probe on a fake browser; each rmtree call consumes one fault."""
        proc = proc or FakeBrowserProc()
        real_rmtree = shutil.rmtree
        self.removals: list[Path] = []

        def popen(argv: list[str], **_: object) -> FakeBrowserProc:
            profile = Path(next(a for a in argv if a.startswith("--user-data-dir=")).split("=", 1)[1])
            (profile / "Default").mkdir(parents=True)
            (profile / "DevToolsActivePort").write_text("1\n", encoding="utf-8")
            self.addCleanup(real_rmtree, profile.parent, True)
            return proc

        def rmtree(path: str, **kw: Any) -> None:
            self.removals.append(Path(path))
            if faults:
                raise faults.pop(0)
            real_rmtree(path, **kw)

        with mock.patch("subprocess.Popen", popen), mock.patch("shutil.rmtree", rmtree):
            started = _chromium_can_start()
        return started, self.removals

    def test_transient_enotempty_is_retried_until_the_profile_is_gone(self) -> None:
        started, removals = self._probe([OSError(errno.ENOTEMPTY, "Directory not empty")])
        self.assertTrue(started)
        self.assertEqual(len(removals), 2)
        self.assertFalse(removals[-1].exists())

    def test_entry_vanishing_during_removal_is_retried(self) -> None:
        started, removals = self._probe([FileNotFoundError(errno.ENOENT, "No such file or directory")])
        self.assertTrue(started)
        self.assertFalse(removals[-1].exists())

    def test_persistent_enotempty_raises_after_a_bounded_number_of_attempts(self) -> None:
        faults = [OSError(errno.ENOTEMPTY, "Directory not empty") for _ in range(1000)]
        with self.assertRaises(OSError) as caught:
            self._probe(faults)
        self.assertEqual(caught.exception.errno, errno.ENOTEMPTY)
        self.assertGreater(len(self.removals), 1)
        self.assertLessEqual(len(self.removals), 20)

    def test_unrelated_cleanup_error_is_raised_without_a_retry(self) -> None:
        with self.assertRaises(PermissionError):
            self._probe([PermissionError(errno.EACCES, "Permission denied")])
        self.assertEqual(len(self.removals), 1)

    def test_browser_is_asked_to_exit_before_it_is_killed(self) -> None:
        proc = FakeBrowserProc()
        self._probe([], proc)
        self.assertEqual(proc.calls, ["terminate", "wait"])
        self.assertIsNotNone(proc.wait_timeouts[0])

    def test_hung_browser_is_killed_after_a_bounded_wait(self) -> None:
        proc = FakeBrowserProc(ignores_terminate=True)
        started, _ = self._probe([], proc)
        self.assertTrue(started)
        self.assertEqual(proc.calls, ["terminate", "wait", "kill", "wait"])
        self.assertNotIn(None, proc.wait_timeouts)


@BROWSER
class TestDispatchInChromium(unittest.TestCase):
    def _node(self, script: str, *args: str) -> subprocess.CompletedProcess[str]:
        res = subprocess.run(["node", str(REPO_ROOT / script), *args, "--chromium", CHROMIUM or ""],
                             capture_output=True, text=True, timeout=300, check=False)
        print(res.stdout)
        return res

    def test_blockcraft_gbc_renders_more_than_four_colours(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            res = self._node("tools/verify_web_snes.mjs", "--site", str(site), "--out", str(Path(tmp) / "shots"),
                             "--slug", "blockcraft-gbc")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("gbc_colours", res.stdout)

    def test_player_none_showcase_shows_download_and_clip_and_starts_no_emulator(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            manifest = build_web_showcase(site)
            base = next(s for s in manifest["showcases"] if s["slug"] == "blockcraft-gb")
            rom_rel = "roms/blockcraft-nes/blockcraft-98.nes"
            (site / rom_rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(site / base["rom_url"], site / rom_rel)
            clip_rel = "qa/blockcraft-nes/qa-clip.mp4"
            (site / clip_rel).parent.mkdir(parents=True, exist_ok=True)
            _make_clip(site / clip_rel)
            nes = {**base, "slug": "blockcraft-nes", "id": "blockcraft-nes", "title": "BlockCraft (NES)",
                   "target_id": "nes", "target_name": "NES", "player": "none", "rom_ext": ".nes",
                   "rom_url": rom_rel, "rom_filename": "blockcraft-98.nes", "clip_url": clip_rel,
                   "contact_sheet_url": None, "help_cards_url": None}
            # The real blockcraft-nes showcase may already be bundled; the synthetic entry replaces it.
            manifest["showcases"] = [s for s in manifest["showcases"] if s["slug"] != "blockcraft-nes"]
            manifest["showcases"].append(nes)
            (site / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            res = self._node("tools/verify_web_snes.mjs", "--site", str(site), "--out", str(Path(tmp) / "shots"),
                             "--slug", "blockcraft-nes")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            reg = self._node("tests/browser/hub_regressions.mjs", "--site", str(site))
            self.assertEqual(reg.returncode, 0, reg.stdout + reg.stderr)
            self.assertIn("to the no-player blockcraft-nes", reg.stdout)

    def test_existing_hub_regressions_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            reg = self._node("tests/browser/hub_regressions.mjs", "--site", str(site))
            print(reg.stderr)
            self.assertEqual(reg.returncode, 0, reg.stdout + reg.stderr)


if __name__ == "__main__":
    unittest.main()
