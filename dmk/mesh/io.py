"""Static OBJ/GLB interchange; see dmk.mesh for the supported subset."""
import json
import math
import os
import re
import struct
import tempfile
import zlib
from base64 import b64decode
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dmk.art.render import encode_png_rgb
from dmk.rules.profiles import _png_pixels

from . import presets
from .presets import RGB, RGBA8, Vec2, Vec3, face_cross, unit_normal

_PNG = b"\x89PNG\r\n\x1a\n"

def _require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)

@dataclass
class TextureImage:
    width: int
    height: int
    pixels: list[list[RGB]]
    name: str = "albedo"

    def __post_init__(self) -> None:
        _require(all(type(n) is int and n > 0 for n in (self.width, self.height)), "invalid texture size")
        _require(len(self.pixels) == self.height and all(
            len(row) == self.width and presets.valid_rows(row, 3, presets.is_byte) for row in self.pixels), "invalid RGB grid")

    def to_png_bytes(self) -> bytes:
        self.__post_init__()
        presets.check_image_size(self.width, self.height)
        return encode_png_rgb(self.pixels)

def decode_png_bytes(data: bytes, name: str = "albedo") -> TextureImage:
    _require(len(data) <= presets.MAX_FILE and data.startswith(_PNG), "expected a PNG image")
    pos, stream = 8, bytearray()
    header, ended, palette, last_idat = bytearray(), False, False, -1
    for _ in range(65_536):
        _require(pos + 12 <= len(data), "missing PNG end")
        size, tag = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + size
        _require(end <= len(data), "truncated PNG chunk")
        crc, = struct.unpack_from(">I", data, end - 4)
        _require(crc == zlib.crc32(memoryview(data)[pos + 4:end - 4]), "invalid PNG checksum")
        if tag == b"IHDR":
            _require(pos == 8 and size == 13, "invalid PNG header")
            w, h, depth, colour, comp, method, interlace = struct.unpack_from(">IIBBBBB", data, pos + 8)
            presets.check_image_size(w, h, 1 if colour == 0 else 3)
            _require(depth == 8 and colour in (0, 2, 6) and not (comp or method or interlace), "unsupported PNG")
            header = bytearray(data[16:29])
        elif tag == b"IDAT":
            _require(header and not ended and len(stream) + size <= 8 << 20, "invalid PNG image data")
            last_idat = size
            stream.extend(memoryview(data)[pos + 8:end - 4])
        elif tag == b"IEND":
            break
        else:
            ended = last_idat >= 0
            if tag == b"PLTE":
                _require(header and colour and not (palette or ended or size % 3) and 0 < size <= 768, "bad PLTE")
                palette = True
            else:
                _require(tag != b"tRNS" and tag[0] & 32, "unsupported PNG chunk")
        pos = end
    else:
        raise ValueError("too many PNG chunks")
    _require(header and stream and size == 0 and end == len(data), "invalid PNG structure")
    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(body, zlib.crc32(tag)))
    try:
        decoder = zlib.decompressobj()
        expected = h * (1 + w * {0: 1, 2: 3, 6: 4}[colour])
        rows = decoder.decompress(stream, expected + 1)
        # PNG 11.2.4 permits unused bytes inside the final IDAT, but not after IEND.
        _require(len(rows) == expected and decoder.eof and len(decoder.unused_data) <= last_idat, "bad IDAT")
        if colour == 6:
            header[9] = 2
            stream = zlib.compress(presets.rgb_rows(rows, w))
        with tempfile.TemporaryDirectory(prefix="dmk-mesh-png-") as folder:
            tmp = Path(folder) / "texture.png"
            tmp.write_bytes(_PNG + chunk(b"IHDR", header) + chunk(b"IDAT", stream) + data[pos:end])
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
        _require(n <= presets.MAX_VERTICES and self.triangle_count <= presets.MAX_TRIANGLES, "mesh too large")
        _require(isinstance(self.name, str) and isinstance(self.extras, dict), "invalid mesh metadata")
        for rows, size in ((self.positions, 3), (self.normals, 3), (self.uvs, 2)):
            _require(len(rows) == n and presets.valid_rows(rows, size, presets.float32), "invalid vertex data")
        _require(all(abs(math.hypot(*v) - 1) < 1e-5 for v in self.normals), "non-unit normal")
        if self.colors is not None:
            _require(len(self.colors) == n and presets.valid_rows(self.colors, 4, presets.is_byte), "invalid RGBA8 colours")
        _require(presets.valid_rows(self.indices, 3, lambda i: type(i) is int and 0 <= i < n), "invalid triangle index")

