"""Mesh Forge: independent wire fixtures, asset round trips and geometry checks."""
import base64
import json
import math
import os
import struct
import tempfile
import unittest
import zlib
from dataclasses import astuple, replace
from pathlib import Path

from dmk import mesh as forge
from dmk.mesh import MeshData, TextureImage, load_mesh, load_obj, read_glb, write_glb

POINTS: list[tuple[float, float, float]] = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
TRI = MeshData("tri", POINTS, [(0, 0, 1)] * 3, [(0, 0), (1, 0), (0, 1)], indices=[(0, 1, 2)])
BLUE = TextureImage(1, 1, [[(37, 82, 159)]])
SWATCH = TextureImage(2, 1, [[(1, 2, 3), (4, 5, 6)]])

def pack(doc, data, extra=b"", spaces=0, *, pad_bin=True):
    def chunk(tag, body, pad):
        body += pad * (-len(body) % 4)
        return struct.pack("<I4s", len(body), tag) + body
    chunks = chunk(b"JSON", json.dumps(doc).encode() + b" " * spaces, b" ")
    if data is not None:
        chunks += chunk(b"BIN\0", bytes(data), b"\0" if pad_bin else b"") + extra
    return struct.pack("<4sII", b"glTF", 2, len(chunks) + 12) + chunks

def parts(raw):
    size, = struct.unpack_from("<I", raw, 12)
    return json.loads(raw[20:20 + size]), raw[28 + size:]

def triangle():
    """42 bytes of data: the last zero belongs to index 2, not padding."""
    data = struct.pack("<9f3H", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 2)
    prim = {"attributes": {"POSITION": 0}, "indices": 1}
    doc = {"asset": {"version": "2.0"}, "nodes": [{"mesh": 0}], "scene": 0, "scenes": [{"nodes": [0]}],
           "meshes": [{"primitives": [prim]}], "buffers": [{"byteLength": len(data)}],
           "bufferViews": [{"buffer": 0, "byteLength": 36}, {"buffer": 0, "byteOffset": 36, "byteLength": 6}],
           "accessors": [{"bufferView": 0, "count": 3, "type": "VEC3", "componentType": 5126,
                          "min": [0, 0, 0], "max": [1, 1, 0]},
                         {"bufferView": 1, "count": 3, "type": "SCALAR", "componentType": 5123}]}
    return doc, data, prim

