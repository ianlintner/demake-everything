"""Mesh forge ticket 1: presets, procedural meshes, OBJ/MTL and GLB round trips."""; from __future__ import annotations; import base64; import json
import struct; import tempfile; import unittest; from pathlib import Path; from dmk.art.render import encode_png_rgb; from dmk.mesh import (BUILTIN_MESHES, DKC_PRESET, N64_PRESET, PS1_PRESET, PRESETS,
    DKC_PRESET as DKC, MeshData, TextureImage, compute_texture_bytes, compute_vertex_normals,
    decode_png_bytes, get_preset, load_mesh, load_obj, read_glb, snap_rgb555,
    snap_rgb555_channel, write_glb, build_retro_totem, build_lowpoly_crate)
def _triangle_glb(**overrides):
    """Minimal single-triangle GLB description for adversarial mutations."""; positions = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    packed = b"".join(struct.pack("<fff", *p) for p in positions); index = struct.pack("<HHH", 0, 1, 2); gltf = {
        "asset": {"version": "2.0"},
        "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "buffers": [{"byteLength": len(packed) + len(index)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(packed)},
            {"buffer": 0, "byteOffset": len(packed), "byteLength": len(index)},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
    }; gltf.update(overrides); blob = packed + index
    while len(blob) % 4:
        blob += b"\x00"
    chunk = json.dumps(gltf).encode("ascii"); chunk += b" " * ((-len(chunk)) % 4)
    return (struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(chunk) + 8 + len(blob))
            + struct.pack("<I4s", len(chunk), b"JSON") + chunk
            + struct.pack("<I4s", len(blob), b"BIN\x00") + blob)
def _glb_parts(raw: bytes):
    """Return (gltf dict, binary bytes) from a generated GLB."""; n, tag = struct.unpack_from("<I4s", raw, 12); gltf = json.loads(raw[20:20 + n]); m, tag = struct.unpack_from("<I4s", raw, 20 + n)
    return gltf, raw[28 + n:28 + n + m].rstrip(b"\x00")
def _repack(gltf, blob=b"\x00" * 12):
    chunk = json.dumps(gltf).encode("ascii"); chunk += b" " * ((-len(chunk)) % 4); blob = bytes(blob) + b"\x00" * ((-len(blob)) % 4)
    return (struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(chunk) + 8 + len(blob))
            + struct.pack("<I4s", len(chunk), b"JSON") + chunk
            + struct.pack("<I4s", len(blob), b"BIN\x00") + blob)