def compute_vertex_normals(positions: Sequence[Vec3], indices: Sequence[tuple[int, int, int]]) -> list[Vec3]:
    acc = [[0.] * 3 for _ in positions]
    for a, b, c in indices:
        face = face_cross(positions[a], positions[b], positions[c])
        for i in (a, b, c):
            acc[i] = [v + delta for v, delta in zip(acc[i], face)]
    return [unit_normal(v, 1e-12) for v in acc]

def _walk(path: Path, anchor=None):
    """Pin every component from the filesystem root or an already-open directory."""
    _require(os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW"), "POSIX file handles required")
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY) if anchor is None else os.dup(anchor)
    try:
        for part in path.parts[1 if anchor is None else 0:]:
            nxt = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise

def _asset(anchor, root, parent, name, limit):
    _require(name and not Path(name).is_absolute() and "\\" not in name, "invalid sidecar path")
    try:
        path = (parent / name).resolve()
        _require(path.is_relative_to(parent), "sidecar outside its owner directory")
        with os.fdopen(_walk(path.relative_to(root), anchor), "rb") as src:
            _require(os.fstat(src.fileno()).st_mode & 0o170000 == 0o100000, "expected regular file")
            data = src.read(limit + 1)
        _require(len(data) <= limit, "asset too large")
        return path, data
    except FileNotFoundError:
        raise
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"cannot open sidecar {name!r}") from exc

_TOKEN = re.compile(r'"[^"]*"|[^\s"]+')
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_SWITCHES = {"-clamp", "-blendu", "-blendv", "-boost", "-bm", "-cc", "-imfchan", "-texres", "-type"}

def _mtl_name(text: str):
    tokens, i, opts = _TOKEN.findall(text), 0, {}
    while i < len(tokens):
        option = tokens[i].lower()
        if option in ("-s", "-o", "-t", "-mm"):
            start = i = i + 1
            limit = 2 if option == "-mm" else 3
            while i < min(start + limit, len(tokens)) and _NUMBER.fullmatch(tokens[i]):
                i += 1
            _require(i - start >= (2 if option == "-mm" else 1), "missing numeric map_Kd option")
            opts[option] = list(map(float, tokens[start:i]))
        elif option in _SWITCHES and i + 1 < len(tokens):
            opts[option] = tokens[i+1].lower()
            i += 2
        else:
            return " ".join(t.strip('"') for t in tokens[i:]), opts
    raise ValueError("missing map_Kd filename")

def _lines(data: bytes) -> Iterator[tuple[str, str]]:
    for i, match in enumerate(re.finditer(r"[^\r\n]+", data.decode("utf-8-sig"))):
        _require(i < presets.MAX_LINES and len(match[0]) <= presets.MAX_LINE, "Wavefront record budget")
        line = re.fullmatch(r'((?:"[^"]*"|[^"#])*)(?:#.*)?', match[0])
        if not line:
            raise ValueError("unclosed Wavefront quote")
        if words := line[1].strip().split(None, 1):
            yield words[0], words[1] if len(words) > 1 else ""