class TestPresets(unittest.TestCase):
    def test_pinned_presets(self):
        self.assertEqual(set(forge.PRESETS), {"ps1", "n64", "dkc"})
        for preset, expected in (
            (forge.PS1_PRESET, ("ps1", 800, 150, 64, (32, 64, 128), 256, 16384, None, 8, 8, "nearest", True, True, 5, 0, 0)),
            (forge.N64_PRESET, ("n64", 1200, 300, 64, (16, 32, 64), 16, 4096, 4096, 4, 10, "n64_3point", False, True, 5, 0, 0)),
            (forge.DKC_PRESET, ("dkc", 1200, 150, 64, (32, 64, 128), 16, 32768, None, 4, 10, "nearest", False, True, 5, 8, 64)),
        ):
            self.assertIs(forge.get_preset(preset.name), preset)
            self.assertEqual(astuple(preset), expected)
        self.assertRaisesRegex(ValueError, "Unknown retro mesh preset", forge.get_preset, "gameboy")

    def test_texture_bytes(self):
        for size, colors, bpp, cost in [(64, 1, 4, 2080), (64, 16, 4, 2080), (64, 17, 8, 4608),
                (64, 256, 8, 4608), (32, 17, 8, 1536), (32, 256, 8, 1536), (128, 17, 8, 16896),
                (128, 16, 4, 8224), (64, 257, 16, 8192), (3, 2, 4, 37)]:
            self.assertEqual(forge.compute_texture_bytes(size, size, colors), (bpp, cost))
        for args in ((0, 64, 1), (64, 0, 1), (64, 64, 0), (-1, 64, 1)):
            self.assertRaises(ValueError, forge.compute_texture_bytes, *args)

    def test_rgb555_snap(self):
        self.assertEqual(forge.snap_rgb555((0, 130, 255)), (0, 132, 255))
        for value in range(256):
            snapped = forge.snap_rgb555_channel(value)
            self.assertEqual(snapped, forge.snap_rgb555_channel(snapped))
            self.assertEqual(snapped, (value // 8) * 8 + value // 32)

class TestBuiltins(unittest.TestCase):
    def test_crate_and_totem(self):
        mesh = load_mesh("builtin:lowpoly_crate")
        self.assertEqual((mesh.vertex_count, mesh.triangle_count), (408, 204))
        assert mesh.texture is not None
        for x, y in ((0, 0), (0, 52), (52, 0), (52, 52)):
            corner = [p for row in mesh.texture.pixels[y:y + 12] for p in row[x:x + 12]]
            self.assertEqual(corner.count((188, 184, 170)), 21)
        mesh = load_mesh("builtin:retro_totem")
        self.assertEqual(mesh.triangle_count, 372)
        self.assertEqual(tuple(p[1] for p in mesh.bounds()), (-.90, .94))

    def test_determinism_and_registry(self):
        self.assertEqual(set(forge.BUILTIN_MESHES), {"lowpoly_crate", "retro_totem"})
        for name, minimum in (("lowpoly_crate", 40), ("retro_totem", 60)):
            mesh = load_mesh("builtin:" + name)
            self.assertEqual(mesh, forge.BUILTIN_MESHES[name]())
            assert mesh.texture is not None
            self.assertEqual((mesh.texture.width, mesh.texture.height), (64, 64))
            self.assertGreater(len({px for row in mesh.texture.pixels for px in row}), minimum)
            self.assertEqual(write_glb(mesh), write_glb(forge.BUILTIN_MESHES[name]()))
        self.assertRaises(ValueError, load_mesh, "builtin:nope")

    def test_outward_winding_and_normals(self):
        # Test each convex part relative to its own interior, not the asset origin.
        for name, sizes in (("retro_totem", [32] * 5 + [12] * 11 + [32, 32, 16]), ("lowpoly_crate", [12] * 17)):
            source = load_mesh("builtin:" + name)
            for mesh in (source, read_glb(write_glb(source))):
                start = 0
                for size in sizes:
                    faces = mesh.indices[start:start + size]
                    start += size
                    points = [mesh.positions[i] for face in faces for i in face]
                    center = [sum(axis) / len(points) for axis in zip(*points)]
                    for tri in faces:
                        a, b, c = [mesh.positions[i] for i in tri]
                        x, y, z = (v - u for u, v in zip(a, b))
                        p, q, r = (v - u for u, v in zip(a, c))
                        cross = (y*r - z*q, z*p - x*r, x*q - y*p)
                        self.assertGreater(sum(n * (v - u) for n, v, u in zip(cross, a, center)), 0)
                        if a[1] == b[1] == c[1]:
                            self.assertGreater(cross[1] * (a[1] - center[1]), 0)
                        for i in tri:
                            self.assertAlmostEqual(math.hypot(*mesh.normals[i]), 1, places=5)
                            self.assertGreater(sum(n*m for n, m in zip(cross, mesh.normals[i])), 0)
                self.assertEqual(start, mesh.triangle_count)

class TestMeshData(unittest.TestCase):
    def test_validate_and_bounds(self):
        TRI.validate()
        self.assertEqual(TRI.bounds(), ((0, 0, 0), (1, 1, 0)))
        self.assertRaises(ValueError, replace(TRI, positions=[]).bounds)
        for key in ("positions", "uvs", "normals", "indices", "colors"):
            self.assertRaises(ValueError, replace(TRI, **{key: []}).validate)

    def test_normals_fallback(self):
        for size in (0., 1e-9):
            tiny = [(0, 0, 0), (size, 0, 0), (0, size, 0)]
            self.assertEqual(forge.compute_vertex_normals(tiny, TRI.indices), [(0, 1, 0)] * 3)
        normals = forge.compute_vertex_normals(POINTS + [(0, 0, 2)], [(0, 1, 2), (0, 3, 1)])
        self.assertAlmostEqual(normals[0][1], 2 / math.sqrt(5))

    def test_texture_validation_and_png(self):
        self.assertEqual(forge.decode_png_bytes(SWATCH.to_png_bytes()), SWATCH)
        for args in [(2, 2, [[(0, 0, 0)]]), (1, 1, [[(1, 2)]]), (1, 1, [[(0, 0, 256)]])]:
            self.assertRaises(ValueError, TextureImage, *args)
        self.assertRaises(ValueError, forge.decode_png_bytes, b"not png")

    def test_split_filtered_rgba(self):
        def chunk(tag, body):
            return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))
        def rgba(delta):  # Sub filter: second RGBA residual is relative to the first pixel.
            head = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 6, 0, 0, 0))
            data = zlib.compress(bytes((1, 1, 2, 3, 255, 4, 5, 6, delta)))
            return head + b"".join(chunk(b"IDAT", bytes([x])) for x in data) + chunk(b"IEND", b"")
        grey = chunk(b"IHDR", struct.pack(">IIBBBBB", 2048, 1, 8, 0, 0, 0, 0))
        grey += chunk(b"IDAT", zlib.compress(bytes(2049))) + chunk(b"IEND", b"")
        self.assertEqual(forge.decode_png_bytes(BLUE.to_png_bytes()[:8] + grey).width, 2048)
        raw = rgba(0)
        self.assertEqual(forge.decode_png_bytes(raw).pixels, [[(1, 2, 3), (5, 7, 9)]])
        for invalid in (rgba(255), raw + b"trailing", raw[:-13] + bytes([raw[-13] ^ 1]) + raw[-12:],
                        raw[:33] + chunk(b"IDAT", b"bad") + raw[-12:]):
            self.assertRaises(ValueError, forge.decode_png_bytes, invalid)

    def test_writer_shape_and_float_range(self):
        big = TextureImage(1366, 1, [[(1, 2, 3)] * 1366])
        self.assertRaises(ValueError, write_glb, replace(TRI, texture=big))
        self.assertRaises(ValueError, write_glb, replace(TRI, normals=[(0, 0, 2)] * 3))
        for row in [(0, 0), (True, 0, 0), (1e300, 0, 0), (10**400, 0, 0), (math.nan, 0, 0)]:
            self.assertRaises(ValueError, write_glb, replace(TRI, positions=[row] + POINTS[1:]))
        for c in (True, -1, 256, 0.0):
            self.assertRaises(ValueError, write_glb, replace(TRI, colors=[(c, 0, 0, 255)] * 3))
        self.assertRaises(ValueError, write_glb, replace(TRI, indices=[(True, 1, 2)]))
        self.assertRaises(ValueError, write_glb, replace(TRI, uvs=[(True, 1)] * 3))