class TestPresets(unittest.TestCase):
    def test_pinned_presets(self):
        self.assertEqual(set(PRESETS), {"ps1", "n64", "dkc"}); self.assertEqual((PS1_PRESET.max_tris, PS1_PRESET.min_tris_hint), (800, 150))
        self.assertEqual(PS1_PRESET.allowed_tex_sizes, (32, 64, 128)); self.assertEqual(PS1_PRESET.tex_bpp, 8); self.assertTrue(PS1_PRESET.affine_uv)
        self.assertIsNone(PS1_PRESET.hard_max_tex_bytes); self.assertEqual(N64_PRESET.hard_max_tex_bytes, 4096); self.assertEqual(N64_PRESET.max_colors, 16)
        self.assertEqual(N64_PRESET.filter_mode, "n64_3point"); self.assertFalse(N64_PRESET.affine_uv); self.assertEqual(DKC_PRESET.dkc_angles, 8)
        self.assertEqual(DKC_PRESET.dkc_frame_size, 64); self.assertEqual(DKC.max_tex_bytes, 32768); self.assertIs(get_preset("n64"), N64_PRESET)
    def test_unknown_preset(self):
        with self.assertRaisesRegex(ValueError, "Unknown retro mesh preset"):
            get_preset("gameboy")
    def test_texture_bytes(self):
        cases = ((64, 64, 1, (4, 2080)), (64, 64, 16, (4, 2080)),
                 (64, 64, 17, (8, 4608)), (64, 64, 256, (8, 4608)),
                 (32, 32, 17, (8, 1536)), (32, 32, 256, (8, 1536)),
                 (128, 128, 17, (8, 16896)), (128, 128, 16, (4, 8224)),
                 (64, 64, 257, (16, 8192)))
        for width, height, colors, expected in cases:
            with self.subTest(width=width, height=height, colors=colors):
                self.assertEqual(compute_texture_bytes(width, height, colors), expected)
        self.assertLessEqual(compute_texture_bytes(64, 64, 16)[1],
                             N64_PRESET.hard_max_tex_bytes)
        self.assertGreater(compute_texture_bytes(64, 64, 17)[1],
                           N64_PRESET.hard_max_tex_bytes)
    def test_invalid_texture_args(self):
        for args in ((0, 64, 1), (64, 0, 1), (64, 64, 0), (-1, 64, 1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                compute_texture_bytes(*args)
    def test_rgb555_snap(self):
        self.assertEqual(snap_rgb555_channel(0), 0); self.assertEqual(snap_rgb555_channel(255), 255)
        for c in range(248, 256):
            self.assertEqual(snap_rgb555_channel(c), 255)
        for c in range(256):
            snapped = snap_rgb555_channel(c); self.assertEqual(snap_rgb555_channel(snapped), snapped)
        self.assertEqual(snap_rgb555((3, 130, 250)), tuple(
            snap_rgb555_channel(c) for c in (3, 130, 250)))
class TestBuiltinMeshes(unittest.TestCase):
    def test_crate(self):
        mesh = load_mesh("builtin:lowpoly_crate"); self.assertEqual(mesh.triangle_count, 204); self.assertEqual(mesh.vertex_count, 408)
        self.assertIsNotNone(mesh.texture); self.assertEqual((mesh.texture.width, mesh.texture.height), (64, 64))
        colors = {px for row in mesh.texture.pixels for px in row}; self.assertGreater(len(colors), 32); mesh.validate()
    def test_totem(self):
        mesh = load_mesh("builtin:retro_totem"); self.assertEqual(mesh.triangle_count, 372); self.assertIsNotNone(mesh.texture)
        self.assertEqual((mesh.texture.width, mesh.texture.height), (64, 64)); colors = {px for row in mesh.texture.pixels for px in row}; self.assertGreater(len(colors), 32); mesh.validate()
    def test_determinism_and_registry(self):
        self.assertEqual(set(BUILTIN_MESHES), {"lowpoly_crate", "retro_totem"})
        for name in BUILTIN_MESHES:
            with self.subTest(name=name):
                a, b = load_mesh("builtin:" + name), load_mesh("builtin:" + name); self.assertEqual(a.positions, b.positions)
                self.assertEqual(a.normals, b.normals); self.assertEqual(a.uvs, b.uvs); self.assertEqual(a.indices, b.indices); self.assertEqual(a.texture.pixels, b.texture.pixels)
    def test_unknown_builtin(self):
        with self.assertRaises(ValueError):
            load_mesh("builtin:nope")
    def test_geometry_helpers(self):
        mesh = load_mesh("builtin:retro_totem"); lower = [p[1] for p in mesh.positions]; self.assertAlmostEqual(min(lower), -0.9); self.assertAlmostEqual(max(lower), 0.94)
        for n in mesh.normals:
            self.assertAlmostEqual(sum(c * c for c in n), 1.0, places=5)
        for i, j, k in mesh.indices:
            self.assertEqual(len({i, j, k}), 3)
class TestMeshData(unittest.TestCase):
    def test_validate_and_bounds(self):
        mesh = MeshData("tri", [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                        [(0, 0, 1)] * 3, [(0, 0), (1, 0), (0, 1)],
                        indices=[(0, 1, 2)])
        mesh.validate(); self.assertEqual(mesh.bounds(), ((0.0, 0.0, 0.0), (1.0, 1.0, 0.0))); self.assertEqual((mesh.vertex_count, mesh.triangle_count), (3, 1))
        mesh.positions.append((float("nan"), 0, 0))
        with self.assertRaises(ValueError):
            mesh.validate()
    def test_normals_fallback(self):
        self.assertEqual(compute_vertex_normals([(0, 0, 0)] * 3, [(0, 1, 2)]),
                         [(0.0, 1.0, 0.0)] * 3)
    def test_texture_validation_and_png(self):
        image = TextureImage(2, 1, [[(1, 2, 3), (4, 5, 6)]]); self.assertEqual(decode_png_bytes(image.to_png_bytes()).pixels,
                         [[(1, 2, 3), (4, 5, 6)]])
        with self.assertRaises(ValueError):
            TextureImage(2, 2, [[(0, 0, 0)]])
        with self.assertRaises(ValueError):
            decode_png_bytes(b"not png")
class TestGLB(unittest.TestCase):
    def _textured(self):
        texture = TextureImage(2, 2, [[(10, 20, 30), (40, 50, 60)],
                                      [(70, 80, 90), (100, 110, 120)]])
        return MeshData(
            "sample", [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)],
            [(0, 0, 1)] * 4, [(0, 0), (1, 0), (0, 1), (1, 1)],
            [(255, 0, 0, 255), (0, 255, 0, 128), (0, 0, 255, 64), (9, 8, 7, 6)],
            [(0, 1, 2), (1, 3, 2)], texture, {"style": "ps1", "level": 3},
        )
    def test_roundtrip(self):
        mesh = self._textured(); blob = write_glb(mesh); self.assertEqual(struct.unpack_from("<4sII", blob)[0], b"glTF")
        self.assertEqual(struct.unpack_from("<I", blob, 8)[0], len(blob)); json_len = struct.unpack_from("<I", blob, 12)[0]
        raw = json.loads(blob[20:20 + json_len].decode("ascii")); self.assertEqual(raw["meshes"][0]["extras"], {"dmk_mesh": mesh.extras})
        self.assertEqual(raw["asset"], {"version": "2.0", "generator": "dmk-mesh-forge"}); self.assertEqual(raw["images"][0]["mimeType"], "image/png")
        self.assertEqual(raw["samplers"][0]["magFilter"], 9728); self.assertEqual(raw["buffers"][0]["byteLength"], len(blob) - 20 - json_len - 8)
        got = read_glb(blob); self.assertEqual(got.positions, mesh.positions); self.assertEqual(got.normals, mesh.normals); self.assertEqual(got.uvs, mesh.uvs)
        self.assertEqual(got.colors, mesh.colors); self.assertEqual(got.indices, mesh.indices); self.assertEqual(got.texture.pixels, mesh.texture.pixels)
        self.assertEqual(got.extras, mesh.extras); self.assertEqual(got.name, "sample")
    def test_atomic_file_write(self):
        mesh = self._textured()
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as tmp:
            path = Path(tmp) / "nested" / "mesh.glb"; path.parent.mkdir(); self.assertEqual(write_glb(mesh, path), path.read_bytes()); self.assertEqual(read_glb(path).positions, mesh.positions)
    def test_untextured_roundtrip(self):
        mesh = self._textured(); mesh.texture = None; mesh.colors = None; got = read_glb(write_glb(mesh)); self.assertIsNone(got.texture)
        self.assertIsNone(got.colors); self.assertEqual(got.indices, mesh.indices)
    def test_corrupt_inputs(self):
        good = write_glb(self._textured())
        with self.assertRaises(ValueError):
            read_glb(b"XXXX" + good[4:])
        with self.assertRaises(ValueError):
            read_glb(good[:-4])
        with self.assertRaises(ValueError):
            read_glb(struct.pack("<4sII", b"glTF", 3, len(good)) + good[12:])
    def test_external_image_uri(self):
        blob = _triangle_glb(); jlen = struct.unpack_from("<I", blob, 12)[0]; raw = json.loads(blob[20:20 + jlen])
        raw["meshes"][0]["primitives"][0]["material"] = 0; raw["materials"] = [{"pbrMetallicRoughness": {
            "baseColorTexture": {"index": 0}}}]
        raw["textures"] = [{"source": 0}]; raw["images"] = [{"uri": "https://example.org/texture.png"}]; chunk = json.dumps(raw).encode("ascii")
        chunk += b" " * ((-len(chunk)) % 4); binary = blob[20 + jlen + 8:]; mutated = (struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(chunk) + 8 + len(binary))
                   + struct.pack("<I4s", len(chunk), b"JSON") + chunk
                   + struct.pack("<I4s", len(binary), b"BIN\x00") + binary)
        with self.assertRaises(ValueError):
            read_glb(mutated)
    def test_strict_subset_guards(self):
        blob = _triangle_glb(); jlen = struct.unpack_from("<I", blob, 12)[0]; raw = json.loads(blob[20:20 + jlen]); binary = blob[20 + jlen + 8:]
        def rebuild(doc):
            chunk = json.dumps(doc).encode("ascii"); chunk += b" " * ((-len(chunk)) % 4)
            return (struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(chunk) + 8 + len(binary))
                    + struct.pack("<I4s", len(chunk), b"JSON") + chunk
                    + struct.pack("<I4s", len(binary), b"BIN\x00") + binary)
        read_glb(rebuild(raw)); multi_prim = json.loads(json.dumps(raw)); first = multi_prim["meshes"][0]["primitives"][0]; multi_prim["meshes"][0]["primitives"].append(json.loads(json.dumps(first)))
        with self.assertRaises(ValueError):
            read_glb(rebuild(multi_prim))
        multi_mesh = json.loads(json.dumps(raw)); multi_mesh["meshes"].append(json.loads(json.dumps(multi_mesh["meshes"][0])))
        with self.assertRaises(ValueError):
            read_glb(rebuild(multi_mesh))
        multi_node = json.loads(json.dumps(raw)); multi_node["nodes"].append({"mesh": 0})
        with self.assertRaises(ValueError):
            read_glb(rebuild(multi_node))
        bad_mode = json.loads(json.dumps(raw)); bad_mode["meshes"][0]["primitives"][0]["mode"] = 5
        with self.assertRaises(ValueError):
            read_glb(rebuild(bad_mode))
    def test_interleaved_stride(self):
        positions = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
        # Each vertex slot is 4 floats: xyz + unused padding.
        blob_data = b"".join(struct.pack("<ffff", *p, 1.0) for p in positions); index = struct.pack("<HHH", 0, 1, 2); gltf = {
            "asset": {"version": "2.0"}, "scene": 0,
            "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0},
                                        "indices": 1}]}],
            "buffers": [{"byteLength": len(blob_data) + len(index)}],
            "bufferViews": [
                {"buffer": 0, "byteOffset": 0, "byteLength": len(blob_data),
                 "byteStride": 16},
                {"buffer": 0, "byteOffset": len(blob_data), "byteLength": len(index)},
            ],
            "accessors": [
                {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
                {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR",
                 "byteOffset": 0},
            ],
        }; chunk = json.dumps(gltf).encode("ascii"); chunk += b" " * ((-len(chunk)) % 4); body = blob_data + index; glb = (struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(chunk) + 8 + len(body))
               + struct.pack("<I4s", len(chunk), b"JSON") + chunk
               + struct.pack("<I4s", len(body), b"BIN\x00") + body)
        self.assertEqual(read_glb(glb).positions, positions)
    def test_unsigned_int_indices(self):
        mesh = MeshData("wide", [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                        [(0, 0, 1)] * 3, [(0, 0), (1, 0), (0, 1)],
                        indices=[(0, 1, 2)])
        blob = write_glb(mesh); jlen = struct.unpack_from("<I", blob, 12)[0]; raw = json.loads(blob[20:20 + jlen])
        self.assertEqual(raw["accessors"][-1]["componentType"], 5123); mesh.positions.extend([(float(i), 0.0, 0.0) for i in range(2, 65535)])
        mesh.normals.extend([(0, 0, 1)] * 65533); mesh.uvs.extend([(0, 0)] * 65533); wide = write_glb(mesh); jlen = struct.unpack_from("<I", wide, 12)[0]
        raw = json.loads(wide[20:20 + jlen]); self.assertEqual(raw["accessors"][-1]["componentType"], 5125); got = read_glb(wide)
        self.assertEqual(got.indices, mesh.indices); self.assertEqual(got.vertex_count, 65536)
    def test_base64_data_uri_texture(self):
        mesh = self._textured(); blob = write_glb(mesh); jlen = struct.unpack_from("<I", blob, 12)[0]; raw = json.loads(blob[20:20 + jlen])
        png = mesh.texture.to_png_bytes(); raw["images"] = [{"uri": "data:image/png;base64," +
                          base64.b64encode(png).decode("ascii")}]
        chunk = json.dumps(raw).encode("ascii"); chunk += b" " * ((-len(chunk)) % 4); body = blob[20 + jlen + 8:]; glb = (struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(chunk) + 8 + len(body))
               + struct.pack("<I4s", len(chunk), b"JSON") + chunk
               + struct.pack("<I4s", len(body), b"BIN\x00") + body)
        self.assertEqual(read_glb(glb).texture.pixels, mesh.texture.pixels)