def _texture(anchor, root, libraries, selected, uvs):
    first = chosen = missing = None
    for name in libraries:  # Check even declarations after the selected map.
        try:
            mtl, data = _asset(anchor, root, root, name, presets.MAX_MTL)
        except FileNotFoundError as exc:
            missing = exc
            continue
        block: dict[str, str] = {}
        for tag, value in _lines(data):
            if tag == "newmtl":
                block = {}
                if value.strip('"') == selected and not chosen:
                    chosen = mtl.parent, block
            elif tag in ("map_Kd", "Kd", "d", "Tr", "map_d"):
                block.setdefault(tag, value)
                if tag == "map_Kd" and not first:
                    first = mtl.parent, block
    if missing and not (chosen or first):
        raise missing
    _require(not selected or not libraries or chosen, "unknown OBJ material")
    block = chosen[1] if chosen else first[1] if first else {}
    _require("map_d" not in block and float(block.get("d", 1)) == 1 and float(block.get("Tr", 0)) == 0,
             "unsupported material opacity")
    tint = list(map(float, block.get("Kd", "1").split()))
    _require(len(tint) in (1, 3) and all(0 <= c <= 1 for c in tint), "invalid diffuse tint")
    if not first:
        return None, tint
    owner, block = chosen if chosen and "map_Kd" in block else first
    filename, opts = _mtl_name(block["map_Kd"])
    png, blob = _asset(anchor, root, owner, filename, presets.MAX_FILE)
    texture = decode_png_bytes(blob, png.stem)
    _require(not any(opts.get("-t", [])) or texture.width == texture.height == 1, "unsupported turbulence")
    _require(opts.get("-mm", [0., 1.]) == [0., 1.], "unsupported material gain")
    presets.map_uv(uvs, opts)
    wrap = 33071 if opts.get("-clamp") == "on" else 10497
    presets.check_wrap(uvs, (texture.width, texture.height), (wrap, wrap))
    return texture, tint

def _corner(token, counts):
    parts = token.split("/")
    _require(parts[0] and len(parts) <= 3, "invalid OBJ corner")
    out: list[int | None] = [None, None, None]
    for slot, value in enumerate(parts):
        if value:
            _require(re.fullmatch(r"-?\d+", value), "invalid OBJ index")
            i, count = int(value), counts[slot]
            _require(i != 0 and -count <= i <= count, "OBJ index out of range")
            out[slot] = i - 1 if i > 0 else count + i
    return tuple(out)

def load_obj(path: Path | str) -> MeshData:
    path = Path(path)
    root = path.parent.resolve()
    anchor = _walk(root)
    try:
        _, data = _asset(anchor, root, root, path.name, presets.MAX_OBJ)
        return _parse_obj(path, data, anchor, root)
    finally:
        os.close(anchor)

def _parse_obj(path, data, anchor, root):
    vertices, texcoords, normals, colors, libraries, indices = [], [], [], [], [], []
    corners, materials, active = {}, set(), None
    for tag, text in _lines(data):
        if tag == "mtllib":
            libraries.extend(t.strip('"') for t in _TOKEN.findall(text))
            _require(len(libraries) <= presets.MAX_LIBRARIES, "too many material libraries")
        elif tag == "usemtl":
            active = text.strip('"')
            _require(active, "missing material name")
        elif tag in ("v", "vt", "vn"):
            values = tuple(map(float, text.split()))
            _require(len(values) >= (2 if tag == "vt" else 3) and all(map(presets.float32, values)), f"bad OBJ {tag}")
            if tag == "vt":
                texcoords.append(values[:2])
            elif tag == "vn":
                normals.append(unit_normal(values[:3]))
            else:
                if len(values) >= 6:
                    colors.append((*map(presets.obj_channel, values[3:6]), 255))
                vertices.append(values[:3])
        elif tag == "f":
            materials.add(active)
            _require(len(materials) == 1, "only a single OBJ material is supported")
            counts = len(vertices), len(texcoords), len(normals)
            face = [corners.setdefault(_corner(t, counts), len(corners)) for t in text.split()]
            _require(3 <= len(face) <= presets.MAX_TRIANGLES - len(indices) + 2, "invalid OBJ face size")
            _require(len(corners) <= presets.MAX_VERTICES, "too many OBJ corners")
            indices.extend((face[0], face[i], face[i + 1]) for i in range(1, len(face) - 1))
    _require(indices, "OBJ has no faces")
    _require(not colors or len(colors) == len(vertices), "mixed OBJ vertex colours")
    pos = [vertices[v] for v, _, _ in corners]
    texture, tint = _texture(anchor, root, libraries, materials.pop(), texcoords)
    uv = [(texcoords[t][0], 1. - texcoords[t][1]) if t is not None else (0., 0.) for _, t, _ in corners]
    rgb = [colors[v] for v, _, _ in corners] if colors else None
    if min(tint) < 1:
        r, g, b = tint if len(tint) == 3 else tint * 3
        rgb = [(round(x*r), round(y*g), round(z*b), a) for x, y, z, a in (rgb or [(255,)*4] * len(pos))]
    norm = [normals[n] for _, _, n in corners if n is not None]
    norm = norm if len(norm) == len(pos) else compute_vertex_normals(pos, indices)
    return _checked(MeshData(path.stem, pos, norm, uv, rgb, indices, texture, {"source": path.name}))

