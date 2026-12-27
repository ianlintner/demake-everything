"""Mesh Forge: right-handed Y-up meshes, CCW triangles and top-left texture UVs."""
from __future__ import annotations

import json
import math
import os
import re
import struct
import tempfile
import zlib
from base64 import b64decode
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dmk.art.render import encode_png_rgb
from dmk.rules.profiles import _png_pixels

from .presets import RGB, RGBA8, Vec2, Vec3

_MAX_BYTES = 256 << 20
_FLOAT_MAX = float.fromhex("0x1.fffffep127")
_PNG = b"\x89PNG\r\n\x1a\n"


def _require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _rows(rows, width, valid):
    return all(isinstance(r, tuple) and len(r) == width and all(map(valid, r)) for r in rows)


def _byte(value):
    return type(value) is int and 0 <= value <= 255


@dataclass
class TextureImage:
    width: int
    height: int
    pixels: list[list[RGB]]
    name: str = "albedo"

    def __post_init__(self) -> None:
        _require(all(type(n) is int and n > 0 for n in (self.width, self.height)), "invalid texture size")
        _require(len(self.pixels) == self.height and all(
            len(row) == self.width and _rows(row, 3, _byte) for row in self.pixels), "invalid RGB grid")

    def to_png_bytes(self) -> bytes:
        return encode_png_rgb(self.pixels)


def decode_png_bytes(data: bytes, name: str = "albedo") -> TextureImage:
    """Give the shared decoder one IDAT, independent of how the encoder split it."""
    _require(len(data) <= _MAX_BYTES and data.startswith(_PNG), "expected a PNG image")
    pos, stream = 8, bytearray(b"IDAT")
    header = b""
    while pos + 12 <= len(data):
        size, tag = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + size
        _require(end <= len(data), "truncated PNG chunk")
        if tag == b"IHDR":
            _require(pos == 8 and size == 13, "invalid PNG header")
            header = data[:end]
        elif tag == b"IDAT":
            _require(len(stream) - 4 + size <= 64 << 20, "PNG image data too large")
            stream.extend(memoryview(data)[pos + 8:end - 4])
        elif tag == b"IEND":
            break
        pos = end
    else:
        raise ValueError("missing PNG end")
    _require(header and len(stream) > 4 and size == 0, "invalid PNG structure")
    with tempfile.TemporaryDirectory(prefix="dmk-mesh-png-") as folder:
        tmp = Path(folder) / "texture.png"
        with tmp.open("wb") as out:
            out.write(header + struct.pack(">I", len(stream) - 4))
            out.write(stream)
            out.write(struct.pack(">I", zlib.crc32(stream)) + data[pos:end])
        try:
            pixels, w, h = _png_pixels(tmp)
        except (zlib.error, IndexError, struct.error) as exc:
            raise ValueError("invalid PNG image data") from exc
    return TextureImage(w, h, [pixels[i:i+w] for i in range(0, len(pixels), w)], name)


@dataclass
class MeshData:
    name: str
    positions: list[Vec3]
    normals: list[Vec3]
    uvs: list[Vec2]
    colors: list[RGBA8] | None = None
    indices: list[tuple[int, int, int]] = field(default_factory=list)
    texture: TextureImage | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    triangle_count = property(lambda self: len(self.indices))
    vertex_count = property(lambda self: len(self.positions))

    def bounds(self) -> tuple[Vec3, Vec3]:
        _require(self.positions, "mesh has no positions")
        x, y, z = zip(*self.positions)
        return (min(x), min(y), min(z)), (max(x), max(y), max(z))

    def validate(self) -> None:
        n = self.vertex_count
        _require(n and self.indices, "mesh must have positions and indices")
        for rows, size in ((self.positions, 3), (self.normals, 3), (self.uvs, 2)):
            _require(len(rows) == n and _rows(rows, size, _float32), "invalid vertex data")
        if self.colors is not None:
            _require(len(self.colors) == n and _rows(self.colors, 4, _byte), "invalid RGBA8 colours")
        _require(_rows(self.indices, 3, lambda i: type(i) is int and 0 <= i < n), "invalid triangle index")


