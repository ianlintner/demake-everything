"""Mesh Forge ticket 3: CLI bake/check, contact sheet and command coexistence."""
import contextlib
import io
import json
import struct
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock
from dmk import cli
import dmk.mesh.io as mesh_io
from dmk.mesh import (BakeResult, MeshBakeOptions, bake_mesh, build_retro_totem, get_preset,
                      render_mesh_contact_sheet, write_glb)
from dmk.mesh.io import MeshData, TextureImage, compute_vertex_normals
from dmk.mesh.preview import (
    _albedo_panel, _ao_panel, _glyph, _glyph_bounds, _label, _line, _normal_panel, _project,
    _retro_panel, _sample, _sample_3point, _summary_panel, _text_width, _wire_panel, _wrap,
)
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
                    rc, stdout, stderr = run(["mesh", "bake", "builtin:retro_totem", "--preset", preset, "--out", out, "--preview", "--json"])
                    self.assertEqual((rc, stderr), (0, ""))
                    report = json.loads(stdout)
                    self.assertTrue(report["ok"]); self.assertEqual(report["preview_png"], "preview.png")
                    self.assertIn("mesh_report.json", report["files"]); self.assertIn("model.glb", report["files"])
                    path = Path(out)
                    self.assertEqual(json.loads((path / "mesh_report.json").read_text()), report)
                    pixels, width, height = _png_pixels(path / "preview.png")
                    self.assertEqual((width, height), (356, 576)); self.assertLessEqual(width, 1365)
                    self.assertLessEqual(height, 4096); self.assertEqual(len(pixels), width * height)
                    self.assertTrue((path / "model.glb").read_bytes().startswith(b"glTF"))
                    if preset == "dkc":
                        self.assertTrue(DKC_FILES.issubset(set(report["files"])))
                        for name in DKC_FILES:
                            self.assertTrue((path / name).stat().st_size > 0, name)
                        self.assertLessEqual(report["dkc_snes"]["used_color_count"], 16)
    def test_dkc_artifact_bytes_match_baker(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "dkc"
            rc, stdout, _ = run(["mesh", "bake", "builtin:retro_totem", "--preset", "dkc", "--out", str(out), "--json"])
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
            rc, stdout, stderr = run(["mesh", "bake", "builtin:retro_totem", "--preset", "ps1", "--out", str(out), "--max-tris", "4", "--json"])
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
            rc, stdout, stderr = run(["mesh", "bake", "builtin:retro_totem", "--preset", "ps1", "--out", str(blocked), "--json"])
            self.assertEqual(rc, 1)
            self.assertEqual(len(stdout.splitlines()), 1)
            payload = json.loads(stdout)
            self.assertFalse(payload["ok"])
            self.assertTrue(payload["error"])
            self.assertTrue(payload["report_write_error"])
            self.assertEqual(stderr, "")
    def test_bake_without_json_prints_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "n64"
            with mock.patch.object(mesh_io, "_walk", wraps=mesh_io._walk) as walk:
                rc, stdout, stderr = run(["mesh", "bake", "builtin:retro_totem", "--preset", "n64", "--out", str(out)])
            self.assertEqual(sum(c.args[0] == out.resolve() for c in walk.call_args_list), 1)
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
        rc, stdout, _ = run(["mesh", "check", str(self.glb), "--preset", "ps1", "--max-tris", "4", "--json"])
        self.assertEqual(rc, 1)
        report = json.loads(stdout)
        self.assertFalse(report["ok"])
        self.assertTrue(report["errors"])
        rc, stdout, _ = run(["mesh", "check", str(self.glb), "--preset", "n64", "--tmem-limit", "4608", "--json"])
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
                    self.assertRaises(ValueError, render_mesh_contact_sheet, result, Path(tmp) / "bad.png", size)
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
            path = Path(tmp) / "nested" / "dkc.png"
            self.assertEqual(render_mesh_contact_sheet(result, str(path), 64), path)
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
        from types import SimpleNamespace
        plan = {"target_id": "tty", "qa_script": "x", "artifacts": []}
        args = SimpleNamespace(showcase=".", profile=None, mp4=False, targets_dir=None)
        P = mock.patch.object
        with P(cli, "validate_demake", return_value=SimpleNamespace(ok=True, errors=[])), P(cli, "load_showcase_ir", return_value=("ir", plan, None)), P(cli, "load_target_platform", return_value=("p", {"emulator": {"adapter": "terminal"}})), P(cli, "effective_profile_id", return_value=None), P(cli, "first_rom") as rom, P(cli, "_qa_terminal", return_value=0) as terminal:
            self.assertEqual(cli.cmd_qa(args), 0)
        terminal.assert_called_once()
        rom.assert_not_called()
        self.assertRaises(SystemExit, cli.main, ["mesh"])
# --- Regressions for published draft-preview findings (PR #47) ---
class TestRotatedFit(unittest.TestCase):
    def test_every_projected_vertex_and_rendered_edge_inside_panel(self):
        from dmk.mesh import build_lowpoly_crate
        for mesh in (build_lowpoly_crate(), build_retro_totem()):
            for size in (64, 160, 512):
                with self.subTest(mesh=mesh.name, size=size):
                    _, screen, depth = _project(mesh, size)
                    for x, y in screen:
                        self.assertGreaterEqual(x, 2)
                        self.assertLess(x, size - 2)
                        self.assertGreaterEqual(y, 2)
                        self.assertLess(y, size - 2)
                    rows = _wire_panel(size, mesh, screen, depth)
                    xs = [x for row in rows for x, c in enumerate(row) if c == (56, 210, 230)]
                    ys = [y for row in rows for c in row if c == (56, 210, 230)]
                    self.assertTrue(xs)
                    self.assertGreaterEqual(min(xs), 2)
                    self.assertLessEqual(max(xs), size - 3)
                    self.assertGreaterEqual(min(ys), 2)
                    self.assertLessEqual(max(ys), size - 3)
    def test_ps1_snaps_screen_geometry_before_rasterising(self):
        white = TextureImage(64, 64, [[(255, 255, 255)] * 64 for _ in range(64)])
        pos = [(0., 0., 0.), (1., 0., 0.), (0., 0., 1.)]
        mesh = MeshData("tri", pos, compute_vertex_normals(pos, [(0, 1, 2)]), [(0., 0.), (1., 0.), (0., 1.)], [(198, 206, 222, 255)] * 3, [(0, 1, 2)], white)
        result = BakeResult(get_preset("ps1"), mesh, b"", [(0, 0, 0)], {})
        tri = [(4.4, 4.4), (13.6, 5.4), (6.4, 14.6)]
        rows = _retro_panel(32, result, tri, [0., 0., 0.])
        # (5,8) is strictly outside the unsnapped triangle and inside the snapped one.
        self.assertNotEqual(rows[8][5], (16, 20, 32))
        # White texture modulates COLOR_0 exactly once (no second darkening).
        lit = [c for row in rows for c in row if c != (16, 20, 32)]
        self.assertTrue(lit)
        self.assertTrue(all(all(abs(a - b) <= 1 for a, b in zip(c, (198, 206, 222)))
                            for c in lit))
        # An untextured mesh keeps white COLOR_0 rather than a checkerboard.
        plain = MeshData("tri", pos, mesh.normals, mesh.uvs, [(255, 255, 255, 255)] * 3, mesh.indices)
        untextured = BakeResult(get_preset("ps1"), plain, b"", [(0, 0, 0)], {})
        plain_rows = _retro_panel(32, untextured, tri, [0., 0., 0.])
        ink = [c for row in plain_rows for c in row if c != (16, 20, 32)]
        self.assertTrue(ink)
        self.assertTrue(all(all(v >= 254 for v in c) for c in ink))
class TestLabelBands(unittest.TestCase):
    def test_complete_two_line_captions_inside_16px_bands(self):
        self.assertEqual(_glyph_bounds("I"), (1, 3))
        self.assertEqual(_glyph_bounds("A"), (0, 4))
        self.assertEqual(_text_width("III"), 11)
        self.assertEqual(_wrap("1. WIREFRAME + TRIS", 64, 2), ["1. WIREFRAME", "+ TRIS"])
        self.assertEqual(_wrap("DITHER BAYER4X4", 60, 2), ["DITHER", "BAYER4X4"])
        result = bake_mesh(build_retro_totem())
        for size in (64, 160, 512):
            with self.subTest(size=size):
                path = Path(tempfile.mkdtemp()) / "sheet.png"
                render_mesh_contact_sheet(result, path, size)
                px, w, h = _png_pixels(path)
                sheet_w = 2 * size + 36
                self.assertEqual((w, h), (sheet_w, 3 * (size + 16) + 48))
                for i in range(6):
                    band = 12 + i // 2 * (size + 16 + 12) + size
                    x0 = 12 + i % 2 * (size + 12)
                    for x in range(x0, x0 + size):
                        self.assertEqual(px[(band + 15) * w + x], (14, 17, 23))
                    # Ink only in the two 7px lines (rows 0..6, 8..14); row 7
                    # is the inter-line gap and row 15 is the bottom margin.
                    for gy in (7, 15):
                        for x in range(x0, x0 + size):
                            self.assertNotEqual(px[(band + gy) * w + x], (232, 237, 242))
                    self.assertTrue(any(px[(band + gy) * w + x] == (232, 237, 242)
                                        for gy in list(range(7)) + list(range(8, 15))
                                        for x in range(x0, x0 + size)),
                                    f"missing caption ink for label {i} at size {size}")
    def test_summary_at_64_has_all_fields_and_no_separator_over_glyphs(self):
        self.assertEqual(_wrap("DITHER BAYER4X4", 60, 2), ["DITHER", "BAYER4X4"])
        result = bake_mesh(build_retro_totem())
        path = Path(tempfile.mkdtemp()) / "sheet.png"
        render_mesh_contact_sheet(result, path, 64)
        px, w, _ = _png_pixels(path)
        x0, y0 = 12 + 64 + 12, 12 + 2 * (64 + 16 + 12)
        rows = [[px[(y0 + y) * w + x0 + x] for x in range(64)] for y in range(64)]
        bands = [any(c != (16, 20, 32) for row in rows[y:y + 8] for c in row)
                 for y in range(0, 64, 8)]
        self.assertEqual(sum(bands), 8)
        self.assertTrue(any(c == (144, 206, 108) for row in rows for c in row))
        self.assertFalse(any(c == (239, 68, 68) for row in rows for c in row))
        # 8 x 8px lines fill rows 0..62; the final row is a clean bottom margin.
        self.assertTrue(all(c == (16, 20, 32) for c in rows[63]))
    def test_n64_uses_3point_filter_and_ps1_uses_nearest(self):
        tex = TextureImage(2, 2, [[(0, 0, 0), (90, 90, 90)], [(180, 180, 180), (240, 240, 240)]])
        self.assertEqual(_sample(tex, .1, .1), (0, 0, 0))
        # Half-texel sampling: texel centres are exact, off-centres interpolate.
        self.assertEqual(_sample_3point(tex, .25, .25), (0, 0, 0))
        self.assertEqual(_sample_3point(tex, .5, .5), (135, 135, 135))
        self.assertEqual(_sample_3point(tex, .1, .1), (81, 81, 81))
        # Asymmetric points on both sides of the texel diagonal.
        self.assertEqual(_sample_3point(tex, 3/8, 5/8), (157, 157, 157))
        self.assertEqual(_sample_3point(tex, 5/8, 3/8), (112, 112, 112))
        self.assertEqual(bake_mesh(build_retro_totem()).preset.filter_mode, "nearest")
        self.assertEqual(bake_mesh(build_retro_totem(), MeshBakeOptions(preset="n64")).preset.filter_mode, "n64_3point")
    def test_summary_status_guard_rejects_unfittable_field(self):
        result = bake_mesh(build_retro_totem())
        original = result.report["preset"]
        result.report["preset"] = "X" * 200
        with self.assertRaises(ValueError):
            _summary_panel(64, result)
        result.report["preset"] = original
    def test_missing_question_mark_glyph_renders_visibly(self):
        self.assertTrue(any("#" in row for row in _glyph("?")))
        self.assertGreater(_glyph_bounds("?")[1], _glyph_bounds("?")[0])
        rows = [[(16, 20, 32) for _ in range(16)] for _ in range(8)]
        _label(rows, "?", 0, 0, 16)
        self.assertIn((232, 237, 242), [c for row in rows for c in row])
    def test_separator_drawn_in_gap_without_covering_glyphs(self):
        result = bake_mesh(build_retro_totem())
        rows = _summary_panel(64, result)
        gaps = [rows[i * 8 + 7] for i in range(7)]
        self.assertTrue(any(c == (24, 30, 44) for row in gaps for c in row))
        for i in range(8):
            for gy in list(range(7)) + list(range(8, 15)):
                y = i * 8 + gy
                if y < 64:
                    self.assertNotIn((24, 30, 44), rows[y])
    def test_wireframe_uses_integer_bresenham(self):
        rows = [[(16, 20, 32) for _ in range(16)] for _ in range(16)]
        _line(rows, (1.4, 1.4), (14.7, 14.7), (56, 210, 230))
        ink = [(x, y) for y, row in enumerate(rows) for x, c in enumerate(row)
               if c == (56, 210, 230)]
        self.assertEqual(len(ink), 15)
        for (x, y), (xx, yy) in zip(ink, ink[1:]):
            self.assertLessEqual(abs((xx - x) - (yy - y)), 1)
            self.assertLessEqual(abs(xx - x), 1)
class TestVertexColorOnly(unittest.TestCase):
    def test_flat_colored_mesh_keeps_exact_color_0(self):
        positions = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)]
        mesh = MeshData("flat", positions, compute_vertex_normals(positions, [(0, 1, 2)]), [(0., 0.), (1., 0.), (0., 1.)], [(220, 40, 60, 255)] * 3, [(0, 1, 2)])
        _, screen, depth = _project(mesh, 160)
        samples = [c for row in _ao_panel(160, mesh, screen, depth) for c in row
                   if c != (16, 20, 32)]
        self.assertTrue(samples)
        self.assertTrue(all(c == (220, 40, 60) for c in samples))
    def test_failure_status_keeps_red_glyphs_at_small_sizes(self):
        original = bake_mesh(build_retro_totem())
        failed = replace(original, report={**original.report, "ok": False})
        for size in (64, 65, 66):
            with self.subTest(size=size):
                rows = _summary_panel(size, failed)
                ys = [y for y, row in enumerate(rows)
                      if (239, 68, 68) in row]
                # FAIL glyphs occupy exactly one intact 7px text line; the
                # bottom margin and the row below it must stay clean.
                self.assertEqual(len(ys), 7)
                self.assertEqual((min(ys), max(ys)), (56, 62))
                self.assertTrue(sum(c == (239, 68, 68) for row in rows for c in row) >= 20)
                self.assertEqual(rows[size - 1], [(16, 20, 32)] * size)
                # Red ink matches the real font glyphs, not a decorative bar.
                expected = [[(16, 20, 32)] * size for _ in range(size)]
                _label(expected, "STATUS: FAIL", 1, 56, size - 2, (239, 68, 68))
                self.assertEqual([[c for c in row if c == (239, 68, 68)]
                                  for row in rows[56:63]],
                                 [[c for c in row if c == (239, 68, 68)]
                                  for row in expected[56:63]])