def _checked(mesh: MeshData) -> MeshData:
    mesh.validate()
    return mesh

_FORMAT = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}
_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
_LAYOUT = {"POSITION": ((5126,), ("VEC3",)), "NORMAL": ((5126,), ("VEC3",)),
           "TEXCOORD_0": ((5121, 5123, 5126), ("VEC2",)), "COLOR_0": ((5121, 5123, 5126), ("VEC3", "VEC4")),
           "indices": ((5121, 5123, 5125), ("SCALAR",))}

def write_glb(mesh: MeshData, path: Path | str | None = None) -> bytes:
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
             "NORMAL": add(map(unit_normal, mesh.normals), "VEC3"), "TEXCOORD_0": add(mesh.uvs, "VEC2")}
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
    _require(len(text) <= presets.MAX_JSON and 28 + len(text) + len(data) <= presets.MAX_FILE, "GLB too large")
    header = struct.pack("<4sIII4s", b"glTF", 2, 28 + len(text) + len(data), len(text), b"JSON")
    out = header + text + struct.pack("<I4s", len(data), b"BIN\0") + data
    if path is not None:
        _publish(Path(path), out)
    return out

def _publish(path, data):
    # Canonicalise ancestor symlinks for compatibility (e.g. symlinked TMPDIR)
    # and pin every real component of the resulting parent with _walk. The
    # leaf itself is never resolved: symlinked/non-owned destinations refuse.
    path = Path(path)
    parent = path.parent.resolve()
    fd = _walk(parent)
    try:
        try:
            old = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
            _require(old.st_mode & 0o170000 == 0o100000 and old.st_uid == os.geteuid(), "expected owned file")
            mode = old.st_mode & 0o600
        except FileNotFoundError:
            mode = 0o600
        tmp = ".mesh-" + os.urandom(16).hex()
        staged = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
        try:
            with os.fdopen(staged, "wb") as dest:
                dest.write(data)
                os.fchmod(dest.fileno(), mode)
            os.replace(tmp, path.name, src_dir_fd=fd, dst_dir_fd=fd)
        except BaseException:
            os.unlink(tmp, dir_fd=fd)
            raise
        made = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
        return made.st_dev, made.st_ino
    finally:
        os.close(fd)