def _float32(v):
    return type(v) in (int, float) and abs(v) <= _FLOAT_MAX


def _cross(a: Vec3, b: Vec3, c: Vec3) -> Vec3:
    x, y, z = (v - u for u, v in zip(a, b))
    p, q, r = (v - u for u, v in zip(a, c))
    return y*r - z*q, z*p - x*r, x*q - y*p


def _unit(v) -> Vec3:
    length = math.hypot(*v)
    return (v[0]/length, v[1]/length, v[2]/length) if length >= 1e-12 else (0., 1., 0.)


def compute_vertex_normals(positions: Sequence[Vec3], indices: Sequence[tuple[int, int, int]]) -> list[Vec3]:
    """Accumulate area-weighted face normals; degenerate vertices default to +Y."""
    acc = [[0.] * 3 for _ in positions]
    for a, b, c in indices:
        face = _cross(positions[a], positions[b], positions[c])
        for i in (a, b, c):
            for axis, value in enumerate(face):
                acc[i][axis] += value
    return list(map(_unit, acc))


# Wavefront: resolve inside the owner directory, then open each component once.
def _sidecar(root: Path, parent: Path, name: str) -> tuple[Path, bytes]:
    _require(name and not Path(name).is_absolute() and "\\" not in name, "invalid sidecar path")
    _require(os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW"), "sidecar access unsupported")
    try:
        path = (parent / name).resolve()
        _require(path.is_relative_to(parent), "sidecar outside its owner directory")
        relative = path.relative_to(root)
        _require(relative.parts, "expected sidecar file")
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in relative.parts:
                nxt = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                os.close(fd)
                fd = nxt
            _require(os.fstat(fd).st_mode & 0o170000 == 0o100000, "expected regular sidecar")
            with os.fdopen(fd, "rb", closefd=False) as src:
                data = src.read(_MAX_BYTES + 1)
            _require(len(data) <= _MAX_BYTES, "sidecar too large")
            return path, data
        finally:
            os.close(fd)
    except FileNotFoundError:
        raise
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"cannot open sidecar {name!r}") from exc


_TOKEN = re.compile(r'"[^"]*"|[^\s"]+')
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_SWITCHES = {"-clamp", "-blendu", "-blendv", "-boost", "-bm", "-cc", "-imfchan", "-texres", "-type"}


def _mtl_name(text: str) -> str:
    tokens = _TOKEN.findall(text)
    i = 0
    while i < len(tokens):
        option = tokens[i].lower()
        if option in ("-s", "-o", "-t", "-mm"):
            start = i = i + 1
            limit = 2 if option == "-mm" else 3
            while i < min(start + limit, len(tokens)) and _NUMBER.fullmatch(tokens[i]):
                i += 1
            _require(i - start >= (2 if option == "-mm" else 1), "missing numeric map_Kd option")
        elif option in _SWITCHES:
            i += 2
        else:
            return " ".join(t.strip('"') for t in tokens[i:])
    raise ValueError("missing map_Kd filename")


def _texture(root: Path, libraries: list[str]) -> TextureImage | None:
    missing = None
    for name in libraries:
        try:
            mtl, data = _sidecar(root, root, name)
            for line in data.decode("utf-8-sig").splitlines():
                words = line.partition("#")[0].split(None, 1)
                if words and words[0] == "map_Kd":
                    _require(len(words) == 2, "missing map_Kd filename")
                    png, blob = _sidecar(root, mtl.parent, _mtl_name(words[1]))
                    return decode_png_bytes(blob, png.stem)
        except FileNotFoundError as exc:
            missing = exc
    if missing:
        raise missing
    return None


def _corner(token, counts):
    match = re.fullmatch(r"(-?\d+)(?:/(-?\d+)?(?:/(-?\d+)?)?)?", token)
    if not match:
        raise ValueError(f"bad OBJ corner: {token!r}")
    def index(value, count):
        if value is None:
            return None
        i = int(value)
        _require(i != 0 and -count <= i <= count, "OBJ index out of range")
        return i - 1 if i > 0 else count + i
    return tuple(map(index, match.groups(), counts))


