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


# --- Regressions for published draft-preview findings (PR #47) ---
class TestRotatedFit(unittest.TestCase):
    def test_every_projected_vertex_and_rendered_edge_inside_panel(self):
        from dmk.mesh import build_lowpoly_crate
        for mesh in (build_lowpoly_crate(), build_retro_totem()):
            for size in (64, 160, 512):
                with self.subTest(mesh=mesh.name, size=size):
                    from dmk.mesh.preview import _project, _wire_panel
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

    def test_bresenham_and_affine_vertex_snap(self):
        from dmk.mesh.preview import _line, _snapped_uv
        rows = [[(16, 20, 32) for _ in range(16)] for _ in range(16)]
        _line(rows, (1.4, 1.4), (14.7, 14.7), (56, 210, 230))
        ink = [(x, y) for y, row in enumerate(rows) for x, c in enumerate(row)
               if c == (56, 210, 230)]
        self.assertEqual(len(ink), 15)
        for (x, y), (xx, yy) in zip(ink, ink[1:]):
            self.assertLessEqual(abs((xx - x) - (yy - y)), 1)
            self.assertLessEqual(abs(xx - x), 1)
        face, screen = (0, 1, 2), [(0.4, 0.4), (10.6, 0.4), (0.4, 10.6)]
        uvs = [(0., 0.), (1., 0.), (0., 1.)]
        uv = _snapped_uv(face, (0., .5, .5), screen, uvs)
        self.assertAlmostEqual(uv[0], uv[1])
        self.assertGreater(uv[0], .4)
        self.assertLess(uv[0], .6)
        uv = _snapped_uv(face, (1., 0., 0.), screen, uvs)
        self.assertEqual(uv, (0., 0.))
        self.assertEqual(_snapped_uv(face, (0., 1., 0.), screen, uvs), (1., 0.))
        self.assertEqual(_snapped_uv(face, (0., 0., 1.), screen, uvs), (0., 1.))
        # Non-symmetric UV triangle and asymmetric snapped vertices catch b/c swaps.
        tri = [(4, 4), (14, 5), (6, 15)]
        uv_tri = [(0., 0.), (1., 0.), (0., 1.)]
        px, py = 7, 8
        det = (tri[1][0] - tri[0][0]) * (tri[2][1] - tri[0][1]) - \
              (tri[1][1] - tri[0][1]) * (tri[2][0] - tri[0][0])
        wc = ((py - 4) * 10 - (px - 4) * 1) / det
        wb = ((px - 4) * 11 - (py - 4) * 2) / det
        got = _snapped_uv(face, (1 - wb - wc, wb, wc), tri, uv_tri)
        self.assertAlmostEqual(got[0], wb, places=6)
        self.assertAlmostEqual(got[1], wc, places=6)
        # Degenerate triangles preserve supplied barycentric weights.
        flat = [(0, 0), (1, 0), (2, 0)]
        self.assertEqual(_snapped_uv(face, (.2, .3, .5), flat,
                                     [(0., 0.), (1., 0.), (0., 1.)]),
                         (.3, .5))


class TestLabelBands(unittest.TestCase):
    def test_complete_two_line_captions_inside_16px_bands(self):
        from dmk.mesh.preview import LABELS, _glyph_bounds, _text_width, _wrap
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
                    for y in (band + 15,):
                        for x in range(x0, x0 + size):
                            self.assertEqual(px[y * w + x], (14, 17, 23))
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
        from dmk.mesh.preview import _wrap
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
        from dmk.mesh.preview import _sample, _sample_3point
        from dmk.mesh.io import TextureImage
        tex = TextureImage(2, 2, [[(0, 0, 0), (90, 90, 90)],
                                  [(180, 180, 180), (240, 240, 240)]])
        self.assertEqual(_sample(tex, .1, .1), (0, 0, 0))
        self.assertEqual(_sample_3point(tex, .1, .1), (90, 90, 90))
        self.assertEqual(bake_mesh(build_retro_totem()).preset.filter_mode, "nearest")
        self.assertEqual(bake_mesh(build_retro_totem(),
                                   MeshBakeOptions(preset="n64")).preset.filter_mode,
                         "n64_3point")

    def test_summary_status_guard_rejects_unfittable_field(self):
        from dmk.mesh.preview import _summary_panel
        result = bake_mesh(build_retro_totem())
        original = result.report["preset"]
        result.report["preset"] = "X" * 200
        with self.assertRaises(ValueError):
            _summary_panel(64, result)
        result.report["preset"] = original

    def test_missing_question_mark_glyph_renders_visibly(self):
        from dmk.mesh.preview import _glyph, _glyph_bounds, _label
        self.assertTrue(any("#" in row for row in _glyph("?")))
        self.assertGreater(_glyph_bounds("?")[1], _glyph_bounds("?")[0])
        rows = [[(16, 20, 32) for _ in range(16)] for _ in range(8)]
        _label(rows, "?", 0, 0, 16)
        self.assertIn((232, 237, 242), [c for row in rows for c in row])

    def test_separator_drawn_in_gap_without_covering_glyphs(self):
        from dmk.mesh.preview import _summary_panel
        result = bake_mesh(build_retro_totem())
        rows = _summary_panel(64, result)
        gaps = [rows[i * 8 + 7] for i in range(7)]
        self.assertTrue(any(c == (24, 30, 44) for row in gaps for c in row))
        for i in range(8):
            for gy in list(range(7)) + list(range(8, 15)):
                y = i * 8 + gy
                if y < 64:
                    self.assertNotIn((24, 30, 44), rows[y])


class TestVertexColorOnly(unittest.TestCase):
    def test_flat_colored_mesh_keeps_exact_color_0(self):
        from dmk.mesh.io import MeshData, compute_vertex_normals
        from dmk.mesh.preview import _ao_panel, _project
        positions = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)]
        mesh = MeshData("flat", positions, compute_vertex_normals(positions, [(0, 1, 2)]),
                        [(0., 0.), (1., 0.), (0., 1.)], [(220, 40, 60, 255)] * 3,
                        [(0, 1, 2)])
        _, screen, depth = _project(mesh, 160)
        samples = [c for row in _ao_panel(160, mesh, screen, depth) for c in row
                   if c != (16, 20, 32)]
        self.assertTrue(samples)
        self.assertTrue(all(c == (220, 40, 60) for c in samples))


if __name__ == "__main__":
    unittest.main()