def _unpublish(path, identity):
    """Remove only the exact file this process published, via a pinned fd."""
    path = Path(path)
    fd = _walk(path.parent.resolve())
    try:
        if identity is None:
            return
        current = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
        if (current.st_dev, current.st_ino) == identity and current.st_uid == os.geteuid():
            os.unlink(path.name, dir_fd=fd)
    except FileNotFoundError:
        pass
    finally:
        os.close(fd)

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
        _require(padding in (0, -size % 4) and not any(data[size:]), "invalid GLB buffer")
        self.doc, self.data, self.uses = doc, memoryview(data)[:size], {}

    def view(self, index, target=None):
        view = _ref(self.doc.get("bufferViews"), index)
        if target is None:
            _require(not {"byteStride", "target"}.intersection(view), "invalid image view")
        if index in self.uses:
            _require(target == self.uses[index] == 34962 and "byteStride" in view, "invalid shared view")
        self.uses[index] = target
        _require(view.get("target", target) == target, "invalid GLB view target")
        start = _uint(view.get("byteOffset", 0))
        end = start + _uint(view.get("byteLength"))
        _require(_uint(view.get("buffer")) == 0 and end <= len(self.data), "invalid GLB bufferView")
        return view, self.data[start:end]

    def accessor(self, name, index):
        acc = _ref(self.doc.get("accessors"), index)
        component, shape = _uint(acc.get("componentType")), acc.get("type")
        allowed, shapes = _LAYOUT[name]
        _require(component in allowed and shape in shapes, f"invalid {name} type")
        normalized = name != "indices" and component != 5126
        _require(acc.get("normalized", False) is normalized, f"invalid {name} normalization")
        if name == "POSITION":
            _require(all(isinstance(acc.get(k), list) and len(acc[k]) == 3 and all(type(v) in (int, float) for v in acc[k])
                         for k in ("min", "max")), "missing or invalid POSITION bounds")
        _require("sparse" not in acc, "sparse GLB data not supported")
        view, data = self.view(acc.get("bufferView"), 34963 if name == "indices" else 34962)
        row = struct.Struct("<" + _FORMAT[component] * _WIDTH[shape])
        size = struct.calcsize("<" + _FORMAT[component])
        count, offset = _uint(acc.get("count")), _uint(acc.get("byteOffset", 0))
        stride = _uint(view.get("byteStride", row.size))
        if name == "indices":
            _require("byteStride" not in view, "strided indices")
            self.restart = (1 << (8 * size)) - 1
            limit = 3 * presets.MAX_TRIANGLES
        else:
            _require(offset % 4 == stride % 4 == 0, "misaligned vertex data")
            limit = presets.MAX_VERTICES
        _require(count <= limit, "GLB accessor decode budget exceeded")
        _require("byteStride" not in view or 4 <= stride <= min(252, len(data)), "invalid GLB byteStride")
        start = _uint(view.get("byteOffset", 0)) + offset
        _require(row.size <= stride and offset % size == start % size == 0, "invalid GLB layout")
        _require(count and offset + (count - 1) * stride + row.size <= len(data), "short GLB accessor")
        rows = (row.unpack_from(data, offset + i * stride) for i in range(count))
        if name == "TEXCOORD_0" and normalized:
            scale = 255 if component == 5121 else 65535
            return ((u / scale, v / scale) for u, v in rows)
        return rows

    def texture(self, prim, uvs):
        if "material" not in prim:
            return None
        mat = _ref(self.doc.get("materials"), prim["material"])
        _require(mat.get("alphaMode", "OPAQUE") == "OPAQUE" and type(mat.get("doubleSided", False)) is bool, "bad material")
        _require("extensions" not in mat, "unsupported material extension")
        pbr = _object(mat.get("pbrMetallicRoughness", {}))
        _require(pbr.get("baseColorFactor", [1]*4) == [1]*4, "unsupported base colour factor")
        base = pbr.get("baseColorTexture")
        if base is None:
            return None
        _require(_uint(_object(base).get("texCoord", 0)) == 0 and "extensions" not in base, "unsupported UV mapping")
        tex = _ref(self.doc.get("textures"), base.get("index"))
        sampler = _ref(self.doc.get("samplers"), tex["sampler"]) if "sampler" in tex else {}
        image = _ref(self.doc.get("images"), tex.get("source"))
        uri = image.get("uri")
        if "bufferView" in image:
            _require("uri" not in image and image.get("mimeType") == "image/png", "expected embedded PNG")
            raw = bytes(self.view(image["bufferView"])[1])
        else:
            _require(isinstance(uri, str) and uri.startswith("data:image/png;base64,"), "expected inline PNG")
            raw = b64decode(uri.split(",", 1)[1], validate=True)
        texture = decode_png_bytes(raw)
        presets.check_wrap(uvs, (texture.width, texture.height), (sampler.get("wrapS", 10497), sampler.get("wrapT", 10497)))
        return texture

def _color(row, component) -> RGBA8:
    _require(all(map(math.isfinite, row)), "non-finite GLB COLOR_0 value")
    if component == 5126:
        row = tuple(round(max(0., min(1., c)) * 255) for c in row)
    elif component == 5123:
        row = tuple(c >> 8 for c in row)
    return row[0], row[1], row[2], row[3] if len(row) == 4 else 255