def _obj_channel(value: float) -> int:
    return max(0, min(255, round(value if value > 1 else value * 255)))


def load_obj(path: Path) -> MeshData:
    """Map one vertex per (position, UV, normal) corner; preserve UV seams."""
    vertices, texcoords, normals, colors, libraries, indices = [], [], [], [], [], []
    corners = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        words = line.partition("#")[0].split(None, 1)
        if not words:
            continue
        tag, text = words[0], words[1] if len(words) > 1 else ""
        if tag == "mtllib":
            libraries.extend(t.strip('"') for t in _TOKEN.findall(text))
        elif tag in ("v", "vt", "vn"):
            values = tuple(map(float, text.split()))
            _require(len(values) >= (2 if tag == "vt" else 3) and all(map(_float32, values)), f"bad OBJ {tag}")
            if tag == "vt":
                texcoords.append((values[0], 1 - values[1]))
            elif tag == "vn":
                normals.append(values[:3])
            else:
                if len(values) >= 6:
                    colors.append((*map(_obj_channel, values[3:6]), 255))
                vertices.append(values[:3])
        elif tag == "f":
            counts = len(vertices), len(texcoords), len(normals)
            face = [corners.setdefault(_corner(t, counts), len(corners)) for t in text.split()]
            _require(len(face) >= 3, "short OBJ face")
            indices.extend((face[0], face[i], face[i + 1]) for i in range(1, len(face) - 1))
    _require(indices, "OBJ has no faces")
    _require(not colors or len(colors) == len(vertices), "mixed OBJ vertex colours")
    pos = [vertices[v] for v, _, _ in corners]
    uv = [texcoords[t] if t is not None else (0., 0.) for _, t, _ in corners]
    rgb = [colors[v] for v, _, _ in corners] if colors else None
    norm = [normals[n] for _, _, n in corners if n is not None]
    if len(norm) != len(pos):
        norm = compute_vertex_normals(pos, indices)
    return _checked(MeshData(path.stem, pos, norm, uv, rgb, indices,
                             _texture(path.parent.resolve(), libraries), {"source": path.name}))


def _checked(mesh: MeshData) -> MeshData:
    mesh.validate()
    return mesh


# One buffer; targets distinguish index and vertex data for browser loaders.
_FORMAT = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}
_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
_LAYOUT = {"POSITION": ((5126,), ("VEC3",)), "NORMAL": ((5126,), ("VEC3",)),
           "TEXCOORD_0": ((5126,), ("VEC2",)), "COLOR_0": ((5121, 5123, 5126), ("VEC3", "VEC4")),
           "indices": ((5121, 5123, 5125), ("SCALAR",))}


