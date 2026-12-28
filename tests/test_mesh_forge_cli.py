"""Mesh Forge ticket 3: CLI bake/check, contact sheet and command coexistence."""
import contextlib
import inspect
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dmk import cli
from dmk.mesh import (MeshBakeOptions, bake_mesh, build_retro_totem,
                      render_mesh_contact_sheet, write_glb)
from dmk.rules.profiles import _png_pixels

PRESETS = ("ps1", "n64", "dkc")
DKC_FILES = {"tiles.chr", "tilemap.bin", "palette.pal", "art_assets.h", "spritesheet.png"}


def pack(doc, data):
    """Minimal GLB writer used only to build an invalid multi-primitive fixture."""
    body = json.dumps(doc).encode()
    body += b" " * (-len(body) % 4)
    payload = data + b"\0" * (-len(data) % 4)
    chunks = (struct.pack("<I4s", len(body), b"JSON") + body
              + struct.pack("<I4s", len(payload), b"BIN\0") + payload)
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def glb_json(raw):
    return json.loads(raw[20:20 + struct.unpack_from("<I", raw, 12)[0]])


def run(argv):
    """Capture CLI stdout/stderr and return (rc, out, err)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(argv)
    return rc, out.getvalue(), err.getvalue()


class TestMeshBakeCLI(unittest.TestCase):
    def test_bake_preview_json_for_all_presets(self):
        with tempfile.TemporaryDirectory() as tmp:
            for preset in PRESETS:
                with self.subTest(preset=preset):
                    out = str(Path(tmp) / preset)
                    rc, stdout, stderr = run(["mesh", "bake", "builtin:retro_totem",
                                              "--preset", preset, "--out", out,
                                              "--preview", "--json"])
                    self.assertEqual((rc, stderr), (0, ""))
                    report = json.loads(stdout)
                    self.assertTrue(report["ok"])
                    self.assertEqual(report["preview_png"], "preview.png")
                    self.assertIn("mesh_report.json", report["files"])
                    self.assertIn("model.glb", report["files"])
                    path = Path(out)
                    self.assertEqual(json.loads((path / "mesh_report.json").read_text()),
                                     report)
                    pixels, width, height = _png_pixels(path / "preview.png")
                    self.assertEqual((width, height), (356, 576))
                    self.assertLessEqual(width, 1365)
                    self.assertLessEqual(height, 4096)
                    self.assertEqual(len(pixels), width * height)
                    self.assertTrue((path / "model.glb").read_bytes().startswith(b"glTF"))
                    if preset == "dkc":
                        self.assertTrue(DKC_FILES.issubset(set(report["files"])))
                        for name in DKC_FILES:
                            self.assertTrue((path / name).stat().st_size > 0, name)
                        self.assertLessEqual(report["dkc_snes"]["used_color_count"], 16)

    def test_dkc_artifact_bytes_match_baker(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "dkc"
            rc, stdout, _ = run(["mesh", "bake", "builtin:retro_totem", "--preset", "dkc",
                                 "--out", str(out), "--json"])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(stdout)["ok"])
            packed = bake_mesh(build_retro_totem(), MeshBakeOptions(preset="dkc")).dkc_packed
            self.assertEqual((out / "tiles.chr").read_bytes(), packed.chr_bytes)
            self.assertEqual((out / "tilemap.bin").read_bytes(), packed.tilemap_bytes)
            self.assertEqual((out / "palette.pal").read_bytes(), packed.palette_bytes)
            self.assertEqual((out / "art_assets.h").read_text(), packed.c_header)

    def test_bake_budget_failure_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "fail"
            rc, stdout, stderr = run(["mesh", "bake", "builtin:retro_totem",
                                      "--preset", "ps1", "--out", str(out),
                                      "--max-tris", "4", "--json"])
            self.assertEqual(rc, 1)
            self.assertEqual(stderr, "")
            payload = json.loads(stdout)
            self.assertFalse(payload["ok"])
            self.assertIn("error", payload)
            on_disk = json.loads((out / "mesh_report.json").read_text())
            self.assertFalse(on_disk["ok"])
            self.assertEqual(on_disk["error"], payload["error"])

    def test_unusable_out_still_emits_one_json_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            blocked = Path(tmp) / "regular_file"
            blocked.write_text("not a directory", encoding="utf-8")
            rc, stdout, stderr = run(["mesh", "bake", "builtin:retro_totem",
                                      "--preset", "ps1", "--out", str(blocked), "--json"])
            self.assertEqual(rc, 1)
            self.assertEqual(len(stdout.splitlines()), 1)
            payload = json.loads(stdout)
            self.assertFalse(payload["ok"])
            self.assertTrue(payload["error"])
            self.assertTrue(payload["report_write_error"])
            self.assertEqual(stderr, "")

    def test_bake_without_json_prints_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, stdout, stderr = run(["mesh", "bake", "builtin:retro_totem",
                                      "--preset", "n64", "--out", str(Path(tmp) / "n64")])
            self.assertEqual((rc, stderr), (0, ""))
            self.assertRegex(stdout, r"^mesh: n64 -> .*\(\d+ tris, \d+ B tex, \d+ colors\)")


class TestMeshCheckCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        baked = bake_mesh(build_retro_totem())
        self.glb = self.root / "model.glb"
        write_glb(baked.mesh, self.glb)

    def tearDown(self):
        self.tmp.cleanup()

    def test_check_pass_and_failures(self):
        rc, stdout, _ = run(["mesh", "check", str(self.glb), "--preset", "ps1", "--json"])
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(stdout)["ok"])

        rc, stdout, _ = run(["mesh", "check", str(self.glb), "--preset", "ps1",
                             "--max-tris", "4", "--json"])
        self.assertEqual(rc, 1)
        report = json.loads(stdout)
        self.assertFalse(report["ok"])
        self.assertTrue(report["errors"])

        rc, stdout, _ = run(["mesh", "check", str(self.glb), "--preset", "n64",
                             "--tmem-limit", "4608", "--json"])
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(stdout)["ok"])

    def test_check_bad_inputs(self):
        corrupt = self.root / "corrupt.glb"
        corrupt.write_bytes(b"not a glb" * 16)
        broken = self.root / "missing.glb"
        multi = self.root / "multi.glb"
        mesh = build_retro_totem()
        glb = write_glb(mesh)
        doc = glb_json(glb)
        prim = doc["meshes"][0]["primitives"][0]
        doc["meshes"][0]["primitives"].append(json.loads(json.dumps(prim)))
        size = struct.unpack_from("<I", glb, 12)[0]
        multi.write_bytes(pack(doc, glb[28 + size:]))
        for source in (corrupt, broken, multi):
            with self.subTest(source=source.name):
                rc, stdout, _ = run(["mesh", "check", str(source), "--preset", "ps1", "--json"])
                self.assertEqual(rc, 1)
                payload = json.loads(stdout)
                self.assertFalse(payload["ok"])
                self.assertTrue(payload["error"])

    def test_check_human_output(self):
        rc, stdout, _ = run(["mesh", "check", str(self.glb), "--preset", "ps1"])
        self.assertEqual(rc, 0)
        self.assertIn("mesh check: ps1 PASS", stdout)


class TestMeshPreview(unittest.TestCase):
    def test_invalid_panel_sizes(self):
        result = bake_mesh(build_retro_totem())
        with tempfile.TemporaryDirectory() as tmp:
            for size in (32, 1024, 160.0):
                with self.subTest(size=size):
                    self.assertRaises(ValueError, render_mesh_contact_sheet, result,
                                      Path(tmp) / "bad.png", size)

    def test_panel_size_extremes(self):
        result = bake_mesh(build_retro_totem())
        with tempfile.TemporaryDirectory() as tmp:
            for size in (64, 160, 512):
                with self.subTest(size=size):
                    path = Path(tmp) / f"sheet_{size}.png"
                    render_mesh_contact_sheet(result, path, size)
                    _, width, height = _png_pixels(path)
                    self.assertEqual(width, 2 * size + 36)
                    self.assertEqual(height, 3 * (size + 16) + 48)
                    self.assertLessEqual(width, 1365)
                    self.assertLessEqual(height, 4096)

    def test_dkc_preview_uses_packed_pixels(self):
        result = bake_mesh(build_retro_totem(), MeshBakeOptions(preset="dkc"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dkc.png"
            render_mesh_contact_sheet(result, path, 64)
            pixels, width, height = _png_pixels(path)
            self.assertEqual((width, height), (164, 288))
            source = set(tuple(px) for row in result.dkc_packed.quantized_rgb for px in row)
            scale = min(64 / 256, 64 / 128)
            dw, dh = round(256 * scale), round(128 * scale)
            ox, oy = (64 - dw) // 2, (64 - dh) // 2
            panel_y0 = 12 + 2 * (64 + 16 + 12)
            panel = [pixels[(panel_y0 + oy + y) * width + 12 + ox + x]
                     for y in range(dh) for x in range(dw)]
            self.assertTrue(set(panel))
            self.assertTrue(set(panel).issubset(source))


class TestCLICompatibility(unittest.TestCase):
    def test_existing_subcommands_remain_registered(self):
        for command, argv, target in (
            ("targets", ["targets"], "cmd_targets"),
            ("check", ["check", "missing"], "cmd_check"),
            ("cutsheet", ["cutsheet", "missing"], "cmd_cutsheet"),
            ("build", ["build", "missing"], "cmd_build"),
            ("qa", ["qa", "missing"], "cmd_qa"),
            ("art", ["art", "builtin:x", "--target", "gb", "-o", "out"], "cmd_art"),
            ("web", ["web", "-o", "out"], "cmd_web"),
            ("wiki", ["wiki", "-o", "out"], "cmd_wiki"),
            ("doctor", ["doctor"], "cmd_doctor"),
            ("migrate", ["migrate", "missing.yaml"], "cmd_migrate"),
            ("new-target", ["new-target", "x"], "cmd_new_target"),
            ("conformance", ["conformance", "x"], "cmd_conformance"),
        ):
            with self.subTest(command=command):
                with mock.patch.object(cli, target, return_value=0) as handler:
                    self.assertEqual(cli.main(argv), 0)
                    handler.assert_called_once()

    def test_qa_terminal_dispatch_precedes_rom_lookup(self):
        source = inspect.getsource(cli.cmd_qa)
        terminal = source.index('["adapter"] == "terminal"')
        rom = source.index("first_rom(")
        self.assertLess(terminal, rom)
        self.assertRaises(SystemExit, cli.main, ["mesh"])


if __name__ == "__main__":
    unittest.main()