def _finite(text):
    value = float(text)
    _require(math.isfinite(value), "non-finite GLB JSON number")
    return value

def read_glb(source: Path | str | bytes) -> MeshData:
    if isinstance(source, (str, Path)):
        with open(source, "rb", opener=lambda p, flags: os.open(p, flags | getattr(os, "O_NONBLOCK", 0))) as src:
            _require(os.fstat(src.fileno()).st_mode & 0o170000 == 0o100000, "expected regular GLB file")
            return read_glb(src.read(presets.MAX_FILE + 1))
    data = source
    _require(20 <= len(data) <= presets.MAX_FILE, "invalid GLB size")
    magic, version, length, n, tag = struct.unpack_from("<4sIII4s", data)
    _require((magic, version, length) == (b"glTF", 2, len(data)), "invalid GLB header")
    _require(tag == b"JSON" and n % 4 == 0 and n <= presets.MAX_JSON and 20+n <= length, "invalid GLB JSON chunk")
    binary = None
    if 20 + n != length:
        _require(28 + n <= length, "short GLB chunk header")
        size, tag = struct.unpack_from("<I4s", data, 20 + n)
        _require(tag == b"BIN\0" and 28 + n + size == length, "invalid GLB BIN chunk")
        binary = memoryview(data)[28+n:]
    try:
        doc = _object(json.loads(data[20:20 + n].decode("utf-8"), parse_float=_finite, parse_constant=_finite))
    except RecursionError as exc:
        raise ValueError("GLB JSON too deeply nested") from exc
    _require(_object(doc.get("asset")).get("version") == "2.0", "expected glTF 2.0")
    mesh = _one(doc.get("meshes"), "mesh")
    prim = _one(mesh.get("primitives"), "primitive")
    nodes = doc.get("nodes", [])
    _require(isinstance(nodes, list), "invalid GLB nodes")
    owners = [i for i, n in enumerate(nodes) if "mesh" in _object(n)]
    _require(len(owners) <= 1 and not any("children" in n for n in nodes), "expected a single root mesh")
    node = nodes[owners[0]] if owners else {}
    _require(_uint(node.get("mesh", 0)) == 0, "invalid mesh reference")
    if "scenes" in doc or "scene" in doc:
        roots = _one(doc.get("scenes"), "scene").get("nodes")
        _require(_uint(doc.get("scene", 0)) == 0 and isinstance(roots, list) and owners, "invalid scene")
        root_ids = {_uint(i) for i in roots}
        _require(owners[0] in root_ids and max(root_ids) < len(nodes) and len(root_ids) == len(roots), "invalid roots")
    _require(not any(doc.get(k) for k in ("skins", "animations", "extensionsRequired")), "unsupported scene data")
    identity = {"translation": [0]*3, "scale": [1]*3, "rotation": [0, 0, 0, 1], "matrix": [1, 0, 0, 0, 0]*3 + [1]}
    _require(not {"skin", "weights", "extensions"}.intersection(node), "unsupported mesh node")
    _require(all(node.get(k, v) == v for k, v in identity.items()), "only untransformed mesh nodes")
    _require(not {"targets", "extensions"}.intersection(prim) and "weights" not in mesh, "unsupported primitive")
    _require(prim.get("mode", 4) == 4, "expected TRIANGLES")
    attrs = _object(prim.get("attributes"))
    _require("POSITION" in attrs, "missing POSITION")
    reader = _Reader(doc, binary)
    rows = {name: reader.accessor(name, attrs[name]) for name in ("POSITION", "NORMAL", "TEXCOORD_0", "COLOR_0")
            if name in attrs}
    indexed = reader.accessor("indices", prim["indices"]) if "indices" in prim else None
    pos = list(rows["POSITION"])
    bounds = _ref(doc["accessors"], attrs["POSITION"])
    for key, bound in (("min", min), ("max", max)):
        try:
            expected = struct.unpack("<3f", struct.pack("<3f", *bounds[key]))
        except (struct.error, OverflowError) as exc:
            raise ValueError("bad POSITION bounds") from exc
        _require(tuple(map(bound, zip(*pos))) == expected, "incorrect POSITION bounds")
    ids = [row[0] for row in indexed] if indexed is not None else range(len(pos))
    _require(len(ids) % 3 == 0 and max(ids) < min(len(pos), getattr(reader, "restart", len(pos))),
             "invalid GLB triangle indices")
    indices = list(zip(ids[::3], ids[1::3], ids[2::3]))
    uvs = list(rows["TEXCOORD_0"]) if "TEXCOORD_0" in rows else [(0., 0.)] * len(pos)
    colors = None
    if "COLOR_0" in rows:
        component = _ref(doc["accessors"], attrs["COLOR_0"])["componentType"]
        colors = [_color(row, component) for row in rows["COLOR_0"]]
    normals = list(rows["NORMAL"]) if "NORMAL" in rows else compute_vertex_normals(pos, indices)
    extras = _object(_object(mesh.get("extras", {})).get("dmk_mesh", {}))
    name = mesh.get("name", node.get("name", "mesh"))
    return _checked(MeshData(name, pos, normals, uvs, colors, indices, reader.texture(prim, uvs), dict(extras)))