def write_glb(mesh: MeshData, path: Path | None = None) -> bytes:
    """Write one aligned, deterministic glTF 2.0 binary, optionally atomically to disk."""
    mesh.validate()
    data, views, accessors = bytearray(), [], []

    def view(payload, **extra):
        views.append(dict(buffer=0, byteOffset=len(data), byteLength=len(payload), **extra))
        data.extend(payload)
        data.extend(bytes(-len(data) % 4))
        return len(views) - 1

    def add(rows, shape, component=5126, **extra):
        flat = [v for row in rows for v in row]
        payload = struct.pack(f"<{len(flat)}{_FORMAT[component]}", *flat)
        index = view(payload, target=34963 if shape == "SCALAR" else 34962)
        accessors.append(dict(bufferView=index, count=len(flat) // _WIDTH[shape],
                              componentType=component, type=shape, **extra))
        return len(accessors) - 1

    low, high = mesh.bounds()
    attrs = {"POSITION": add(mesh.positions, "VEC3", min=low, max=high),
             "NORMAL": add(mesh.normals, "VEC3"), "TEXCOORD_0": add(mesh.uvs, "VEC2")}
    if mesh.colors is not None:
        attrs["COLOR_0"] = add(mesh.colors, "VEC4", 5121, normalized=True)
    indices = add(mesh.indices, "SCALAR", 5123 if mesh.vertex_count <= 65535 else 5125)
    prim: dict[str, Any] = {"attributes": attrs, "indices": indices}
    doc: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "dmk-mesh-forge"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": mesh.name}],
        "meshes": [{"name": mesh.name, "primitives": [prim], "extras": {"dmk_mesh": dict(mesh.extras)}}],
        "bufferViews": views, "accessors": accessors,
    }
    if mesh.texture is not None:
        prim["material"] = 0
        pbr = {"baseColorTexture": {"index": 0}, "metallicFactor": 0., "roughnessFactor": 1.}
        doc["images"] = [{"bufferView": view(mesh.texture.to_png_bytes()), "mimeType": "image/png"}]
        doc["samplers"] = [{"magFilter": 9728, "minFilter": 9728, "wrapS": 10497, "wrapT": 10497}]
        doc["textures"] = [{"sampler": 0, "source": 0}]
        doc["materials"] = [{"pbrMetallicRoughness": pbr}]
    doc["buffers"] = [{"byteLength": len(data)}]
    text = json.dumps(doc, separators=(",", ":"), allow_nan=False).encode("ascii")
    text += b" " * (-len(text) % 4)
    header = struct.pack("<4sIII4s", b"glTF", 2, 28 + len(text) + len(data), len(text), b"JSON")
    out = header + text + struct.pack("<I4s", len(data), b"BIN\0") + data
    if path is not None:
        with tempfile.TemporaryDirectory(dir=path.parent, prefix=".mesh-") as tmp:
            staged = Path(tmp) / "output.glb"
            staged.write_bytes(out)
            os.replace(staged, path)
    return out


def _uint(value) -> int:
    _require(type(value) in (int, float) and 0 <= value < 2**53 and value == int(value), "invalid GLB integer")
    return int(value)


def _object(obj):
    _require(isinstance(obj, dict), "expected GLB object")
    return obj


def _ref(items, index):
    i = _uint(index)
    _require(isinstance(items, list) and i < len(items), "GLB index out of range")
    return _object(items[i])


def _one(items, key):
    _require(isinstance(items, list) and len(items) == 1, f"expected exactly one GLB {key}")
    return _object(items[0])


class _Reader:
    """Validate the requested subset and its total cost before materializing rows."""
    def __init__(self, doc, data):
        buffer = _one(doc.get("buffers"), "buffer")
        size = _uint(buffer.get("byteLength"))
        # Tolerate an unpadded last BIN only at its exact logical length. Exports always align it.
        padding = len(data) - size
        _require("uri" not in buffer and padding in (0, -size % 4), "invalid GLB buffer")
        self.doc, self.data, self.cost = doc, memoryview(data)[:size], 0

    def view(self, index):
        view = _ref(self.doc.get("bufferViews"), index)
        start = _uint(view.get("byteOffset", 0))
        end = start + _uint(view.get("byteLength"))
        _require(_uint(view.get("buffer")) == 0 and end <= len(self.data), "invalid GLB bufferView")
        return view, self.data[start:end]

    def accessor(self, name, index):
        acc = _ref(self.doc.get("accessors"), index)
        component, shape = acc.get("componentType"), acc.get("type")
        allowed, shapes = _LAYOUT[name]
        _require(type(component) is int and component in allowed and shape in shapes, f"invalid {name} type")
        normalized = acc.get("normalized", False)
        _require(type(normalized) is bool and (not normalized or name == "COLOR_0" and component != 5126),
                 f"invalid {name} normalization")
        _require("sparse" not in acc, "sparse GLB data not supported")
        view, data = self.view(acc.get("bufferView"))
        row = struct.Struct("<" + _FORMAT[component] * _WIDTH[shape])
        size = struct.calcsize("<" + _FORMAT[component])
        count, offset = _uint(acc.get("count")), _uint(acc.get("byteOffset", 0))
        stride = _uint(view.get("byteStride", row.size))
        if "byteStride" in view:
            _require(4 <= stride <= 252 and stride % 4 == 0, "invalid GLB byteStride")
        start = _uint(view.get("byteOffset", 0)) + offset
        _require(row.size <= stride and offset % size == start % size == 0, "invalid GLB layout")
        _require(count and offset + (count - 1) * stride + row.size <= len(data), "short GLB accessor")
        self.cost += count * row.size
        _require(self.cost <= 32 << 20, "GLB accessor decode budget exceeded")
        return (row.unpack_from(data, offset + i * stride) for i in range(count))

    def texture(self, prim):
        if "material" not in prim:
            return None
        mat = _ref(self.doc.get("materials"), prim["material"])
        base = _object(mat.get("pbrMetallicRoughness", {})).get("baseColorTexture")
        if base is None:
            return None
        tex = _ref(self.doc.get("textures"), _object(base).get("index"))
        image = _ref(self.doc.get("images"), tex.get("source"))
        if "bufferView" in image:
            _require("uri" not in image and image.get("mimeType") == "image/png", "expected embedded PNG")
            return decode_png_bytes(bytes(self.view(image["bufferView"])[1]))
        uri = image.get("uri")
        _require(isinstance(uri, str) and uri.startswith("data:image/png;base64,"), "expected inline PNG")
        return decode_png_bytes(b64decode(uri.split(",", 1)[1], validate=True))


