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

from . import presets as limits
from .presets import RGB, RGBA8, Vec2, Vec3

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
        self.__post_init__()
        limits.check_image_size(self.width, self.height)
        return encode_png_rgb(self.pixels)


def decode_png_bytes(data: bytes, name: str = "albedo") -> TextureImage:
    """Give the shared decoder one IDAT, independent of how the encoder split it."""
    _require(len(data) <= limits.MAX_FILE and data.startswith(_PNG), "expected a PNG image")
    pos, stream, chunks = 8, bytearray(b"IDAT"), 0
    header = b""
    while pos + 12 <= len(data):
        size, tag = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + size
        _require(end <= len(data), "truncated PNG chunk")
        chunks += 1
        _require(chunks <= 65_536, "too many PNG chunks")
        crc, = struct.unpack_from(">I", data, end - 4)
        _require(crc == zlib.crc32(memoryview(data)[pos + 4:end - 4]), "invalid PNG checksum")
        if tag == b"IHDR":
            _require(pos == 8 and size == 13, "invalid PNG header")
            limits.check_image_size(*struct.unpack_from(">II", data, pos + 8))
            header = data[:end]
        elif tag == b"IDAT":
            _require(header and len(stream) - 4 + size <= 8 << 20, "invalid PNG image data")
            stream.extend(memoryview(data)[pos + 8:end - 4])
        elif tag == b"IEND":
            break
        pos = end
    else:
        raise ValueError("missing PNG end")
    _require(header and len(stream) > 4 and size == 0 and end == len(data), "invalid PNG structure")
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
        _require(n <= limits.MAX_VERTICES and self.triangle_count <= limits.MAX_TRIANGLES, "mesh too large")
        _require(isinstance(self.name, str) and isinstance(self.extras, dict), "invalid mesh metadata")
        for rows, size in ((self.positions, 3), (self.normals, 3), (self.uvs, 2)):
            _require(len(rows) == n and _rows(rows, size, _float32), "invalid vertex data")
        _require(all(abs(math.hypot(*v) - 1) < 1e-5 for v in self.normals), "non-unit normal")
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
def _asset(anchor: int, root: Path, parent: Path, name: str, limit: int) -> tuple[Path, bytes]:
    _require(name and not Path(name).is_absolute() and "\\" not in name, "invalid sidecar path")
    try:
        path = (parent / name).resolve()
        _require(path.is_relative_to(parent), "sidecar outside its owner directory")
        relative = path.relative_to(root)
        _require(relative.parts, "expected sidecar file")
        fd = os.dup(anchor)
        try:
            for part in relative.parts:
                nxt = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                os.close(fd)
                fd = nxt
            _require(os.fstat(fd).st_mode & 0o170000 == 0o100000, "expected regular sidecar")
            with os.fdopen(fd, "rb", closefd=False) as src:
                data = src.read(limit + 1)
            _require(len(data) <= limit, "asset too large")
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


def _lines(data):
    for i, match in enumerate(re.finditer(r"[^\r\n]+", data.decode("utf-8-sig"))):
        _require(i < limits.MAX_LINES and len(match[0]) <= limits.MAX_LINE, "Wavefront record budget")
        yield match[0].partition("#")[0].split(None, 1)