class TestReviewRegressions(unittest.TestCase):
    def test_front_face_wins_depth_test(self):
        pos = [(10., 10., 0.), (50., 10., 0.), (10., 50., 0.)] * 2
        mesh = MeshData("overlap", pos, [(0., 0., 1.)] * 3 + [(1., 0., 0.)] * 3, [(0., 0.)] * 6, [(255, 0, 0, 255)] * 3 + [(0, 0, 255, 255)] * 3, [(0, 1, 2), (3, 4, 5)])
        screen = [(10., 10.), (50., 10.), (10., 50.)] * 2
        depth = [10.] * 3 + [-10.] * 3
        ink = [c for row in _ao_panel(64, mesh, screen, depth) for c in row
               if c != (16, 20, 32)]
        self.assertTrue(ink)
        self.assertTrue(all(c == (255, 0, 0) for c in ink))
        self.assertEqual(_normal_panel(64, mesh, screen, depth)[20][20], (127, 127, 255))
        self.assertEqual(_normal_panel(64, mesh, screen, depth[::-1])[20][20], (255, 127, 127))
        result = BakeResult(get_preset("ps1"), mesh, b"", [], {})
        self.assertTrue(any((255, 0, 0) in row
                            for row in _retro_panel(64, result, screen, depth)))
        self.assertEqual(_ao_panel(64, mesh, screen, depth)[0][0], (16, 20, 32))
    def test_subunit_mesh_still_fills_panel(self):
        k = 1e-10
        pos = [(0., 0., 0.), (k, 0., 0.), (0., k, 0.)]
        mesh = MeshData("tiny", pos, compute_vertex_normals(pos, [(0, 1, 2)]), [(0., 0.)] * 3, [(255, 255, 255, 255)] * 3, [(0, 1, 2)])
        _, screen, _ = _project(mesh, 160)
        self.assertGreater(max(p[0] for p in screen) - min(p[0] for p in screen), 120)
        self.assertGreater(max(p[1] for p in screen) - min(p[1] for p in screen), 120)
        self.assertTrue(any((56, 210, 230) in row
                            for row in _wire_panel(160, mesh, screen, [0.] * 3)))
    def test_symlink_destination_is_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, victim = Path(tmp) / "out", Path(tmp) / "victim"
            out.mkdir()
            (out / "preview.png").symlink_to(victim)
            with self.assertRaises(ValueError):
                render_mesh_contact_sheet(bake_mesh(build_retro_totem()), out / "preview.png", 64)
            self.assertFalse(victim.exists())
            real, link = Path(tmp) / "real", Path(tmp) / "link"
            real.mkdir()
            link.symlink_to(real, target_is_directory=True)
            render_mesh_contact_sheet(bake_mesh(build_retro_totem()), link / "preview.png", 64)
            self.assertTrue((real / "preview.png").exists())
    def test_retry_only_reads_a_bounded_failure_report(self):
        from dmk.mesh.presets import MAX_JSON
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "mesh_report.json"
            payload = b'{"ok": false}'.ljust(MAX_JSON, b' ')
            argv = ["mesh", "bake", "builtin:retro_totem", "--preset", "ps1", "--out", tmp, "--json"]
            report.write_bytes(payload + b' ')
            self.assertEqual(run(argv)[0], 1)
            self.assertEqual(report.read_bytes(), payload + b' ')
            report.write_bytes(payload)
            self.assertEqual(run(argv)[0], 0)
    def test_mid_publish_failure_rolls_back_and_allows_retry(self):
        real = cli.os.replace
        def flaky(tmp, name, **dirs):
            if name == "palette.pal":
                raise failure("injected")
            return real(tmp, name, **dirs)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            argv = ["mesh", "bake", "builtin:retro_totem", "--preset", "dkc", "--out", str(out), "--json"]
            with mock.patch.object(cli.os, "replace", side_effect=flaky):
                failure = KeyboardInterrupt
                self.assertRaises(KeyboardInterrupt, run, argv)
                self.assertEqual(list(out.iterdir()), [])
                failure = OSError
                rc, stdout, _ = run(argv)
            self.assertEqual(rc, 1); self.assertFalse(json.loads(stdout)["ok"])
            self.assertEqual([p.name for p in out.iterdir()], ["mesh_report.json"])
            rc, stdout, _ = run(["mesh", "bake", "builtin:retro_totem", "--preset", "dkc", "--out", str(out), "--json"])
            self.assertEqual(rc, 0)
    def test_failed_bake_publishes_no_model_and_rejects_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            def bake(src, preset, *opts):
                rc, stdout, _ = run(["mesh", "bake", src, "--preset", preset, "--out", str(out), "--json", *opts])
                self.assertIs(json.loads(stdout)["ok"], rc == 0)
                return rc, json.loads(stdout)
            source = "builtin:retro_totem"
            self.assertEqual(bake(source, "ps1", "--panel-size", "63", "--preview")[0], 1)
            self.assertEqual([p.name for p in out.iterdir()], ["mesh_report.json"])
            self.assertFalse(json.loads((out / "mesh_report.json").read_text())["ok"])
            self.assertEqual(bake(source, "ps1")[0], 0)
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            self.assertIn("model.glb", before)
            for src, preset in [(source, "ps1"), (source, "dkc"), (str(out / "absent.obj"), "ps1")]:
                rc, failure = bake(src, preset)
                self.assertEqual(rc, 1)
                if src == source:
                    self.assertIn("already contains", failure["error"])
                self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, before)
    def test_summary_and_palette_keep_all_diagnostics(self):
        result = bake_mesh(build_retro_totem(), MeshBakeOptions(preset="dkc"))
        result.report["max_tris"] = 999999999
        rows = _summary_panel(64, result)
        self.assertEqual(len(rows), 64)
        self.assertTrue(any(c == (144, 206, 108) for row in rows for c in row))
        wide = replace(result, palette=[(i, (3 * i) % 256, (7 * i) % 256) for i in range(256)])
        for size in (64, 160, 256):
            self.assertEqual(set(wide.palette), {c for row in _albedo_panel(size, wide)[3 * size // 4:] for c in row})
    def test_corrupt_report_does_not_shadow_success_or_erase_foreign_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            out.mkdir()
            (out / "mesh_report.json").write_text("[1, 2, 3]")
            rc, stdout, _ = run(["mesh", "bake", "builtin:retro_totem", "--preset", "ps1", "--out", str(out), "--json"])
            self.assertEqual(rc, 1)  # a corrupt report is never retryable
            self.assertEqual((out / "mesh_report.json").read_text(), "[1, 2, 3]")
            (out / "mesh_report.json").write_text('{"ok": false}')
            rc, stdout, _ = run(["mesh", "bake", "builtin:retro_totem", "--preset", "ps1", "--out", str(out), "--json"])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(stdout)["ok"]); self.assertTrue(json.loads((out / "mesh_report.json").read_text())["ok"])
            victim = Path(tmp) / "victim.bin"; victim.write_bytes(b"keep")
            real = cli.os.replace; out2 = Path(tmp) / "out2"
            def swap_and_fail(tmp, name, **dirs):
                if name == "palette.pal":
                    (out2 / "model.glb").unlink()
                    (out2 / "model.glb").hardlink_to(victim)
                    raise OSError("injected")
                return real(tmp, name, **dirs)
            with mock.patch.object(cli.os, "replace", side_effect=swap_and_fail):
                rc, stdout, _ = run(["mesh", "bake", "builtin:retro_totem", "--preset", "dkc", "--out", str(out2), "--json"])
            self.assertEqual(rc, 1); self.assertEqual(victim.read_bytes(), b"keep")
            self.assertTrue((out2 / "model.glb").samefile(victim))
    def test_huge_counts_still_fit_summary_panel(self):
        huge = replace(bake_mesh(build_retro_totem()), report={**bake_mesh(build_retro_totem()).report, "tex_bytes": 123456789, "max_tris": 999999999, "used_colors": 256})
        with tempfile.TemporaryDirectory() as tmp:
            render_mesh_contact_sheet(huge, Path(tmp) / "preview.png", 64)
            self.assertTrue((Path(tmp) / "preview.png").exists())
if __name__ == "__main__":
    unittest.main()