def _color(row, component) -> RGBA8:
    _require(all(map(math.isfinite, row)), "non-finite GLB COLOR_0 value")
    if component == 5126:
        row = tuple(round(max(0., min(1., c)) * 255) for c in row)
    elif component == 5123:
        row = tuple(c >> 8 for c in row)
    return row[0], row[1], row[2], row[3] if len(row) == 4 else 255


def read_glb(source: Path | bytes) -> MeshData:
    """Read one non-instanced triangle primitive; no external resources."""
    if isinstance(source, Path):
        with source.open("rb") as src:
            data = src.read(_MAX_BYTES + 1)
    else:
        data = source
    _require(28 <= len(data) <= _MAX_BYTES, "invalid GLB size")
    magic, version, length, n, tag = struct.unpack_from("<4sIII4s", data)
    _require((magic, version, length) == (b"glTF", 2, len(data)), "invalid GLB header")
    _require(tag == b"JSON" and n % 4 == 0 and n <= 16 << 20 and 28+n <= length, "invalid GLB JSON chunk")
    size, tag = struct.unpack_from("<I4s", data, 20+n)
    _require(tag == b"BIN\0" and 28 + n + size == length, "invalid GLB BIN chunk")
    try:
        doc = _object(json.loads(data[20:20 + n].decode("utf-8")))
    except RecursionError as exc:
        raise ValueError("GLB JSON too deeply nested") from exc
    _require(_object(doc.get("asset")).get("version") == "2.0", "expected glTF 2.0")
    mesh = _one(doc.get("meshes"), "mesh")
    prim = _one(mesh.get("primitives"), "primitive")
    nodes = doc.get("nodes", [])
    _require(isinstance(nodes, list), "invalid GLB nodes")
    refs = [_uint(v["mesh"]) for v in nodes if "mesh" in _object(v)]
    _require(refs in ([], [0]), "expected at most one node referencing mesh 0")
    _require(prim.get("mode", 4) == 4, "expected TRIANGLES")
    attrs = _object(prim.get("attributes"))
    _require("POSITION" in attrs, "missing POSITION")
    reader = _Reader(doc, memoryview(data)[28+n:])
    rows = {name: reader.accessor(name, attrs[name]) for name in ("POSITION", "NORMAL", "TEXCOORD_0", "COLOR_0")
            if name in attrs}
    indexed = reader.accessor("indices", prim["indices"]) if "indices" in prim else None
    pos = list(rows["POSITION"])
    ids = [row[0] for row in indexed] if indexed is not None else range(len(pos))
    _require(len(ids) % 3 == 0 and max(ids) < len(pos), "invalid GLB triangle indices")
    indices = list(zip(ids[::3], ids[1::3], ids[2::3]))
    normals = list(rows["NORMAL"]) if "NORMAL" in rows else compute_vertex_normals(pos, indices)
    uvs = list(rows["TEXCOORD_0"]) if "TEXCOORD_0" in rows else [(0., 0.)] * len(pos)
    colors = None
    if "COLOR_0" in rows:
        component = _ref(doc["accessors"], attrs["COLOR_0"])["componentType"]
        colors = [_color(row, component) for row in rows["COLOR_0"]]
    extras = _object(_object(mesh.get("extras", {})).get("dmk_mesh", {}))
    name = mesh.get("name", nodes[0].get("name", "mesh") if nodes else "mesh")
    _require(isinstance(name, str), "invalid GLB mesh name")
    return _checked(MeshData(name, pos, normals, uvs, colors, indices, reader.texture(prim), dict(extras)))