def _texture(anchor: int, root: Path, libraries: list[str]) -> TextureImage | None:
    missing = None
    for name in libraries:
        try:
            mtl, data = _asset(anchor, root, root, name, limits.MAX_MTL)
            for words in _lines(data):
                if words and words[0] == "map_Kd":
                    _require(len(words) == 2, "missing map_Kd filename")
                    png, blob = _asset(anchor, root, mtl.parent, _mtl_name(words[1]), limits.MAX_FILE)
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
    _require(os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW"), "OBJ requires dir_fd support")
    root = path.parent.resolve()
    anchor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        _, data = _asset(anchor, root, root, path.name, limits.MAX_OBJ)
        return _parse_obj(path, data, anchor, root)
    finally:
        os.close(anchor)


def _parse_obj(path, data, anchor, root):
    vertices, texcoords, normals, colors, libraries, indices = [], [], [], [], [], []
    corners = {}
    for words in _lines(data):
        if not words:
            continue
        tag, text = words[0], words[1] if len(words) > 1 else ""
        if tag == "mtllib":
            libraries.extend(t.strip('"') for t in _TOKEN.findall(text))
            _require(len(libraries) <= limits.MAX_LIBRARIES, "too many material libraries")
        elif tag in ("v", "vt", "vn"):
            values = tuple(map(float, text.split()))
            _require(len(values) >= (2 if tag == "vt" else 3) and all(map(_float32, values)), f"bad OBJ {tag}")
            if tag == "vt":
                texcoords.append((values[0], 1 - values[1]))
            elif tag == "vn":
                normals.append(_unit(values[:3]))
            else:
                if len(values) >= 6:
                    colors.append((*map(_obj_channel, values[3:6]), 255))
                vertices.append(values[:3])
        elif tag == "f":
            counts = len(vertices), len(texcoords), len(normals)
            face = [corners.setdefault(_corner(t, counts), len(corners)) for t in text.split()]
            _require(3 <= len(face) <= limits.MAX_TRIANGLES - len(indices) + 2, "invalid OBJ face size")
            _require(len(corners) <= limits.MAX_VERTICES, "too many OBJ corners")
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
                             _texture(anchor, root, libraries), {"source": path.name}))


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
    _require(len(text) <= limits.MAX_JSON and 28 + len(text) + len(data) <= limits.MAX_FILE, "GLB too large")
    header = struct.pack("<4sIII4s", b"glTF", 2, 28 + len(text) + len(data), len(text), b"JSON")
    out = header + text + struct.pack("<I4s", len(data), b"BIN\0") + data
    if path is not None:
        with tempfile.TemporaryDirectory(dir=path.parent, prefix=".mesh-") as tmp:
            staged = Path(tmp) / "output.glb"
            staged.write_bytes(out)
            try:
                mode = path.lstat().st_mode & 0o777
            except FileNotFoundError:
                pass
            else:
                staged.chmod(mode & staged.stat().st_mode)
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
        if data is None:
            uri = buffer.get("uri")
            prefixes = ("data:application/octet-stream;base64,", "data:application/gltf-buffer;base64,")
            _require(isinstance(uri, str) and uri.startswith(prefixes), "expected inline GLB buffer")
            data = b64decode(uri.split(",", 1)[1], validate=True)
            _require(len(data) == size, "wrong inline buffer length")
        else:
            _require("uri" not in buffer, "ambiguous GLB buffer")
        # Tolerate an unpadded last BIN only at its exact logical length. Exports always align it.
        padding = len(data) - size
        _require(padding in (0, -size % 4), "invalid GLB buffer")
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
        if name == "indices":
            _require("byteStride" not in view, "strided indices")
            self.restart = (1 << (8 * size)) - 1
            limit = 3 * limits.MAX_TRIANGLES
        else:
            _require(offset % 4 == stride % 4 == 0, "misaligned vertex data")
            limit = limits.MAX_VERTICES
        _require(count <= limit, "GLB accessor decode budget exceeded")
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
        pbr = _object(mat.get("pbrMetallicRoughness", {}))
        _require(pbr.get("baseColorFactor", [1]*4) == [1]*4, "unsupported base colour factor")
        base = pbr.get("baseColorTexture")
        if base is None:
            return None
        _require(_object(base).get("texCoord", 0) == 0 and not base.get("extensions"), "unsupported UV mapping")
        tex = _ref(self.doc.get("textures"), base.get("index"))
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
            data = src.read(limits.MAX_FILE + 1)
    else:
        data = source
    _require(20 <= len(data) <= limits.MAX_FILE, "invalid GLB size")
    magic, version, length, n, tag = struct.unpack_from("<4sIII4s", data)
    _require((magic, version, length) == (b"glTF", 2, len(data)), "invalid GLB header")
    _require(tag == b"JSON" and n % 4 == 0 and n <= limits.MAX_JSON and 20+n <= length, "invalid GLB JSON chunk")
    binary = None
    if 20 + n != length:
        _require(28 + n <= length, "short GLB chunk header")
        size, tag = struct.unpack_from("<I4s", data, 20 + n)
        _require(tag == b"BIN\0" and 28 + n + size == length, "invalid GLB BIN chunk")
        binary = memoryview(data)[28+n:]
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
    _require(not any(doc.get(k) for k in ("skins", "animations", "extensionsRequired")), "unsupported scene data")
    transforms = {"translation", "rotation", "scale", "matrix", "skin", "weights", "extensions"}
    _require(not any(transforms.intersection(node) for node in nodes), "only static, untransformed nodes")
    _require(not (prim.get("targets") or mesh.get("weights") or prim.get("extensions")), "unsupported primitive")
    _require(prim.get("mode", 4) == 4, "expected TRIANGLES")
    attrs = _object(prim.get("attributes"))
    _require("POSITION" in attrs, "missing POSITION")
    reader = _Reader(doc, binary)
    rows = {name: reader.accessor(name, attrs[name]) for name in ("POSITION", "NORMAL", "TEXCOORD_0", "COLOR_0")
            if name in attrs}
    indexed = reader.accessor("indices", prim["indices"]) if "indices" in prim else None
    pos = list(rows["POSITION"])
    ids = [row[0] for row in indexed] if indexed is not None else range(len(pos))
    _require(len(ids) % 3 == 0 and max(ids) < min(len(pos), getattr(reader, "restart", len(pos))),
             "invalid GLB triangle indices")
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


def build_lowpoly_crate() -> MeshData:
    b = _Builder()
    for bounds in limits.crate_boxes():
        _append_box(b, *bounds)
    return b.finish("lowpoly_crate", limits.plank_pixel)


def build_retro_totem() -> MeshData:
    """Stacked stone, wing segments, face relief and a closed crown."""
    b = _Builder()
    for section in ((-.90, -.62, .62, .54), (-.62, -.40, .54, .44), (-.40, -.10, .40, .38),
                    (-.10, .18, .38, .41), (.18, .42, .41, .44)):
        _append_prism(b, *section)
    for bounds in limits.totem_boxes():
        _append_box(b, *bounds)
    _append_prism(b, .42, .56, .48, .40)
    _append_prism(b, .56, .68, .40, .30)
    _append_pyramid(b, .68, .94, .30)
    return b.finish("retro_totem", limits.stone_pixel)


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
