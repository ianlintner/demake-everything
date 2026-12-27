"""Round-2 audit regressions: validation types, numeric ranges and winding."""
import importlib.util
import math
import tempfile
import unittest
from pathlib import Path

from dmk.mesh import (MeshBakeOptions, MeshData, TextureImage, bake_mesh,
                      build_median_cut_palette, check_mesh, quantize_positions,
                      quantize_texture, render_dkc_spritesheet)
from dmk import mesh as forge

REPO = Path(__file__).resolve().parent.parent
TOOL = REPO / "tools" / "blender_retro_bake.py"


def tri_mesh(name="t", positions=None):
    return MeshData(name, positions or [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)],
                    [(0., 1., 0.)] * 3, [(0., 0.), (1., 0.), (0., 1.)],
                    indices=[(0, 1, 2)])


class TestRound2Audit(unittest.TestCase):
    def test_strict_integer_limits_everywhere(self):
        bad = (True, 2.5, -3, math.inf, math.nan, "8")
        for value in bad:
            with self.assertRaises(ValueError): MeshBakeOptions(tex_size=value)
            with self.assertRaises(ValueError): MeshBakeOptions(max_tex_bytes=value)
            with self.assertRaises(ValueError):
                quantize_texture(TextureImage(8, 8, [[(0, 0, 0)] * 8] * 8),
                                 tex_size=8, max_colors=value)
            with self.assertRaises(ValueError):
                quantize_texture(TextureImage(8, 8, [[(0, 0, 0)] * 8] * 8),
                                 tex_size=value, max_colors=4)
            with self.assertRaises(ValueError):
                build_median_cut_palette([(1, 2, 3)], value)
            with self.assertRaises(ValueError):
                check_mesh(tri_mesh(), preset="ps1", max_colors=value)
            with self.assertRaises(ValueError):
                check_mesh(tri_mesh(), preset="ps1", max_tex_bytes=value)
        with self.assertRaises(ValueError):
            build_median_cut_palette([(1, 2)], 2)  # short pixel, not IndexError
        with self.assertRaises(ValueError):
            build_median_cut_palette([(1, 2, -3)], 2)
        with self.assertRaises(ValueError):
            quantize_positions([(0, 0, 0, 1), (1, 0, 0), (0, 1, 0)], 8)

    def test_quantize_positions_finite_extreme_scales(self):
        for pts in ([(-1e308, 0., 0.), (1e308, 0., 0.), (0., 1., 0.)],
                    [(0., 0., 0.), (1e-300, 0., 0.), (0., 1e-300, 0.)]):
            out = quantize_positions(pts, 8)
            self.assertTrue(all(math.isfinite(v) for p in out for v in p))
            self.assertEqual(len(out), 3)

    def test_culling_uses_geometric_winding_and_forward_normals(self):
        # Front faces are visible in views 0,1,7 and hidden in views 2..6;
        # inward vertex normals must be flipped, not lit from the inside.
        for sign in (1, -1):
            mesh = tri_mesh("w", positions=[(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)])
            mesh.normals = [(0., 0., float(sign))] * 3
            b = render_dkc_spritesheet(mesh)
            counts = [sum(b.materials[(k // 4) * 64 + y][(k % 4) * 64 + x] is not None
                          for y in range(64) for x in range(64)) for k in range(8)]
            self.assertEqual([k for k, c in enumerate(counts) if c], [0, 1, 7])
            fg = next((x, y) for y in range(128) for x in range(256)
                      if b.materials[y][x] is not None)
            self.assertGreater(b.normals[fg[1]][fg[0]][2], 0.)

    def test_max_colors_override_and_infinite_byte_budget(self):
        base = bake_mesh(forge.load_mesh("builtin:retro_totem"),
                         MeshBakeOptions(preset="n64")).glb_bytes
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as folder:
            path = Path(folder) / "case.glb"
            path.write_bytes(base)
            result = check_mesh(path, preset="n64", max_colors=4)
            self.assertFalse(result["ok"])
            self.assertIn("colour", " ".join(result["errors"]))
        with self.assertRaises(ValueError):
            check_mesh(tri_mesh(), preset="ps1", max_tex_bytes=math.inf)

    def test_blender_script_requires_delimiter_for_extra_flags(self):
        spec = importlib.util.spec_from_file_location("blender_retro_bake_r2", TOOL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with self.assertRaisesRegex(ValueError, "delimiter"):
            mod.main(["blender", "--factory-startup", "--in", "/tmp/a",
                      "--out", "/tmp/b", "--max-tris", "4"])

    def test_run_bpy_logic_with_fake_bpy(self):
        """Exercise _run_bpy's budget/transform/tint logic without a Blender binary."""
        import sys
        from types import SimpleNamespace as NS
        spec = importlib.util.spec_from_file_location("blender_retro_bake_fake", TOOL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        calls = []

        def op(name):
            def run(**kwargs):
                calls.append((name, kwargs))
                if name == "object.modifier_apply" and kwargs["modifier"] == "RetroDecimate":
                    obj.data.polygons = obj.data.polygons[:4]
            return run

        layer = NS(data=[NS(color=None) for _ in range(4)])
        attrs = NS(new=lambda **kw: layer)
        obj = NS(type="MESH", select_set=lambda v: None,
                 active_material=NS(diffuse_color=(.4, .6, .8, 1.)),
                 data=NS(polygons=[NS(vertices=[0, 1, 2, 3])] * 6,
                         color_attributes=attrs, materials=NS(clear=lambda: None)),
                 modifiers=NS(new=lambda name, *args, **kw: NS(name=name, **kw)))
        bpy = NS(ops=NS(wm=NS(read_factory_settings=op("wm.read_factory_settings"),
                              obj_import=op("obj_import")),
                        import_scene=NS(gltf=op("import.gltf")),
                        object=NS(select_all=op("object.select_all"), join=op("object.join"),
                                  transform_apply=op("object.transform_apply"),
                                  modifier_apply=op("object.modifier_apply"),
                                  mode_set=op("object.mode_set")),
                        mesh=NS(select_all=op("mesh.select_all"),
                                normals_make_consistent=op("mesh.normals_make_consistent")),
                        export_scene=NS(gltf=op("export.gltf"))),
                 context=NS(scene=NS(objects=[obj]), view_layer=NS(objects=NS(active=obj))))
        old = sys.modules.get("bpy")
        sys.modules["bpy"] = bpy
        try:
            with tempfile.TemporaryDirectory(prefix="dmk-bpy-fake-") as folder:
                src = Path(folder) / "q.obj"
                src.write_text("v 0 0 0\n")
                out = Path(folder) / "q.glb"
                mod._run_bpy(src, out, 4)
                self.assertTrue(any(n == "object.transform_apply" for n, _ in calls))
                self.assertEqual([d.color[:3] for d in layer.data],
                                 [(102 / 255, 153 / 255, 204 / 255)] * 4)
                export = [kw for n, kw in calls if n == "export.gltf"][0]
                self.assertEqual((export["export_yup"], export["export_original_specular"]),
                                 (True, False))
                calls.clear()
                with self.assertRaisesRegex(ValueError, "limit 2"):
                    mod._run_bpy(src, out, 2)
        finally:
            if old is None:
                del sys.modules["bpy"]
            else:
                sys.modules["bpy"] = old