# Procedural examples. Keep independent vertices across flat faces and UV seams.
@dataclass
class _Builder:
    positions: list[Vec3] = field(default_factory=list)
    normals: list[Vec3] = field(default_factory=list)
    uvs: list[Vec2] = field(default_factory=list)
    indices: list[tuple[int, int, int]] = field(default_factory=list)

    def emit(self, points, uvs, tris):
        base = len(self.positions)
        a, b, c = tris[0]
        normal = _unit(_cross(points[a], points[b], points[c]))
        self.positions.extend(points)
        self.normals.extend([normal] * len(points))
        self.uvs.extend(uvs)
        self.indices.extend((base + i, base + j, base + k) for i, j, k in tris)

    def finish(self, name, pixel) -> MeshData:
        pixels = [[pixel(x, y) for x in range(64)] for y in range(64)]
        return _checked(MeshData(name, self.positions, self.normals, self.uvs,
                                 indices=self.indices, texture=TextureImage(64, 64, pixels)))


_QUAD = [(0, 1, 2), (0, 2, 3)]


def _append_box(b: _Builder, p0: Vec3, p1: Vec3) -> None:
    x0, y0, z0 = p0
    x1, y1, z1 = p1
    for quad in (
        [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)],
        [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)],
        [(x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)],
        [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)],
        [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)],
        [(x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)],
    ):
        b.emit(quad, [(0, 1), (1, 1), (1, 0), (0, 0)], _QUAD)


def _ring(y: float, radius: float, sides: int) -> list[Vec3]:
    return [(radius * math.cos(math.tau * i / sides), y, radius * math.sin(math.tau * i / sides))
            for i in range(sides)]


def _cap(b: _Builder, ring: list[Vec3], up: bool) -> None:
    n = len(ring)
    uv = [(.5 + x, .5 + z) for x, _, z in _ring(0, .5, n)]
    # Increasing polar angle in XZ winds towards -Y. Reverse the top fan.
    fan = [(0, i + 1, (i + 1) % n + 1) for i in range(n)]
    if up:
        fan = [(i, k, j) for i, j, k in fan]
    b.emit([(0., ring[0][1], 0.), *ring], [(.5, .5), *uv], fan)


def _append_prism(b: _Builder, y0: float, y1: float, r0: float, r1: float, sides: int = 8) -> None:
    bottom, top = _ring(y0, r0, sides), _ring(y1, r1, sides)
    for i in range(sides):
        j = (i + 1) % sides
        u, v = i / sides, (i + 1) / sides
        b.emit([bottom[i], top[i], top[j], bottom[j]], [(u, 1), (u, 0), (v, 0), (v, 1)], _QUAD)
    _cap(b, top, True)
    _cap(b, bottom, False)


def _append_pyramid(b: _Builder, y0: float, y1: float, r0: float, sides: int = 8) -> None:
    ring = _ring(y0, r0, sides)
    for i in range(sides):
        b.emit([ring[i], (0., y1, 0.), ring[(i + 1) % sides]], [(0, 1), (.5, 0), (1, 1)], [(0, 1, 2)])
    _cap(b, ring, False)