class TestGLB(unittest.TestCase):
    def setUp(self):
        self.doc, self.data, self.prim = triangle()
        self.mesh = replace(TRI, name="sample", texture=SWATCH, extras={"style": "ps1", "level": 3},
                            colors=[(255, 0, 0, 255), (0, 255, 0, 128), (0, 0, 255, 64)])

    def test_roundtrip(self):
        raw = write_glb(self.mesh)
        self.assertEqual(struct.unpack_from("<4sII", raw), (b"glTF", 2, len(raw)))
        doc, body = parts(raw)
        self.assertEqual(doc["meshes"][0]["extras"], {"dmk_mesh": self.mesh.extras})
        self.assertEqual(doc["asset"], {"version": "2.0", "generator": "dmk-mesh-forge"})
        self.assertEqual((doc["images"][0]["mimeType"], doc["samplers"][0]["magFilter"]), ("image/png", 9728))
        self.assertEqual(doc["buffers"][0]["byteLength"], len(body))
        self.assertEqual((doc["accessors"][0]["min"], doc["accessors"][0]["max"]), ([0, 0, 0], [1, 1, 0]))
        self.assertTrue(all(v["byteOffset"] % 4 == 0 for v in doc["bufferViews"]))
        self.assertEqual(read_glb(raw), self.mesh)
        self.assertEqual(read_glb(write_glb(replace(TRI, normals=[(0, 0, .999990001)] * 3))), TRI)
        doc["materials"][0]["doubleSided"] = True
        doc["nodes"].append({"name": "marker"})
        doc["nodes"][0]["scale"] = [1, 1, 1]
        for acc in doc["accessors"]:
            acc["componentType"] = float(acc["componentType"])
        self.assertEqual(read_glb(pack(doc, body)), self.mesh)
        for name, code in (("NORMAL", 5121), ("TEXCOORD_0", 5123), ("COLOR_0", 5125)):
            edited, _ = parts(raw)
            index = edited["meshes"][0]["primitives"][0]["attributes"][name]
            edited["accessors"][index]["componentType"] = code
            self.assertRaisesRegex(ValueError, name, read_glb, pack(edited, body))
        doc["meshes"][0]["extras"]["dmk_mesh"] = {"x": math.nan}
        self.assertRaises(ValueError, read_glb, pack(doc, body))

    def test_atomic_file_write(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "asset.glb"
        path.parent.chmod(0o775)  # ordinary mkdir under umask 0002
        self.assertEqual(write_glb(self.mesh, path), path.read_bytes())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for mode, expect in ((0o400, 0o400), (0o644, 0o600), (0o640, 0o600)):
            path.chmod(mode)
            write_glb(self.mesh, str(path))
            self.assertEqual(path.stat().st_mode & 0o777, expect)
        self.assertEqual(load_mesh(path), self.mesh)
        self.assertEqual(list(path.parent.iterdir()), [path])
        self.assertRaisesRegex(ValueError, "regular", read_glb, Path(os.devnull))

    def test_inline_buffer_without_bin(self):
        uri = "data:application/octet-stream;base64," + base64.b64encode(self.data).decode()
        self.doc["buffers"][0]["uri"] = uri
        self.assertEqual(read_glb(pack(self.doc, None)).positions, POINTS)
        self.assertRaises(ValueError, read_glb, pack(self.doc, self.data))
        self.doc["buffers"][0]["uri"] = "other.bin"
        self.assertRaises(ValueError, read_glb, pack(self.doc, None))

    def test_corrupt_inputs(self):
        good = pack(self.doc, self.data)
        for raw in (b"bad", b"XXXX" + good[4:], good[:-4], good[:4] + struct.pack("<I", 3) + good[8:],
                    good[:20] + b"\xff" * 16 + good[36:], good + bytes(4)):
            self.assertRaises(ValueError, read_glb, raw)
        for extra in (bytes(4), struct.pack("<I4s", 0, b"BIN\0"), struct.pack("<I4s", 0, b"JSON")):
            self.assertRaises(ValueError, read_glb, pack(self.doc, self.data, extra))
        self.assertRaisesRegex(ValueError, "JSON", read_glb, pack(self.doc, self.data, spaces=16 << 20))

    def test_inline_vs_external_texture(self):
        doc, body = parts(write_glb(self.mesh))
        base = doc["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]
        image = doc["bufferViews"][doc["images"][0]["bufferView"]]
        for field, key, value in ((base, "texCoord", 1), (image, "byteStride", 4)):
            field[key] = value
            self.assertRaises(ValueError, read_glb, pack(doc, body))
            field.pop(key)
        doc["images"] = [{"uri": "data:image/png;base64," + base64.b64encode(SWATCH.to_png_bytes()).decode()}]
        doc["samplers"][0]["wrapS"] = 33071
        self.assertEqual(read_glb(pack(doc, body)), self.mesh)
        del doc["meshes"][0]["primitives"][0]["attributes"]["TEXCOORD_0"]
        self.assertEqual(read_glb(pack(doc, body)).uvs, [(0, 0)] * 3)
        for uri in ("https://example.org/texture.png", "other.png"):
            doc["images"] = [{"uri": uri}]
            self.assertRaises(ValueError, read_glb, pack(doc, body))

    def test_two_plus_thousand_triangles(self):
        # Both primitives must work in isolation, not merely fail on bad buffer sizes.
        body = self.data[:36] + self.data[36:] * 1002
        self.doc["buffers"][0]["byteLength"] = len(body)
        self.doc["bufferViews"][1]["byteLength"] = len(body) - 36
        self.doc["accessors"][1]["count"] = 6
        self.doc["accessors"].append(dict(self.doc["accessors"][1], count=3000, byteOffset=12))
        mesh = self.doc["meshes"][0]
        second = dict(self.prim, indices=2)
        for prim, count in ((self.prim, 2), (second, 1000)):
            mesh["primitives"] = [prim]
            self.assertEqual(read_glb(pack(self.doc, body)).triangle_count, count)
        mesh["primitives"] = [self.prim, second]
        self.assertRaisesRegex(ValueError, "primitive", read_glb, pack(self.doc, body))

    def test_implicit_weighted_normals(self):
        src = MeshData("fold", POINTS + [(0, 0, 2)], [(0, 0, 1)] * 4, TRI.uvs + [(1, 1)],
                       indices=[(0, 1, 2), (0, 3, 1)])
        doc, data = parts(write_glb(src))
        del doc["meshes"][0]["primitives"][0]["attributes"]["NORMAL"]
        dst = read_glb(pack(doc, data))
        self.assertEqual((dst.indices, dst.uvs), (src.indices, src.uvs))
        self.assertAlmostEqual(dst.normals[0][1], 2 / math.sqrt(5))

    def test_interleaved_stride(self):
        data = b"pad!" + b"".join(struct.pack("<4f", 99, *p) for p in POINTS) + self.data[36:]
        self.doc["buffers"][0]["byteLength"] = len(data)
        self.doc["bufferViews"][0].update(byteOffset=4, byteStride=16, byteLength=48)
        self.doc["bufferViews"][1].update(byteOffset=52)
        self.doc["accessors"][0].update(byteOffset=4)
        self.assertEqual(read_glb(pack(self.doc, data)).positions, POINTS)

    def test_unsigned_int_indices(self):
        for count, code in ((65535, 5123), (65536, 5125)):
            wide = MeshData("wide", [(0, 1, 2)] * count, [(0, 0, 1)] * count, [(0, 0)] * count,
                            indices=[(0, 1, count - 1)])
            raw = write_glb(wide)
            self.assertEqual(parts(raw)[0]["accessors"][-1]["componentType"], code)
            self.assertEqual(read_glb(raw), wide)

    def test_index_types(self):
        for code, fmt in ((5121, "B"), (5123, "H"), (5125, "I"), (5126, "f")):
            indices = struct.pack("<3" + fmt, 0, 1.9 if code == 5126 else 1, 2)
            self.doc["bufferViews"][1]["byteLength"] = len(indices)
            self.doc["buffers"][0]["byteLength"] = 36 + len(indices)
            self.doc["accessors"][1]["componentType"] = code
            raw = pack(self.doc, self.data[:36] + indices)
            if code == 5126:
                self.assertRaisesRegex(ValueError, "indices", read_glb, raw)
            else:
                self.assertEqual(read_glb(raw).indices, TRI.indices)

    def test_glb_buffer_and_accessor_types(self):
        raw = pack(self.doc, self.data)
        self.assertEqual(parts(raw)[1], self.data + bytes(2))
        short = read_glb(pack(self.doc, self.data, pad_bin=False))
        self.assertEqual((short.indices, len(write_glb(short)) % 4), (TRI.indices, 0))
        self.assertEqual((read_glb(raw).positions, read_glb(raw).indices), (POINTS, TRI.indices))
        for target, key, value in (
            ("doc", "meshes", self.doc["meshes"] * 2), ("doc", "nodes", self.doc["nodes"] * 2), ("doc", "scenes", [{}]),
            ("node", "translation", [1, 0, 0]), ("node", "skin", 0), ("node", "extensions", {"EXT_mesh_gpu_instancing": {}}),
            ("iv", "byteStride", 4), ("p", "mode", 5), ("a", "min", None), ("v", "target", 34963), ("a", "type", "VEC2"),
            ("a", "componentType", 5121), ("a", "componentType", []),
            ("a", "sparse", {"count": 1}), ("i", "type", "VEC3"), ("p", "indices", 0),
            ("v", "buffer", 9), ("v", "byteLength", 4), ("v", "byteStride", 4),
            ("v", "byteOffset", -4), ("v", "byteOffset", 10**400), ("b", "byteLength", 4),
            ("i", "bufferView", 0), ("a", "count", 0), ("a", "count", -1), ("a", "count", math.inf), ("a", "count", 10**400),
            ("a", "byteOffset", -32), ("a", "bufferView", 9), ("i", "count", 6), ("p", "attributes", {}),
            ("p", "indices", 9), ("p", "material", 0), ("a", "normalized", 1), ("i", "normalized", True),
        ):
            doc, data, prim = triangle()
            section = dict(zip("ai", doc["accessors"]), p=prim, b=doc["buffers"][0], doc=doc,
                           v=doc["bufferViews"][0], iv=doc["bufferViews"][1], node=doc["nodes"][0])
            section[target][key] = value
            with self.subTest(target=target, key=key, value=value), self.assertRaises(ValueError):
                read_glb(pack(doc, data))

        for key in ("bufferViews", "accessors", "meshes", "count", "componentType", "type"):
            doc, data, _ = triangle()
            (doc if key in doc else doc["accessors"][0]).pop(key)
            self.assertRaises(ValueError, read_glb, pack(doc, data))
        stripped = {k: v for k, v in self.doc.items() if k not in ("scene", "scenes", "nodes")}
        self.assertEqual(read_glb(pack(stripped, self.data)).vertex_count, 3)
        for data in (self.data[:38] + struct.pack("<H", 9) + self.data[40:], struct.pack("<f", math.nan) + self.data[4:]):
            self.assertRaises(ValueError, read_glb, pack(self.doc, data))

    def attribute(self, component, row, **flags):
        fmt = {5121: "B", 5123: "H", 5126: "f"}[component]
        values = struct.pack("<" + fmt * len(row), *row) * 3
        doc, data, prim = triangle()
        prim.pop("indices")
        prim["attributes"]["TEXCOORD_0" if len(row) == 2 else "COLOR_0"] = 1
        doc["accessors"][1].update(componentType=component, type=f"VEC{len(row)}", **flags)
        doc["bufferViews"][1]["byteLength"] = len(values)
        doc["buffers"][0]["byteLength"] = 36 + len(values)
        mesh = read_glb(pack(doc, data[:36] + values))
        self.assertEqual(mesh.indices, TRI.indices)
        samples = mesh.uvs if len(row) == 2 else mesh.colors
        assert samples is not None
        return samples[0]

    def test_color_and_uv_encodings(self):
        for flags in ({}, {"normalized": False}):
            for row, alpha in (((1, .5, 0), 255), ((1, .5, 0, .25), 64)):
                self.assertEqual(self.attribute(5126, row, **flags), (255, 128, 0, alpha))
        self.assertEqual(self.attribute(5126, (2, .25, -1)), (255, 64, 0, 255))
        for value in (math.inf, -math.inf, math.nan):
            self.assertRaises(ValueError, self.attribute, 5126, (1, value, 0))
        self.assertEqual(self.attribute(5123, (0, 65535), normalized=True), (0., 1.))
        self.assertRaises(ValueError, self.attribute, 5121, (1, 2, 3, 4))
        self.assertEqual(self.attribute(5121, (1, 2, 3, 4), normalized=True), (1, 2, 3, 4))
        self.assertEqual(self.attribute(5123, (0, 256, 65535, 1), normalized=True), (0, 1, 255, 0))

    def test_decode_budget(self):
        self.doc["accessors"][0]["count"] = 131_073
        self.doc["bufferViews"][0]["byteLength"] = self.doc["buffers"][0]["byteLength"] = 131_073 * 12
        self.assertRaisesRegex(ValueError, "decode budget", read_glb, pack(self.doc, bytes(131_073 * 12)))

class TestOBJ(unittest.TestCase):
    vertices = "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
    face = vertices + "f 1 2 3\n"
    uvs = "vt 0 0\nvt 1 0\nvt 0 1\n"

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.obj, self.mtl = self.root / "model.obj", self.root / "model.mtl"
        (self.root / "blue.png").write_bytes(BLUE.to_png_bytes())

    def load(self, text):
        self.obj.write_text(text, encoding="utf-8")
        return load_obj(str(self.obj))

    def mapped(self, spec):
        self.mtl.write_text(f"newmtl fabric\nmap_Kd {spec}\n", encoding="utf-8")
        return self.load("mtllib model.mtl\n" + self.face).texture.pixels

    def test_fan_triangulation_and_vflip(self):
        mesh = self.load("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                         "vn 0 0 1\nf 1/1/1 2/2/1 3/3/1 4/4/1\n")
        self.assertEqual(mesh.indices, [(0, 1, 2), (0, 2, 3)])
        self.assertEqual(mesh.uvs, [(0, 1), (1, 1), (1, 0), (0, 0)])
        self.assertEqual(mesh.normals, [(0, 0, 1)] * 4)

    def test_indices_normals_and_vertex_colors(self):
        for face in ("f -3/-3 -2/-2 -1/-1", "f 1/1/ 2/2/ 3/3/", "vn 1 0 0\nf 1/1/1 2/2 3/3"):
            mesh = self.load(self.vertices + self.uvs + face)
            self.assertEqual(mesh, replace(TRI, name="model", uvs=[(0, 1), (1, 1), (0, 0)], extras={"source": "model.obj"}))
        vertices = "v 0 0 0\nv 1e-9 0 0\nv 0 1e-9 0\n"
        self.assertEqual(self.load(vertices + "f 1 2 3").normals, [(0, 1, 0)] * 3)
        self.assertEqual(self.load(vertices + "vn 0 0 1e-15\nf 1//1 2//1 3//1").normals, TRI.normals)

        mesh = self.load("v 0 0 0 255 0 0\nv 1 0 0 .5 1 0\nv 0 1 0 0 0 1\nvn 0 0 2\nf 1//1 2//1 3//1")
        self.assertEqual(mesh.colors, [(255, 0, 0, 255), (128, 255, 0, 255), (0, 0, 255, 255)])
        self.assertEqual(mesh.normals, TRI.normals)

    def test_mtl_options_and_obj_records(self):
        for name in ("3.png", "my tex.png", "-odd.png", "-s", "tex#1.png"):
            (self.root / name).write_bytes(BLUE.to_png_bytes())
        for spec in ('"tex#1.png"', "blue.png", "-mm 0 1 blue.png", "-s .5 .5 .5 blue.png", "-o 1e-3 1e-3 0 blue.png",
                     "-t 1 blue.png", "-s 1 blue.png", "-o 0 0 blue.png", "-texres 4 -odd.png", '"-s"',
                     "-s 1 1 1 my tex.png", "-clamp on 3.png", "-o -.5 0 -mm 0 1 blue.png"):
            self.assertEqual(self.mapped(spec), BLUE.pixels, msg=spec)

    def test_material_mapping(self):
        source = "mtllib model.mtl\nusemtl fabric\n" + self.vertices + self.uvs + "f 1/1 2/2 3/3"
        (self.root / "pair.png").write_bytes(SWATCH.to_png_bytes())
        desc = "newmtl fabric\nKd 1 1 1\nmap_Kd -clamp on -s .5 .25 -o .125 .25 pair.png\n"
        self.mtl.write_text(desc)
        self.assertEqual(self.load(source).uvs, [(.125, .75), (.625, .75), (.125, .5)])
        for material in (desc, desc.split("map_Kd")[0]):
            self.mtl.write_text(material.replace("Kd 1 1 1", "Kd .5 1 1"))
            self.assertEqual(self.load(source).colors, [(128, 255, 255, 255)] * 3)
        self.assertIsNone(self.load("usemtl clay\n" + self.face).texture)
        self.assertRaises(ValueError, self.load, "mtllib model.mtl\nusemtl missing\n" + self.face)
        self.assertRaises(FileNotFoundError, self.load, "mtllib absent.mtl\n" + self.face)
        self.assertRaises(FileNotFoundError, self.mapped, "absent.png")
        self.mtl.write_text("newmtl first\nmap_Kd blue.png\nnewmtl other\n")
        self.assertEqual(self.load("mtllib model.mtl\nusemtl other\n" + self.face).texture.pixels, BLUE.pixels)
        self.assertRaises(ValueError, self.load, "mtllib " + "model.mtl " * 100 + "\n" + self.face)
        for libs in ("absent.mtl model.mtl", "absent.mtl\nmtllib model.mtl"):
            self.assertEqual(self.load("mtllib " + libs + "\n" + self.face).texture.pixels, BLUE.pixels)

    def test_nested_material_relative_to_library(self):
        folder = self.root / "materials"
        folder.mkdir()
        (folder / "blue.png").write_bytes(TextureImage(1, 1, [[(1, 2, 3)]]).to_png_bytes())
        (folder / "cloth.mtl").write_text("newmtl red\nmap_Kd red.png\nnewmtl blue\nmap_Kd blue.png\n")
        self.assertEqual(self.load("mtllib materials/cloth.mtl\nusemtl blue\n" + self.face).texture.pixels, [[(1, 2, 3)]])
        (self.root / "alias.png").symlink_to("blue.png")
        (self.root / "my lib.mtl").write_text("map_Kd alias.png\n")
        self.assertEqual(self.load('mtllib "my lib.mtl"\n' + self.face).texture.pixels, BLUE.pixels)

    def test_mtl_traversal_rejected(self):
        self.mtl.write_text("map_Kd blue.png\n")
        for start in ("", "mtllib model.mtl\n"):
            self.assertRaises(ValueError, self.load, start + "mtllib ../escape.mtl\n" + self.face)
        self.assertRaises(ValueError, self.mapped, str(self.root / "blue.png"))
        other = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (other / "x.png").write_bytes(BLUE.to_png_bytes())
        (self.root / "outside").symlink_to(other, target_is_directory=True)
        self.assertRaises(ValueError, self.mapped, "outside/x.png")

    def test_missing_and_bad_input(self):
        self.assertRaises(FileNotFoundError, load_obj, self.obj)
        for text in ("usemtl\n" + self.face, "v 0 0 0", "v 0 0 0\nv 1 0 0\nf 1 9 2", "v 0 0 0 1 0 0\n" + self.face):
            self.assertRaises(ValueError, self.load, text)
        for record in ("v 0 0", "vt 0", "vn 0 0", "f 1 2", "vt inf 0", "vn 0 nan 0", "v 0 0 0 inf 0 0"):
            self.assertRaises(ValueError, self.load, self.face + record)
        self.obj.write_bytes(b"v 0 0 0\n\xff\xfe\n")
        self.assertRaises(ValueError, load_obj, self.obj)
        (self.root / "model.fbx").touch()
        self.assertRaises(ValueError, load_mesh, self.root / "model.fbx")
        (self.root / "bad.png").write_bytes(BLUE.to_png_bytes()[:-12] + b"\xff" * 12)
        self.assertRaises(ValueError, self.mapped, "bad.png")
