"""Mesh viewer: layout/security, Node GLB unit suite, headless Chromium proof."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MESH = REPO / "web" / "mesh"
EXPECTED_IDS = ["retro_totem_ps1", "retro_totem_n64", "lowpoly_crate_ps1", "retro_totem_dkc"]


class TestLayout(unittest.TestCase):
    def test_package_json(self) -> None:
        self.assertEqual(json.loads((MESH / "package.json").read_text(encoding="utf-8")),
                         {"type": "module"})

    def test_glb_is_dom_free(self) -> None:
        text = (MESH / "glb.js").read_text(encoding="utf-8")
        for banned in ("document.", "window.", "Date.now", "setTimeout", "performance."):
            self.assertNotIn(banned, text, banned)

    def test_no_cdn_or_retired_player(self) -> None:
        for path in sorted(MESH.rglob("*")):
            if path.is_file() and path.suffix in (".html", ".js", ".css"):
                text = path.read_text(encoding="utf-8")
                for banned in ("http://", "https://", "cdn."):
                    self.assertNotIn(banned, text, f"{path}: {banned}")

    def test_required_files(self) -> None:
        for name in ("index.html", "mesh.css", "glb.js", "renderer.js", "viewer.js",
                     "main.js", "SOURCES.md"):
            self.assertTrue((MESH / name).is_file(), name)

    def test_build_ships_mesh_and_demo_manifest(self) -> None:
        from dmk.web import build_web_showcase
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_web_showcase(site)
            self.assertTrue((site / "mesh" / "index.html").is_file())
            for name in ("mesh.css", "glb.js", "renderer.js", "viewer.js", "main.js"):
                self.assertTrue((site / "mesh" / name).is_file(), name)
            manifest = json.loads((site / "mesh" / "demos" / "index.json").read_text(encoding="utf-8"))
            self.assertEqual([d["id"] for d in manifest["demos"]], EXPECTED_IDS)
            for demo in manifest["demos"]:
                for key in ("glb", "report"):
                    self.assertTrue((site / "mesh" / "demos" / demo[key]).is_file(), demo[key])
                if demo["spriteSheet"]:
                    self.assertTrue((site / "mesh" / "demos" / demo["spriteSheet"]).is_file())
                else:
                    self.assertIsNone(demo["spriteSheet"])

    def test_minimal_web_src_without_mesh_still_builds(self) -> None:
        from dmk.web import build_web_showcase
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "web"; (src / "vendor").mkdir(parents=True)
            for name in ("lakesnes.js", "lakesnes.wasm", "LICENSE.lakesnes", "lakesnes.build.json"):
                (src / "vendor" / name).write_text("// stub\n", encoding="utf-8")
            (src / "index.html").write_text("<html></html>\n", encoding="utf-8")
            (root / "empty").mkdir()
            site = root / "site"
            build_web_showcase(site, web_src_dir=src, showcases_dir=root / "empty")
            self.assertTrue((site / "index.html").is_file())

    def test_hub_nav_mesh_after_wiki_preserving_rooms(self) -> None:
        hub = (REPO / "web" / "index.html").read_text(encoding="utf-8")
        wiki = hub.index('id="nav-wiki"')
        mesh = hub.index('<a id="nav-mesh" class="btn btn-ghost" href="./mesh/index.html">3D Mesh</a>')
        tty = hub.index('id="nav-tty"')
        punch = hub.index('id="nav-punch"')
        self.assertLess(wiki, mesh)
        self.assertLess(mesh, tty)
        self.assertLess(tty, punch)
        self.assertIn('href="./tty/"', hub)
        self.assertIn('href="./punch/"', hub)
        self.assertIn('id="hub-wiki-search"', hub)
        self.assertIn('id="rom-upload"', hub)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestNodeSuite(unittest.TestCase):
    def test_glb_node_tests_pass(self) -> None:
        from dmk.mesh import MeshBakeOptions, bake_mesh, build_retro_totem
        with tempfile.TemporaryDirectory() as tmp:
            glb = Path(tmp) / "totem_ps1.glb"
            glb.write_bytes(bake_mesh(build_retro_totem(), MeshBakeOptions(preset="ps1")).glb_bytes)
            env = dict(os.environ, DMK_TEST_GLB=str(glb))
            proc = subprocess.run(
                ["node", "--test", "--test-reporter=tap", "tests/js/mesh/glb.test.mjs"],
                capture_output=True, text=True, timeout=300, check=False, cwd=REPO, env=env)
            self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-3000:])
            self.assertRegex(proc.stdout, r"(?m)^# fail 0$")


@unittest.skipUnless(os.environ.get("DMK_BROWSER_TESTS") == "1", "set DMK_BROWSER_TESTS=1")
class TestBrowser(unittest.TestCase):
    def test_three_backends_and_hub(self) -> None:
        from tests.test_web_snes import _find_chromium
        from dmk.web import build_web_showcase
        chromium = _find_chromium()
        self.assertIsNotNone(chromium, "chromium not found")
        self.assertIsNotNone(shutil.which("node"), "node not found")
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"; shots = Path(tmp) / "shots"
            build_web_showcase(site)
            proc = subprocess.run(
                ["node", "tools/verify_web_mesh.mjs", "--site", str(site), "--out", str(shots),
                 "--check-hub", "--chromium", chromium],
                capture_output=True, text=True, timeout=600, check=False, cwd=REPO)
            self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-4000:])
            self.assertIn("backendsVerified=webgl2,webgl,software2d", proc.stdout)
            self.assertIn("consoleErrors=0 foreignRequests=0", proc.stdout)
            for name in ("mesh_desktop_ps1.png", "mesh_desktop_n64.png",
                         "mesh_desktop_crt.png", "mesh_mobile_320.png"):
                self.assertTrue((shots / name).is_file() and (shots / name).stat().st_size > 0, name)