def _plank_pixel(x: int, y: int) -> RGB:
    if min(x, y, 63 - x, 63 - y) < 6:
        dx, dy = min(x, 63 - x) - 3, min(y, 63 - y) - 3
        return (188, 184, 170) if dx*dx + dy*dy <= 5 else (44, 42, 40)
    if (y - 6) % 16 < 2:
        return 28, 20, 12
    grain = int(11 * math.sin(y * .31 + x * .09) + 6 * math.sin(y * .93 + x * .21))
    fleck = int(4 * math.sin(x * 1.7 + y * .53))
    return 126 + grain + fleck, 88 + grain // 2 + fleck // 2, 48 + grain // 3 + fleck // 3


def _stone_pixel(x: int, y: int) -> RGB:
    if 12 <= y <= 19 and x in (17, 18, 19, 44, 45, 46):
        return 244, 168, 60
    if abs(abs(x - 32) - abs(y - 32)) <= 2 and 18 < y < 46:
        return 52, 168, 158
    if y % 21 < 3:
        return 178, 146, 72
    strata = int(9 * math.sin(y * .42 + 2 * math.sin(x * .07)))
    grit = int(7 * math.sin(x * .87 + y * .31) + 4 * math.cos(x * 1.63 - y * .77))
    return 94 + strata + grit, 106 + strata + grit // 2, 118 + strata + grit // 3


def build_lowpoly_crate() -> MeshData:
    """A planked core, four posts, eight rails and four mid-height braces."""
    b = _Builder()
    _append_box(b, (-.44, -.44, -.44), (.44, .44, .44))
    for x in (-.46, .46):
        for z in (-.46, .46):
            _append_box(b, (x - .07, -.5, z - .07), (x + .07, .5, z + .07))
    for y in (-.46, .40):
        for x in (-.46, .46):
            _append_box(b, (x - .07, y, -.5), (x + .07, y + .10, .5))
        for z in (-.46, .46):
            _append_box(b, (-.5, y, z - .07), (.5, y + .10, z + .07))
    for v in (-.46, .46):
        _append_box(b, (-.5, -.05, v - .06), (.5, .09, v + .06))
        _append_box(b, (v - .06, -.05, -.5), (v + .06, .09, .5))
    return b.finish("lowpoly_crate", _plank_pixel)


def build_retro_totem() -> MeshData:
    """Stacked stone, wing segments, face relief and a closed crown."""
    b = _Builder()
    for section in ((-.90, -.62, .62, .54), (-.62, -.40, .54, .44), (-.40, -.10, .40, .38),
                    (-.10, .18, .38, .41), (.18, .42, .41, .44)):
        _append_prism(b, *section)
    for side in (-1, 1):
        for i, y in enumerate((-.20, .04, .28)):
            x = side * (.42 + .035 * i)
            left, right = sorted((x, x + side * .30))
            _append_box(b, (left, y, -.13), (right, y + .15, .13))
    for p0, p1 in (
        ((-.32, .36, .40), (.32, .43, .50)),
        ((-.09, .12, .40), (.09, .31, .52)),
        ((-.25, .24, .50), (-.09, .33, .55)),
        ((.09, .24, .50), (.25, .33, .55)),
        ((-.23, -.05, .42), (.23, .08, .52)),
    ):
        _append_box(b, p0, p1)
    _append_prism(b, .42, .56, .48, .40)
    _append_prism(b, .56, .68, .40, .30)
    _append_pyramid(b, .68, .94, .30)
    return b.finish("retro_totem", _stone_pixel)


BUILTIN_MESHES: dict[str, Callable[[], MeshData]] = {
    "lowpoly_crate": build_lowpoly_crate,
    "retro_totem": build_retro_totem,
}


def load_mesh(spec: str | Path) -> MeshData:
    """Resolve a builtin or read a mesh file from disk."""
    if str(spec).startswith("builtin:"):
        name = str(spec).removeprefix("builtin:")
        _require(name in BUILTIN_MESHES, f"Unknown builtin mesh: {name!r}")
        return BUILTIN_MESHES[name]()
    path = Path(spec)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    readers = {".obj": load_obj, ".glb": read_glb}
    ext = path.suffix.lower()
    _require(ext in readers, f"Unsupported mesh extension: {ext!r}")
    return readers[ext](path)