class _Builder:
    def __init__(self):
        self.positions, self.normals, self.uvs, self.indices = [], [], [], []

    def emit(self, points, uvs, tris):
        base = len(self.positions)
        normal = unit_normal(face_cross(*(points[i] for i in tris[0])))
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
    # Binary XYZ corner labels; each face has a separate copy for its UVs and flat normal.
    corners = [(x, y, z) for x in (p0[0], p1[0]) for y in (p0[1], p1[1]) for z in (p0[2], p1[2])]
    for face in ((5, 4, 6, 7), (0, 1, 3, 2), (3, 7, 6, 2),
                 (0, 4, 5, 1), (1, 5, 7, 3), (4, 0, 2, 6)):
        b.emit([corners[i] for i in face], [(0, 1), (1, 1), (1, 0), (0, 0)], _QUAD)

def _ring(y: float, radius: float, sides: int) -> list[Vec3]:
    return [(radius * math.cos(math.tau * i / sides), y, radius * math.sin(math.tau * i / sides))
            for i in range(sides)]

def _cap(b: _Builder, ring: list[Vec3], up: bool) -> None:
    n = len(ring)
    uv = [(.5 + x, .5 + z) for x, _, z in _ring(0, .5, n)]
    # Increasing polar angle in XZ winds towards -Y. Reverse the top fan.
    fan = [(0, i + 1, (i + 1) % n + 1) for i in range(n)]
    b.emit([(0., ring[0][1], 0.), *ring], [(.5, .5), *uv], [(i, k, j) for i, j, k in fan] if up else fan)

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
    for bounds in presets.crate_boxes():
        _append_box(b, *bounds)
    return b.finish("lowpoly_crate", presets.plank_pixel)

def build_retro_totem() -> MeshData:
    b = _Builder()
    for section in ((-.90, -.62, .62, .54), (-.62, -.40, .54, .44), (-.40, -.10, .40, .38),
                    (-.10, .18, .38, .41), (.18, .42, .41, .44)):
        _append_prism(b, *section)
    for bounds in presets.totem_boxes():
        _append_box(b, *bounds)
    _append_prism(b, .42, .56, .48, .40)
    _append_prism(b, .56, .68, .40, .30)
    _append_pyramid(b, .68, .94, .30)
    return b.finish("retro_totem", presets.stone_pixel)

BUILTIN_MESHES: dict[str, Callable[[], MeshData]] = {"lowpoly_crate": build_lowpoly_crate,
                                                     "retro_totem": build_retro_totem}

def load_mesh(spec: str | Path) -> MeshData:
    if str(spec).startswith("builtin:"):
        name = str(spec).removeprefix("builtin:")
        _require(name in BUILTIN_MESHES, f"Unknown builtin mesh: {name!r}")
        return BUILTIN_MESHES[name]()
    path = Path(spec)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    readers = {".obj": load_obj, ".glb": read_glb}
    _require(path.suffix.lower() in readers, f"Unsupported mesh extension: {path.suffix!r}")
    return readers[path.suffix.lower()](path)