class TestOBJ(unittest.TestCase):
    def _write(self, tmp: Path, body: str, mtl: str | None = None):
        obj = tmp / "model.obj"; obj.write_text(("mtllib model.mtl\n" if mtl is not None else "") + body, encoding="utf-8")
        if mtl is not None:
            (tmp / "model.mtl").write_text(mtl, encoding="utf-8")
        return obj
    def test_fan_triangulation_and_vflip(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as tmp:
            obj = self._write(Path(tmp), "\n".join([
                "v 0 0 0", "v 1 0 0", "v 1 1 0", "v 0 1 0",
                "vt 0 0", "vt 1 0", "vt 1 1", "vt 0 1",
                "vn 0 0 1", "f 1/1/1 2/2/1 3/3/1 4/4/1",
            ])); mesh = load_obj(obj); self.assertEqual(mesh.indices, [(0, 1, 2), (0, 2, 3)])
            self.assertEqual([uv[1] for uv in mesh.uvs], [1.0, 1.0, 0.0, 0.0]); self.assertEqual(mesh.normals, [(0.0, 0.0, 1.0)] * 4); mesh.validate()
    def test_negative_indices_and_generated_normals(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as tmp:
            obj = self._write(Path(tmp), "\n".join([
                "v 0 0 0", "v 1 0 0", "v 0 1 0", "vt 0 0", "vt 1 0", "vt 0 1",
                "f -3/-3 -2/-2 -1/-1",
            ])); mesh = load_obj(obj); self.assertEqual(mesh.indices, [(0, 1, 2)]); self.assertEqual(mesh.normals, [(0.0, 0.0, 1.0)] * 3)
            self.assertEqual(mesh.uvs, [(0.0, 1.0), (1.0, 1.0), (0.0, 0.0)])
    def test_vertex_colors_and_face_variants(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as tmp:
            obj = self._write(Path(tmp), "\n".join([
                "v 0 0 0 255 0 0", "v 1 0 0 0.5 1 0", "v 0 1 0 0 0 1",
                "vn 0 0 1", "vt 0 0", "f 1//1 2//1 3//1",
            ])); mesh = load_obj(obj); self.assertEqual(mesh.colors, [(255, 0, 0, 255), (128, 255, 0, 255),
                                           (0, 0, 255, 255)])
    def test_mtl_png(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as tmp:
            image = TextureImage(1, 1, [[(12, 34, 56)]]); (Path(tmp) / "albedo.png").write_bytes(image.to_png_bytes()); obj = self._write(Path(tmp), "\n".join([
                "mtllib model.mtl", "v 0 0 0", "v 1 0 0", "v 0 1 0",
                "vt 0 0", "vt 1 0", "vt 0 1", "f 1/1 2/2 3/3",
            ]), "newmtl oak\nmap_Kd albedo.png\n"); mesh = load_obj(obj); self.assertIsNotNone(mesh.texture); self.assertEqual(mesh.texture.pixels, [[(12, 34, 56)]])
    def test_mtl_traversal_rejected(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as tmp:
            base = Path(tmp); (base / "escape.mtl").write_text("newmtl x\n", encoding="utf-8"); obj = self._write(base, "\n".join([
                "mtllib ../escape.mtl", "v 0 0 0", "v 1 0 0", "v 0 1 0",
                "f 1 2 3",
            ]))
            with self.assertRaises(ValueError):
                load_obj(obj)
            obj = self._write(base, "\n".join([
                "mtllib model.mtl", "v 0 0 0", "v 1 0 0", "v 0 1 0",
                "f 1 2 3",
            ]), "newmtl x\nmap_Kd /etc/passwd\n")
            with self.assertRaises(ValueError):
                load_obj(obj)
    def test_missing_and_bad_input(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as tmp:
            with self.assertRaises(FileNotFoundError): load_obj(Path(tmp) / "absent.obj")
            bad = self._write(Path(tmp), "v 0 0 0\n")
            with self.assertRaises(ValueError): load_obj(bad)
            bad = self._write(Path(tmp), "v 0 0 0\nv 1 0 0\nf 1 9 2\n")
            with self.assertRaises(ValueError): load_obj(bad)
            fbx = Path(tmp) / "model.fbx"; fbx.write_bytes(b"")
            with self.assertRaises(ValueError): load_mesh(fbx)
    def test_glb_malformed_inputs_are_value_errors(self):
        """Adversarial GLB shapes raise ValueError, never IndexError/struct.error/OverflowError."""; base, blob = _glb_parts(_triangle_glb())
        cases = []
        for key in ("bufferViews", "accessors", "meshes"):
            bad = dict(base); bad.pop(key, None); cases.append(bad)
        for acc_key in ("count", "componentType", "type"):
            bad = json.loads(json.dumps(base)); bad["accessors"][0].pop(acc_key); cases.append(bad)
        for label, patch in (
            ("count0", lambda g: g["accessors"][0].update(count=0)),
            ("count-neg", lambda g: g["accessors"][0].update(count=-1)),
            ("non-finite", lambda g: (g["accessors"][0].update(byteOffset=float("inf"), count=float("inf")), g["bufferViews"][0].update(byteLength=float("inf"), byteStride=float("-inf")))),
            ("view-oob", lambda g: g["accessors"][0].update(bufferView=9)),
            ("no-position", lambda g: g["meshes"][0]["primitives"][0].update(attributes={})),
            ("index-oob", lambda g: g["meshes"][0]["primitives"][0].update(indices=9)),
            ("material-oob", lambda g: g["meshes"][0]["primitives"][0].update(material=0)),
            ("neg-acc-offset", lambda g: g["accessors"][0].update(byteOffset=-32)),
            ("neg-view-offset", lambda g: g["bufferViews"][0].update(byteOffset=-4)),
            ("short-view", lambda g: g["bufferViews"][0].update(byteLength=4)),
            ("bad-stride", lambda g: g["bufferViews"][0].update(byteStride=4)),
        ):
            bad = json.loads(json.dumps(base)); patch(bad); cases.append(bad)
        for gltf in cases:
            with self.subTest(gltf=json.dumps(gltf)[:80]), self.assertRaises(ValueError):
                read_glb(_repack(gltf, blob))
        with self.assertRaises(ValueError): read_glb(_triangle_glb()[:20] + b"\xff" * 16)
        with self.assertRaises(ValueError): read_glb(b"not a glb at all")
        missing_nodes = dict(base); missing_nodes.pop("nodes", None); self.assertEqual(read_glb(_repack(missing_nodes, blob)).vertex_count, 3)
    def test_obj_regression_variants(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as tmp:
            base = Path(tmp); mix = self._write(base, "v 0 0 0 1 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
            with self.assertRaises(ValueError): load_obj(mix)
            binary = self._write(base, "v 0 0 0\n"); binary.write_bytes(b"v 0 0 0\n\xff\xfe\n")
            with self.assertRaises(ValueError): load_obj(binary)
            inf_color = self._write(base, "v 0 0 0 inf 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
            with self.assertRaises(ValueError): load_obj(inf_color)
            mesh = load_obj(self._write(base, "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
                "vt 0 0\nvt 1 0\nvt 0 1\nf 1/1/ 2/2/ 3/3/\n"))
            self.assertEqual(len(mesh.indices), 1); (base / "my tex.png").write_bytes(encode_png_rgb([[(12, 34, 56)]]))
            (base / "3.png").write_bytes((base / "my tex.png").read_bytes()); (base / "b.mtl").write_text("newmtl oak\n", encoding="utf-8")
            obj = self._write(base, "mtllib model.mtl b.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
                "newmtl oak\nmap_Kd -s 1 1 1 my tex.png\n")
            self.assertEqual(load_obj(obj).texture.pixels, [[(12, 34, 56)]]); (base / "model.mtl").write_text("newmtl oak\nmap_Kd -clamp on 3.png\n")
            self.assertEqual(load_obj(obj).texture.pixels, [[(12, 34, 56)]])
    def test_readers_validate_output(self):
        gltf, blob = _glb_parts(_triangle_glb()); base = json.loads(json.dumps(gltf)); gltf["meshes"][0].update(name="x", extras={"dmk_mesh": {"a": 1}}); gltf["accessors"][1]["count"] = 6
        with self.assertRaises(ValueError): read_glb(_repack(gltf, blob + b"\x00" * 12))
        bad_index = bytearray(blob); bad_index[38:40] = struct.pack("<H", 9)
        with self.assertRaises(ValueError): read_glb(_repack(base, bad_index))
        nan_pos = bytearray(blob); nan_pos[0:4] = struct.pack("<f", float("nan"))
        with self.assertRaises(ValueError): read_glb(_repack(base, nan_pos))
class TestReviewRegressions(unittest.TestCase):
    """Round-2 review findings: one regression per defect class."""
    def _write(self, tmp: Path, body: str, mtl: str | None = None):
        obj = tmp / "model.obj"; obj.write_text(("mtllib model.mtl\n" if mtl is not None else "") + body, encoding="utf-8")
        if mtl is not None: (tmp / "model.mtl").write_text("newmtl m\n" + mtl, encoding="utf-8")
        return obj
    def _cross(self, a, b):
        return (a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0])
    def _build_glb(self, gltf, binary):
        chunk = json.dumps(gltf).encode("ascii"); chunk += b" " * ((-len(chunk)) % 4)
        return (struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(chunk) + 8 + len(binary))
                + struct.pack("<I4s", len(chunk), b"JSON") + chunk
                + struct.pack("<I4s", len(binary), b"BIN\x00") + binary)
    def test_totem_winding_and_rivets(self):
        from dmk.mesh.io import _Builder, _append_prism, _append_pyramid
        def outward(b, sides):
            for tri in b.indices:
                p = [b.positions[i] for i in tri]; face = self._cross(tuple(p[1][k] - p[0][k] for k in range(3)),
                                   tuple(p[2][k] - p[0][k] for k in range(3)))
                if len({round(q[1], 6) for q in p}) == 1:
                    self.assertNotEqual(face[1], 0.0)  # flat cap is not degenerate; self.assertEqual(face[1] > 0, p[0][1] > 0)  # top +Y, bottom -Y
                else:
                    cx = sum(q[0] for q in p) / 3; cz = sum(q[2] for q in p) / 3; self.assertGreater(face[0] * cx + face[2] * cz, 0.0)  # analytic radial direction
        b = _Builder(); _append_prism(b, 0.0, 2.0, 0.5, 0.3); self.assertEqual(len(b.indices), 8 * 2 + 2 * 8); outward(b, 8); b = _Builder(); _append_pyramid(b, 0.0, 0.5, 0.5)
        self.assertEqual(len(b.indices), 16); outward(b, 8); crate = build_lowpoly_crate(); rivets = [px for row in crate.texture.pixels for px in row if px == (188, 184, 170)]
        self.assertEqual(len(rivets), 84)
    def test_glb_chunk_structure(self):
        good = _triangle_glb(); jlen = struct.unpack_from("<I", good, 12)[0]; payload = good[20 + jlen:]; header = struct.pack("<4sII", b"glTF", 2, len(good) + 8)
        with self.assertRaises(ValueError): read_glb(good + b"\x00" * 4)
        with self.assertRaises(ValueError): read_glb(header[:8] + struct.pack("<I", len(good)) + good[12:20 + jlen] + payload + payload)
        with self.assertRaises(ValueError): read_glb(good[:20 + jlen] + payload + struct.pack("<I4s", 0, b"BIN\x00"))
    def test_glb_buffer_and_accessor_types(self):
        base, blob = _glb_parts(_triangle_glb())
        cases = []; g = json.loads(json.dumps(base)); g["buffers"] = [{"byteLength": 4}]; cases.append(g); g = json.loads(json.dumps(base)); g["bufferViews"][0]["buffer"] = 9; cases.append(g)
        for key, val in (("type", "VEC2"), ("componentType", 5121)):
            g = json.loads(json.dumps(base)); g["accessors"][0][key] = val; cases.append(g)
        g = json.loads(json.dumps(base)); g["accessors"][1]["type"] = "VEC3"; cases.append(g); g = json.loads(json.dumps(base)); g["accessors"][0]["sparse"] = {"count": 1}; cases.append(g)
        for g in cases:
            with self.subTest(g=json.dumps(g)[:70]), self.assertRaises(ValueError):
                read_glb(self._build_glb(g, blob))
    def test_color_u16_shift_and_wrong_shapes(self):
        positions = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0); colors = struct.pack("<12H", 0, 256, 65535, 1, 0, 256, 65535, 1,
                             0, 256, 65535, 1)
        g = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
             "nodes": [{"mesh": 0}], "buffers": [{"byteLength": len(positions) + len(colors)}],
             "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(positions)},
                             {"buffer": 0, "byteOffset": len(positions), "byteLength": len(colors)}],
             "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                            "min": [0, 0, 0], "max": [1, 1, 0]},
                           {"bufferView": 1, "componentType": 5123, "count": 3, "type": "VEC4",
                            "normalized": True}],
             "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "COLOR_0": 1},
                                         "indices": 1}]}]}
        g["meshes"][0]["primitives"][0].pop("indices"); got = read_glb(self._build_glb(g, positions + colors)); self.assertEqual(got.colors[0], (0, 1, 255, 0)); g["accessors"][0]["type"] = "VEC2"
        with self.assertRaises(ValueError): read_glb(self._build_glb(g, positions + colors))
    def test_writer_shape_and_float_range(self):
        mesh = MeshData("short", [(0, 0)], [(0, 0, 1)], [(0, 0)], indices=[(0, 0, 0)])
        with self.assertRaises(ValueError): write_glb(mesh)
        mesh = MeshData("big", [(1e300, 0, 0), (1, 0, 0), (0, 1, 0)],
                        [(0, 0, 1)]*3, [(0, 0), (1, 0), (0, 1)], indices=[(0, 1, 2)])
        with self.assertRaises(ValueError): write_glb(mesh)
    def test_mtl_options_and_obj_records(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as tmp:
            base = Path(tmp); (base / "albedo.png").write_bytes(TextureImage(1, 1, [[(9, 8, 7)]]).to_png_bytes()); (base / "-odd.png").write_bytes((base / "albedo.png").read_bytes())
            obj = self._write(base, "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
                              'map_Kd -s 1 albedo.png\nmap_Kd -texres 4 -odd.png\n')
            self.assertEqual(load_obj(obj).texture.pixels, [[(9, 8, 7)]])
            for line in ("v 0 0", "vt 0", "vn 0 0", "f 1 2"):
                with self.subTest(line=line), self.assertRaises(ValueError):
                    load_obj(self._write(base, line + "\n"))
            bad = self._write(base, "v 0 0 0 1 0 0\nv 1 nan 0\nv 0 1 0\nf 1 2 3\n")
            with self.assertRaises(ValueError): load_obj(bad)
            png = bytearray(TextureImage(1, 1, [[(1, 2, 3)]]).to_png_bytes()); png[-12:-8] = b"\xff\xff\xff\xff"; (base / "bad.png").write_bytes(bytes(png))
            obj = self._write(base, "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
                              "map_Kd bad.png\n")
            with self.assertRaises(ValueError): load_obj(obj)
    def test_multi_primitive_budget_fixture_rejected(self):
        blob = _triangle_glb(); jlen = struct.unpack_from("<I", blob, 12)[0]; gltf = json.loads(blob[20:20 + jlen]); count = 1_000_000; positions = b"\x00" * (count * 12)
        indices = struct.pack("<HHH", 0, 1, 2); binary = positions + indices; gltf["meshes"][0]["primitives"][0]["attributes"] = {"POSITION": 0, "NORMAL": 2, "COLOR_0": 3}
        gltf["buffers"][0]["byteLength"] = len(binary); gltf["bufferViews"] = [{"buffer": 0, "byteOffset": 0, "byteLength": len(positions)},
                               {"buffer": 0, "byteOffset": len(positions), "byteLength": 6}]
        acc = {"bufferView": 0, "componentType": 5126, "count": count, "type": "VEC3"}; gltf["accessors"] = [dict(acc), gltf["accessors"][1], dict(acc), dict(acc)]
        with self.assertRaisesRegex(ValueError, "decode budget"):
            read_glb(self._build_glb(gltf, binary))
    def test_second_round_numeric_and_json_bounds(self):
        blob = _triangle_glb(); jlen = struct.unpack_from("<I", blob, 12)[0]; g = json.loads(blob[20:20 + jlen]); binary = blob[20 + jlen + 8:]; g["accessors"][0]["count"] = 10 ** 400
        with self.assertRaises(ValueError): read_glb(self._build_glb(g, binary))
        g = json.loads(blob[20:20 + jlen]); g["bufferViews"][0]["byteOffset"] = 10 ** 400
        with self.assertRaises(ValueError): read_glb(self._build_glb(g, binary))
        huge = self._build_glb(json.loads(blob[20:20 + jlen]), binary); jsize = struct.unpack_from("<I", huge, 12)[0]
        with self.assertRaises(ValueError): read_glb(huge[:8] + struct.pack("<I", len(huge) + 20 * 1024 * 1024) + huge[12:20 + jsize] + b" " * (20 * 1024 * 1024) + huge[20 + jsize:])
        mesh = MeshData("x", [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 0, 1)] * 3,
                        [(0, 0), (1, 0), (0, 1)], [(0.0, 0, 0, 255)] * 3, [(0, 1, 2)])
        with self.assertRaises(ValueError): write_glb(mesh)
        mesh.colors = [(True, 0, 0, 255)] * 3
        with self.assertRaises(ValueError): write_glb(mesh)
        mesh.colors = [(0, 0, 0, 255)] * 3; mesh.indices = [(True, 1, 2)]
        with self.assertRaises(ValueError): write_glb(mesh)
    def test_multiple_mtls_skip_missing_and_symlinked_ancestor(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as tmp:
            base = Path(tmp); image = TextureImage(1, 1, [[(12, 34, 56)]]); (base / "albedo.png").write_bytes(image.to_png_bytes())
            (base / "good.mtl").write_text("newmtl m\nmap_Kd albedo.png\n", encoding="utf-8"); obj = self._write(base, "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", None)
            obj.write_text("mtllib absent.mtl\nmtllib good.mtl\n" + obj.read_text(), encoding="utf-8"); self.assertEqual(load_obj(obj).texture.pixels, [[(12, 34, 56)]])


    def test_quoted_mtllib_internal_symlink_and_numeric_types(self):
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-test-") as tmp:
            base = Path(tmp); image = TextureImage(1, 1, [[(9, 8, 7)]]); (base / "real.png").write_bytes(image.to_png_bytes()); (base / "alias.png").symlink_to("real.png")
            (base / "my lib.mtl").write_text("newmtl m\nmap_Kd alias.png\n", encoding="utf-8"); obj = base / "model.obj"
            obj.write_text('mtllib "my lib.mtl"\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n', encoding="utf-8"); self.assertEqual(load_obj(obj).texture.pixels, [[(9, 8, 7)]])
        base = [(True, 0, 0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]; mesh = MeshData("x", base, [(0.0, 1.0, 0.0)] * 3, [(0.0, 0.0)] * 3, None, [(0, 1, 2)])
        with self.assertRaises(ValueError): write_glb(mesh)
        mesh = MeshData("x", [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
                        [(0.0, 1.0, 0.0)] * 3, [(True, 0.0)] * 3, None, [(0, 1, 2)])
        with self.assertRaises(ValueError): write_glb(mesh)

if __name__ == "__main__":
    unittest.main()
