"""Pure-stdlib OBJ/GLB mesh IR, procedural meshes and glTF helpers."""
from __future__ import annotations
import errno
import json
import math
import os
import re
import struct
import sys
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
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"; _U64_LIMIT = 2**53
# (struct code, byte size, integer-vs-float) for every glTF componentType we decode.
_COMPONENTS = {5120: ("b", 1, True), 5121: ("B", 1, True), 5122: ("h", 2, True),
               5123: ("H", 2, True), 5125: ("I", 4, True), 5126: ("f", 4, False)}
_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
_INT_TYPES = (5121, 5123, 5125); _FLOAT_MAX = struct.unpack("<f", b"\xff\xff\x7f\x7f")[0]
_NUM = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"); _MAX_GLB_BYTES = 256 * 1024 * 1024
_MAX_JSON_BYTES = 16 * 1024 * 1024; _MAX_PNG_IDAT = 64 * 1024 * 1024
_MAX_IDAT_CHUNKS = 4096; _MAX_DECODE = 32 * 1024 * 1024; _MAX_STRIDE = 4096; _FLAGS = getattr(os, "O_CLOEXEC", 0)
_DIR = getattr(os, "O_DIRECTORY", 0); _NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)

@dataclass
class TextureImage:
    width: int; height: int; pixels: list[list[RGB]]; name: str = "albedo"
    def __post_init__(self) -> None:
        if not _is_int(self.width) or not _is_int(self.height) or self.width <= 0 or self.height <= 0:
            raise ValueError("texture width and height must be positive")
        if (len(self.pixels) != self.height or any(len(row) != self.width for row in self.pixels)
                or any(not _is_int(c) or not 0 <= c <= 255 for row in self.pixels for px in row for c in px)):
            raise ValueError("texture pixels must be a width x height RGB grid")
    def to_png_bytes(self) -> bytes:
        return encode_png_rgb(self.pixels)
def _png_shape(data: bytes) -> None:
    """Validate PNG chunk framing and bound the IDAT stream before decoding.
    Many tiny IDAT chunks make the shared decoder's ``idat += body`` copy
    quadratic in chunk count, so bound both summed bytes and chunk count."""; pos, idat, chunks = 8, 0, 0
    while pos + 12 <= len(data):
        length = struct.unpack_from(">I", data, pos)[0]; tag = data[pos + 4:pos + 8]
        if pos + 12 + length > len(data): raise ValueError("malformed PNG chunk")
        if tag == b"IDAT":
            chunks += 1; idat += length
            if idat > _MAX_PNG_IDAT or chunks > _MAX_IDAT_CHUNKS: raise ValueError("PNG image data too large")
        pos += 12 + length
        if tag == b"IEND": break
    if idat == 0: raise ValueError("PNG has no image data")
def decode_png_bytes(data: bytes, name: str = "albedo") -> TextureImage:
    """Decode an RGB PNG into a TextureImage using the existing stdlib decoder."""
    data = bytes(data)
    if len(data) > _MAX_GLB_BYTES: raise ValueError("PNG image too large")
    if data[:8] != _PNG_MAGIC: raise ValueError("not a PNG image")
    _png_shape(data); fd, tmp = _mkstemp(dir=tempfile.gettempdir(), prefix="dmk-mesh-png-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        try:
            flat, width, height = _png_pixels(Path(tmp))
        except (zlib.error, IndexError, struct.error) as exc:
            raise ValueError(f"invalid PNG data: {exc}") from exc
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    rows = [list(flat[y * width:(y + 1) * width]) for y in range(height)]
    return TextureImage(width, height, rows, name)  # type: ignore[arg-type]
def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)
def _is_real(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)
@dataclass
class MeshData:
    name: str; positions: list[Vec3]; normals: list[Vec3]; uvs: list[Vec2]
    colors: list[RGBA8] | None = None; indices: list[tuple[int, int, int]] = field(default_factory=list)
    texture: TextureImage | None = None; extras: dict[str, Any] = field(default_factory=dict)
    triangle_count = property(lambda self: len(self.indices)); vertex_count = property(lambda self: len(self.positions))
    def bounds(self) -> tuple[Vec3, Vec3]:
        if not self.positions: raise ValueError("mesh has no positions")
        return (tuple(min(p[i] for p in self.positions) for i in range(3)),  # type: ignore[return-value]
                tuple(max(p[i] for p in self.positions) for i in range(3)))  # type: ignore[return-value]
    def validate(self) -> None:
        if not self.positions or not self.indices: raise ValueError("mesh must have positions and indices")
        n = len(self.positions)
        if len(self.normals) != n or len(self.uvs) != n: raise ValueError("normals and uvs must match positions")
        if self.colors is not None and (len(self.colors) != n or any(
                not isinstance(c, tuple) or len(c) != 4 or any(
                    not _is_int(v) or not 0 <= v <= 255 for v in c) for c in self.colors)):
            raise ValueError("colors must be RGBA8 and match positions")
        for label, rows, size in (("position", self.positions, 3), ("normal", self.normals, 3),
                                  ("uv", self.uvs, 2)):
            for row in rows:
                if (not isinstance(row, tuple) or len(row) != size or any(
                        not _is_real(v) or not math.isfinite(v) or abs(v) > _FLOAT_MAX for v in row)):
                    raise ValueError(f"invalid {label} row")
        for t in self.indices:
            if (not isinstance(t, tuple) or len(t) != 3 or any(
                    not _is_int(i) or not 0 <= i < n for i in t)):
                raise ValueError("triangle index out of range")
def compute_vertex_normals(positions: Sequence[Vec3], indices: Sequence[tuple[int, int, int]]) -> list[Vec3]:
    """Area-weighted, unit-length vertex normals with a +Y degenerate fallback."""
    acc = [[0.0] * 3 for _ in positions]
    for ia, ib, ic in indices:
        a, b, c = positions[ia], positions[ib], positions[ic]; u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        for idx in (ia, ib, ic):
            for k in range(3): acc[idx][k] += n[k]
    return [(x / mag, y / mag, z / mag) if (mag := math.sqrt(x * x + y * y + z * z)) >= 1e-12
            else (0.0, 1.0, 0.0) for x, y, z in acc]
def _contained(rel: str) -> list[str]:
    """Split rel into contained path components (rejects escapes and abs)."""
    if not rel or "\x00" in rel or "\\" in rel or os.path.isabs(rel) or (
            sys.platform == "win32" and ":" in rel):
        raise ValueError(f"path escapes directory: {rel!r}")
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts): raise ValueError(f"path escapes directory: {rel!r}")
    return parts
def _within(root_real: str, target_real: str) -> bool:
    return target_real == root_real or target_real.startswith(root_real.rstrip(os.sep) + os.sep)
def _open_contained(root: Path, rel: str) -> int:
    """Open ``rel`` under ``root`` with a directory-fd walk that can never leave
    ``root``: symlinks are followed only while their resolved target stays inside
    ``root``. Returns a regular-file fd; caller closes it."""; parts = _contained(rel)
    root_real = os.path.realpath(root); cur = os.open(root, os.O_RDONLY | _DIR | _FLAGS)
    try:
        for depth, name in enumerate(parts):
            nxt = os.open(name, os.O_RDONLY | _FLAGS | getattr(os, "O_NONBLOCK", 0), dir_fd=cur); os.close(cur)
            cur = nxt
            # Resolve the opened entry's real path and confirm it stayed inside.
            try:
                real = os.readlink(f"/proc/self/fd/{cur}")
            except OSError:
                real = None
            if real is not None and not _within(root_real, os.path.realpath(real)):
                raise ValueError(f"path escapes directory: {rel!r}")
            mode = os.fstat(cur).st_mode & 0o170000; want_dir = depth < len(parts) - 1
            if want_dir and mode != 0o040000: raise ValueError(f"not a directory: {rel!r}")
            if not want_dir and mode != 0o100000: raise ValueError(f"not a regular file: {rel!r}")
        return cur
    except OSError as exc:
        os.close(cur)
        if exc.errno in (errno.ENOENT, errno.ENOTDIR): raise FileNotFoundError(f"{rel}: {exc}") from exc
        raise ValueError(f"cannot open contained file {rel!r}: {exc}") from exc
    except BaseException:
        os.close(cur)
        raise
def _read_fd(fd: int, binary: bool, limit: int = _MAX_GLB_BYTES) -> str | bytes:
    try:
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk: break
            total += len(chunk)
            if total > limit: raise ValueError("contained file too large")
            chunks.append(chunk)
        data = b"".join(chunks)
    finally:
        os.close(fd)
    if binary: return data
    try:
        return data.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValueError(f"invalid UTF-8 in contained file: {exc}") from exc
def _tokens(text: str) -> list[tuple[str, bool]]:
    """Split on blanks; each item is (text, was_quoted)."""
    return [(a, True) if a or b == '""' else (b, False)
            for a, b in re.findall(r'"([^"]*)"|(\S+)', text)]
_MTL_NUM_OPTS = {"-s", "-o", "-t"}
_MTL_SINGLE_OPTS = {"-mm", "-bm", "-blendu", "-blendv", "-boost", "-cc", "-clamp", "-imfchan",
                    "-im", "-type", "-texres", "-d", "-e", "-ll", "-mo", "-ca", "-tr"}
def _mtl_name(rest: str) -> str:
    """Strip MTL map options. Quoted tokens are never options; -s/-o/-t take up
    to 3 numeric values, -mm/-boost 2, every other switch 1. Numbers are only
    consumed while the option still needs arguments, so a filename like
    ``3.png`` or ``-odd.png`` (when quoted) survives."""; tokens = _tokens(rest); i = 0
    while i < len(tokens) and not tokens[i][1] and tokens[i][0].lower() in (_MTL_NUM_OPTS | _MTL_SINGLE_OPTS):
        option = tokens[i][0].lower(); i += 1
        if i >= len(tokens): raise ValueError(f"map_Kd option {option!r} has no argument")
        limit = 3 if option in _MTL_NUM_OPTS else (2 if option in ("-mm", "-boost") else 1)
        numeric = option in _MTL_NUM_OPTS or option in ("-mm", "-boost"); taken = 0
        while taken < limit and i < len(tokens) and (not numeric or (
                not tokens[i][1] and _NUM.fullmatch(tokens[i][0]))):
            i += 1; taken += 1
            if not numeric: break
        if taken == 0: raise ValueError(f"map_Kd option {option!r} has a non-numeric argument")
    if i >= len(tokens): raise ValueError("map_Kd has no filename")
    return " ".join(t[0] for t in tokens[i:])
def _parse_number(text: str) -> float:
    if not _NUM.fullmatch(text): raise ValueError(f"invalid OBJ number: {text!r}")
    value = float(text)
    if not math.isfinite(value): raise ValueError("non-finite OBJ number")
    return value
def _finite3(parts: list[str]) -> Vec3:
    return (_parse_number(parts[0]), _parse_number(parts[1]), _parse_number(parts[2]))
_FACE_RE = re.compile(r"(-?\d+)(?:/(-?\d+)?)?(?:/(-?\d+))?/?")

def _face_index(token: str, count: int) -> int:
    value = int(token); idx = value if value > 0 else count + value + 1
    if idx <= 0 or idx > count: raise ValueError("OBJ face index out of range")
    return idx - 1
def _obj_color(parts: list[str]) -> RGBA8:
    channels = []
    for text in parts: c = _parse_number(text); channels.append(int(c) if c > 1 and c.is_integer() else round(c * 255))
    return (max(0, min(255, channels[0])), max(0, min(255, channels[1])), max(0, min(255, channels[2])), 255)  # type: ignore[return-value]
def load_obj(path: Path) -> MeshData:
    """Load an OBJ (plus contained MTL/PNG) into the mesh IR."""
    path = Path(path)
    if not path.is_file(): raise FileNotFoundError(str(path))
    try:
        obj_text = path.read_text(encoding="utf-8-sig")
    except UnicodeError as exc:
        raise ValueError(f"invalid UTF-8 in {path}: {exc}") from exc
    positions: list[Vec3] = []; uvs_obj: list[Vec2] = []; normals_obj: list[Vec3] = []
    colors: list[RGBA8] = []; mtllibs: list[str] = []; color_arity: int | None = None
    faces: list[list[tuple[int, int | None, int | None]]] = []
    for lineno, line in enumerate(obj_text.splitlines(), 1):
        parts = line.split("#", 1)[0].split()
        if not parts: continue
        tag = parts[0]
        try:
            if tag == "v":
                if len(parts) < 4: raise ValueError("short OBJ vertex record")
                positions.append(_finite3(parts[1:4])); arity = len(parts) - 4
                if color_arity is None:
                    color_arity = arity
                elif arity != color_arity: raise ValueError("mixed OBJ vertex colour formats")
                if arity >= 3:
                    colors.append(_obj_color(parts[4:7]))
            elif tag == "vt":
                if len(parts) < 3: raise ValueError("short OBJ texcoord record")
                u, v = _parse_number(parts[1]), _parse_number(parts[2]); uvs_obj.append((u, 1.0 - v))
            elif tag == "vn":
                if len(parts) < 4: raise ValueError("short OBJ normal record")
                normals_obj.append(_finite3(parts[1:4]))
            elif tag == "f":
                if len(parts) < 4: raise ValueError("short OBJ face record")
                face: list[tuple[int, int | None, int | None]] = []
                for token in parts[1:]:
                    match = _FACE_RE.fullmatch(token)
                    if not match: raise ValueError(f"bad OBJ face token: {token!r}")
                    vi, vti, vni = match.groups()
                    face.append((_face_index(vi, len(positions)),
                                 _face_index(vti, len(uvs_obj)) if vti else None,
                                 _face_index(vni, len(normals_obj)) if vni else None))
                faces.append(face)
            elif tag == "mtllib":
                mtllibs.extend(t[0] for t in _tokens(line.split(None, 1)[1] if len(parts) > 1 else "") if t[0])
        except (TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"{path}:{lineno}: {exc}") from exc
    if not positions or not faces: raise ValueError("OBJ has no vertices or no faces")
    has_normals = all(vn is not None for face in faces for _, _, vn in face)
    unique: dict[tuple[int, int | None, int | None], int] = {}
    out_positions: list[Vec3] = []; out_normals: list[Vec3] = []; out_uvs: list[Vec2] = []
    out_colors: list[RGBA8] = []; indices: list[tuple[int, int, int]] = []
    for face in faces:
        mapped = []
        for key in face:
            if key not in unique:
                unique[key] = len(out_positions); vi, vti, vni = key; out_positions.append(positions[vi])
                if colors:
                    out_colors.append(colors[vi])
                out_uvs.append(uvs_obj[vti] if vti is not None else (0.0, 0.0))
                out_normals.append(normals_obj[vni] if vni is not None else (0.0, 1.0, 0.0))
            mapped.append(unique[key])
        for i in range(1, len(mapped) - 1): indices.append((mapped[0], mapped[i], mapped[i + 1]))
    if not has_normals:
        out_normals = compute_vertex_normals(out_positions, indices)
    texture = None; mtl_dir = path.parent; mtl_error: Exception | None = None
    for lib in mtllibs:
        try:
            mtl_text = str(_read_fd(_open_contained(mtl_dir, lib), binary=False))
            for line in mtl_text.splitlines():
                parts = line.split("#", 1)[0].strip().split(None, 1)
                if len(parts) >= 2 and parts[0] == "map_Kd":
                    rel = _mtl_name(parts[1]); blob = bytes(_read_fd(_open_contained(mtl_dir, rel), binary=True))
                    texture = decode_png_bytes(blob, Path(rel).stem); break
        except (ValueError, OSError) as exc:
            if mtl_error is None:
                mtl_error = exc
        if texture is not None: break
    if texture is None and mtl_error is not None: raise mtl_error
    mesh = MeshData(path.stem, out_positions, out_normals, out_uvs, out_colors or None,
                    indices, texture, {"source": str(path.name)})
    mesh.validate()
    return mesh
class _Buffer:
    """Grow-on-demand little-endian byte buffer with 4-byte aligned views."""
    def __init__(self) -> None:
        self.data = bytearray(); self.views: list[dict[str, Any]] = []
    def add(self, payload: bytes) -> int:
        offset = len(self.data); self.data.extend(payload); pad = (-len(self.data)) % 4
        if pad:
            self.data.extend(b"\x00" * pad)
        self.views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(payload),
                           "byteLength": len(payload)})
        return len(self.views) - 1
def _pack_float_rows(rows: Sequence[Sequence[float]]) -> bytes:
    flat = [v for row in rows for v in row]
    try:
        return struct.pack(f"<{len(flat)}f", *flat)
    except (struct.error, OverflowError, ValueError) as exc:
        raise ValueError(f"vertex attribute not representable as float32: {exc}") from exc
def _accessor(buf: _Buffer, values: Sequence[Sequence[float]], type_: str, component: int, *,
              minmax: bool = False) -> dict[str, Any]:
    code, _size, _int = _COMPONENTS[component]
    payload = _pack_float_rows(values) if component == 5126 else struct.pack(
        f"<{len(values) * len(values[0])}I", *(int(round(v)) for row in values for v in row))
    view = buf.add(payload)
    acc: dict[str, Any] = {"bufferView": view, "componentType": component,
                           "count": len(values), "type": type_}
    if minmax:
        acc["min"] = [min(row[i] for row in values) for i in range(len(values[0]))]
        acc["max"] = [max(row[i] for row in values) for i in range(len(values[0]))]
    return acc
def _encode_glb(gltf: dict[str, Any], binary: bytes) -> bytes:
    chunk = json.dumps(gltf, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    chunk += b" " * ((-len(chunk)) % 4); binary = bytes(binary) + b"\x00" * ((-len(binary)) % 4)
    total = 12 + 8 + len(chunk) + (8 + len(binary) if binary else 0)
    out = struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(chunk), b"JSON") + chunk
    if binary:
        out += struct.pack("<I4s", len(binary), b"BIN\x00") + binary
    return out
def _mkstemp(dir: str, prefix: str) -> tuple[int, str]:
    """Exclusive-create a temp file with 0644 permissions (umask-respecting)."""
    return tempfile.mkstemp(prefix=prefix, dir=dir)
def write_glb(mesh: MeshData, path: Path | None = None) -> bytes:
    """Serialize a mesh to a single-primitive GLB with embedded PNG."""
    mesh.validate()
    buf = _Buffer(); pos = _accessor(buf, mesh.positions, "VEC3", 5126, minmax=True)
    nrm = _accessor(buf, mesh.normals, "VEC3", 5126); uv = _accessor(buf, mesh.uvs, "VEC2", 5126)
    accessors: list[dict[str, Any]] = [pos, nrm, uv]
    attrs: dict[str, Any] = {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}
    if mesh.colors is not None:
        payload = struct.pack(f"<{4 * mesh.vertex_count}B", *(c for rgba in mesh.colors for c in rgba))
        accessors.append({"bufferView": buf.add(payload), "componentType": 5121,
                          "count": mesh.vertex_count, "type": "VEC4", "normalized": True})
        attrs["COLOR_0"] = len(accessors) - 1
    component = 5123 if mesh.vertex_count <= 65535 else 5125; code = _COMPONENTS[component][0]
    flat = [i for tri in mesh.indices for i in tri]
    try:
        idx_payload = struct.pack(f"<{len(flat)}{code}", *flat)
    except struct.error as exc:
        raise ValueError(f"indices not representable: {exc}") from exc
    idx_view = buf.add(idx_payload)
    accessors.append({"bufferView": idx_view, "componentType": component,
                      "count": len(flat), "type": "SCALAR"})
    prim: dict[str, Any] = {"attributes": attrs, "indices": len(accessors) - 1}
    gltf: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "dmk-mesh-forge"},
        "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": mesh.name}],
        "meshes": [{"name": mesh.name, "primitives": [prim],
                    "extras": {"dmk_mesh": dict(mesh.extras)}}],
        "buffers": [{"byteLength": 0}],
        "bufferViews": buf.views, "accessors": accessors,
    }
    if mesh.texture is not None:
        image_view = buf.add(mesh.texture.to_png_bytes())
        gltf.update(
            images=[{"bufferView": image_view, "mimeType": "image/png"}],
            samplers=[{"magFilter": 9728, "minFilter": 9728, "wrapS": 10497, "wrapT": 10497}],
            textures=[{"sampler": 0, "source": 0}],
            materials=[{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                                                 "metallicFactor": 0.0, "roughnessFactor": 1.0}}],
        )
        prim["material"] = 0
    gltf["buffers"][0]["byteLength"] = len(buf.data); out = _encode_glb(gltf, bytes(buf.data))
    if path is not None:
        path = Path(path); fd, tmp_name = _mkstemp(dir=str(path.parent), prefix=f".{path.name}.tmp.")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(out)
            os.replace(tmp_name, path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    return out
def _gltf_int(value: Any, label: str) -> int:
    """Coerce a glTF JSON number to a bounded non-negative int, else ValueError."""
    if isinstance(value, bool) or not isinstance(value, (int, float)): raise ValueError(f"invalid GLB {label}: {value!r}")
    if isinstance(value, float) and (not math.isfinite(value) or not value.is_integer()):
        raise ValueError(f"invalid GLB {label}: {value!r}")
    out = int(value)
    if out < 0 or out > _U64_LIMIT: raise ValueError(f"invalid GLB {label}: {value!r}")
    return out
def _gltf_ref(container: Any, index: Any, label: str) -> dict[str, Any]:
    """Look up a glTF object by non-negative index; raise ValueError on any miss."""
    idx = _gltf_int(index, f"{label} index")
    if not isinstance(container, list) or idx >= len(container) or not isinstance(container[idx], dict):
        raise ValueError(f"GLB {label} index out of range: {idx}")
    return container[idx]
def _gltf_obj(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict): raise ValueError(f"GLB {label} must be an object")
    return value
def _gltf_list(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list): raise ValueError(f"GLB {label} must be an array")
    return value
# Required component type / shape per semantic accessor. glTF 2.0 core is strict
# about POSITION/NORMAL/TEXCOORD_0 (FLOAT only); COLOR_0 and indices allow the
# integer widths the spec lists.
def _valid_attr(key: str, ctype: Any, value: Any) -> bool:
    if key == "COLOR_0": return ctype in (5121, 5123, 5126) and value in ("VEC3", "VEC4")
    return ctype == 5126 and value == {"POSITION": "VEC3", "NORMAL": "VEC3",
                                       "TEXCOORD_0": "VEC2"}.get(key)
class _AccessorReader:
    """Strict lazy accessor decoder with one-buffer, bounds and work budgets."""
    def __init__(self, gltf: dict[str, Any], binary: bytes) -> None:
        self.views = _gltf_list(gltf.get("bufferViews", []), "bufferViews")
        self.accessors = _gltf_list(gltf.get("accessors", []), "accessors")
        self.binary, self.cache, self.work = binary, {}, 0; buffers = _gltf_list(gltf.get("buffers", []), "buffers")
        if len(buffers) != 1 or not isinstance(buffers[0], dict) or buffers[0].get("uri") is not None:
            raise ValueError("GLB must declare exactly one embedded buffer")
        declared = _gltf_int(buffers[0].get("byteLength"), "buffer byteLength")
        if declared > len(binary) or len(binary) - declared > 3:
            raise ValueError("GLB buffer byteLength does not match BIN chunk")
        self.limit = declared
    def resolve(self, index: Any, label: str, kind: str) -> tuple[int, dict[str, Any], int, int]:
        """Validate component type, accessor type, count and usage for a reference."""
        acc = _gltf_ref(self.accessors, index, label)
        if "sparse" in acc: raise ValueError("GLB sparse accessors are not supported")
        ncomp = _NCOMP.get(acc.get("type")) if isinstance(acc.get("type"), str) else None
        comp = acc.get("componentType")
        if ncomp is None or not _is_int(comp) or comp not in _COMPONENTS or "bufferView" not in acc:
            raise ValueError(f"unsupported GLB {label} accessor")
        if _gltf_int(acc.get("count"), "accessor count") < 1: raise ValueError("GLB accessor count must be positive")
        if kind == "index" and (acc["type"] != "SCALAR" or comp not in _INT_TYPES):
            raise ValueError(f"GLB {label} must be an unsigned integer SCALAR accessor")
        if kind in ("attr", "color") and not _valid_attr(label, comp, acc["type"]):
            raise ValueError(f"GLB {label} has wrong accessor type or component type")
        if "normalized" in acc and not isinstance(acc["normalized"], bool):
            raise ValueError("GLB accessor normalized must be a boolean")
        return _gltf_int(index, label), acc, ncomp, comp
    def read(self, index: Any, label: str, kind: str) -> list[tuple[float, ...]]:
        key, acc, ncomp, comp = self.resolve(index, label, kind)
        if key in self.cache: return self.cache[key]
        view = _gltf_ref(self.views, acc.get("bufferView"), f"{label} bufferView")
        if view.get("buffer", 0) != 0: raise ValueError("GLB bufferView references unknown buffer")
        code, size, _int = _COMPONENTS[comp]; width, count = ncomp * size, _gltf_int(acc.get("count"), "count")
        stride = _gltf_int(view.get("byteStride", width), "byteStride")
        if stride < width or stride > _MAX_STRIDE or (count > 1 and stride % size):
            raise ValueError("GLB byteStride is invalid for the accessor element size")
        v_off, v_len = _gltf_int(view.get("byteOffset", 0), "byteOffset"), _gltf_int(view.get("byteLength", 0), "byteLength")
        a_off = _gltf_int(acc.get("byteOffset", 0), "accessor byteOffset")
        if v_off + v_len > self.limit: raise ValueError("GLB bufferView out of bounds")
        if a_off % size: raise ValueError("GLB accessor byteOffset is not component-aligned")
        start, last = v_off + a_off, v_off + a_off + (count - 1) * stride + width
        if last > v_off + v_len: raise ValueError("GLB accessor out of bounds")
        if self.work + count * width > _MAX_DECODE: raise ValueError("GLB accessor decode budget exceeded")
        self.work += count * width
        try:
            rows = [struct.unpack_from(f"<{ncomp}{code}", self.binary, start + i * stride) for i in range(count)]
        except struct.error as exc:
            raise ValueError(f"GLB accessor decode failed: {exc}") from exc
        self.cache[key] = rows
        return rows
    def image(self, image: dict[str, Any]) -> bytes:
        if "bufferView" in image:
            view = _gltf_ref(self.views, image["bufferView"], "image bufferView")
            off, length = _gltf_int(view.get("byteOffset", 0), "byteOffset"), _gltf_int(view.get("byteLength", 0), "byteLength")
            if view.get("buffer", 0) != 0 or off + length > self.limit: raise ValueError("GLB image bufferView out of bounds")
            return self.binary[off:off + length]
        uri = image.get("uri")
        if isinstance(uri, str) and uri.startswith("data:image/png;base64,"):
            try:
                return b64decode(uri.split(",", 1)[1], validate=True)
            except (ValueError, TypeError) as exc:
                raise ValueError(f"invalid embedded GLB image: {exc}") from exc
        raise ValueError("external GLB image URI is not supported")
def _color_channels(rows: list[tuple[float, ...]], comp: int) -> list[RGBA8]:
    """Convert COLOR_0 rows per the ticket: U8 direct, U16 >> 8, FLOAT clamped."""
    out: list[RGBA8] = []
    for row in rows:
        if comp == 5121:
            ch = [int(v) for v in row]
        elif comp == 5123:
            ch = [int(v) >> 8 for v in row]
        else:
            ch = [max(0, min(255, round(float(v) * 255))) for v in row]
            if any(not math.isfinite(v) for v in row): raise ValueError("non-finite GLB COLOR_0 value")
        out.append(tuple((ch + [255])[:4]))  # type: ignore[arg-type]
    return out
def read_glb(source: Path | bytes) -> MeshData:
    """Parse the strict single-mesh/primitive GLB subset into the mesh IR."""
    data = Path(source).read_bytes() if isinstance(source, Path) else bytes(source)
    if len(data) > _MAX_GLB_BYTES: raise ValueError("GLB too large")
    if len(data) < 12 or data[:4] != b"glTF": raise ValueError("bad GLB magic")
    version, declared = struct.unpack_from("<II", data, 4)
    if version != 2 or declared != len(data): raise ValueError("bad GLB version or length")
    pos, chunks = 12, []
    while pos < len(data):
        if pos + 8 > len(data): raise ValueError("trailing bytes in GLB")
        length, tag = struct.unpack_from("<I4s", data, pos)
        if pos + 8 + length > len(data): raise ValueError("truncated GLB chunk")
        chunks.append((tag, data[pos + 8:pos + 8 + length])); pos += 8 + length
    if len(chunks) not in (1, 2) or chunks[0][0] != b"JSON" or (len(chunks) == 2 and chunks[1][0] != b"BIN\x00"):
        raise ValueError("GLB must be exactly JSON then optional BIN chunk")
    if len(chunks[0][1]) > _MAX_JSON_BYTES: raise ValueError("GLB JSON chunk too large")
    try:
        gltf = json.loads(chunks[0][1].decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError(f"invalid GLB JSON chunk: {exc}") from exc
    gltf = _gltf_obj(gltf, "root"); binary = chunks[1][1] if len(chunks) == 2 else b""; meshes = gltf.get("meshes")
    prims = meshes[0].get("primitives") if isinstance(meshes, list) and len(meshes) == 1 and isinstance(
        meshes[0], dict) else None
    if not isinstance(prims, list) or len(prims) != 1 or not isinstance(prims[0], dict):
        raise ValueError("GLB must contain exactly one mesh and one primitive")
    nodes = _gltf_list(gltf.get("nodes", []), "nodes")
    if any(not isinstance(n, dict) for n in nodes) or sum(1 for n in nodes if "mesh" in n) > 1:
        raise ValueError("GLB must contain at most one mesh node")
    prim = prims[0]
    if prim.get("mode", 4) != 4: raise ValueError("GLB primitive mode must be TRIANGLES")
    attrs = prim.get("attributes")
    if not isinstance(attrs, dict) or "POSITION" not in attrs or any(
            not isinstance(k, str) or not _is_int(v) or v < 0 for k, v in attrs.items()):
        raise ValueError("GLB primitive needs a string-keyed POSITION attribute")
    reader = _AccessorReader(gltf, binary)
    positions = [(float(r[0]), float(r[1]), float(r[2]))
                 for r in reader.read(attrs["POSITION"], "POSITION", "attr")]
    if any(not all(math.isfinite(c) and abs(c) <= _FLOAT_MAX for c in p) for p in positions):
        raise ValueError("GLB POSITION has a non-finite or out-of-range value")
    def optional(key: str, kind: str) -> list[tuple[float, ...]] | None:
        if key not in attrs: return None
        found = reader.read(attrs[key], key, kind)
        if len(found) != len(positions): raise ValueError(f"GLB {key} count does not match POSITION")
        if any(not all(math.isfinite(v) and abs(v) <= _FLOAT_MAX for v in r) for r in found):
            raise ValueError(f"GLB {key} has a non-finite value")
        return found
    nvals, uvals = optional("NORMAL", "attr"), optional("TEXCOORD_0", "attr"); colors = None
    if "COLOR_0" in attrs:
        crows = reader.read(attrs["COLOR_0"], "COLOR_0", "color")
        _, _, _, comp = reader.resolve(attrs["COLOR_0"], "COLOR_0", "color")
        if len(crows) != len(positions): raise ValueError("GLB COLOR_0 count does not match POSITION")
        colors = _color_channels(crows, comp)
    if "indices" in prim:
        irows = reader.read(prim["indices"], "indices", "index")
        if len(irows) % 3: raise ValueError("GLB index count must be a multiple of 3")
        indices = [(int(irows[i][0]), int(irows[i + 1][0]), int(irows[i + 2][0]))
                   for i in range(0, len(irows), 3)]
        if any(not 0 <= i < len(positions) for tri in indices for i in tri): raise ValueError("GLB index out of range")
    else:
        indices = [(i, i + 1, i + 2) for i in range(0, len(positions) - 2, 3)]
    normals = [tuple(map(float, r)) for r in nvals] if nvals is not None else compute_vertex_normals(positions, indices)
    uvs = [tuple(map(float, r)) for r in uvals] if uvals is not None else [(0.0, 0.0)] * len(positions); texture = None
    if prim.get("material") is not None:
        material = _gltf_ref(gltf.get("materials", []), prim["material"], "material")
        pbr = material.get("pbrMetallicRoughness")
        base = pbr.get("baseColorTexture") if isinstance(pbr, dict) else None
        if base is not None:
            tex = _gltf_ref(gltf.get("textures", []), _gltf_obj(base, "baseColorTexture").get("index"), "texture")
            texture = decode_png_bytes(reader.image(_gltf_ref(gltf.get("images", []), tex.get("source"), "image")))
    name = meshes[0].get("name")  # type: ignore[index]
    if not isinstance(name, str):
        name = nodes[0].get("name") if nodes and isinstance(nodes[0].get("name"), str) else "mesh"
    extras = meshes[0].get("extras") or {}  # type: ignore[index]
    if not isinstance(extras, dict) or not isinstance(extras.get("dmk_mesh", {}), dict):
        raise ValueError("GLB mesh extras must be objects")
    mesh = MeshData(name, positions, normals, uvs, colors, indices, texture,
                    dict(extras.get("dmk_mesh", {})))  # type: ignore[arg-type]
    mesh.validate()
    return mesh
class _Builder:
    def __init__(self) -> None:
        self.positions: list[Vec3] = []; self.normals: list[Vec3] = []
        self.uvs: list[Vec2] = []; self.indices: list[tuple[int, int, int]] = []
    def emit(self, verts: list[tuple[Vec3, Vec3, Vec2]], tris: list[tuple[int, int, int]]) -> None:
        base = len(self.positions)
        for p, n, uv in verts: self.positions.append(p); self.normals.append(n); self.uvs.append(uv)
        self.indices.extend((base + a, base + b, base + c) for a, b, c in tris)
def _append_box(b: _Builder, p0: Vec3, p1: Vec3) -> None:
    """Append six outward CCW quads (24 vertices, 12 triangles)."""
    x0, y0, z0 = p0; x1, y1, z1 = p1
    faces = (
        ((1, 0, 0), [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)]),
        ((-1, 0, 0), [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)]),
        ((0, 1, 0), [(x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)]),
        ((0, -1, 0), [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]),
        ((0, 0, 1), [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]),
        ((0, 0, -1), [(x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)]),
    )
    uv = ((0, 1), (1, 1), (1, 0), (0, 0))
    for normal, quad in faces: b.emit([(p, normal, t) for p, t in zip(quad, uv)], [(0, 1, 2), (0, 2, 3)])
def _ring(y: float, r: float, sides: int) -> list[Vec3]:
    return [(r * math.cos(2 * math.pi * i / sides), y, r * math.sin(2 * math.pi * i / sides))
            for i in range(sides)]
def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def _unit(v: Vec3) -> Vec3:
    mag = math.sqrt(sum(c * c for c in v)) or 1.0
    return tuple(c / mag for c in v)  # type: ignore[return-value]
def _cap(b: _Builder, ring: list[Vec3], y: float, up: bool) -> None:
    """Fan a flat cap around (0, y, 0); winding gives +Y normals when up."""
    sides = len(ring)
    normal: Vec3 = (0.0, 1.0, 0.0) if up else (0.0, -1.0, 0.0); verts = [((0.0, y, 0.0), normal, (0.5, 0.5))]
    for i, p in enumerate(ring):
        a = 2 * math.pi * i / sides; verts.append((p, normal, (0.5 + 0.5 * math.cos(a), 0.5 + 0.5 * math.sin(a))))
    tris = [(0, i + 1, (i + 1) % sides + 1) for i in range(sides)]
    if up:
        tris = [(a, c, bb) for a, bb, c in tris]
    b.emit(verts, tris)
def _append_prism(b: _Builder, y0: float, y1: float, r0: float, r1: float, sides: int = 8) -> None:
    """Closed outward CCW tapered frustum: side quads plus fan caps."""
    bottom, top = _ring(y0, r0, sides), _ring(y1, r1, sides)
    for i in range(sides):
        j = (i + 1) % sides; u0, u1 = i / sides, (i + 1) / sides; a, bb, c, d = bottom[i], top[i], top[j], bottom[j]
        normal = _unit(_cross(tuple(bb[k] - a[k] for k in range(3)),  # type: ignore[arg-type]
                              tuple(c[k] - a[k] for k in range(3))))  # type: ignore[arg-type]
        b.emit([(a, normal, (u0, 1)), (bb, normal, (u0, 0)), (c, normal, (u1, 0)), (d, normal, (u1, 1))],
               [(0, 1, 2), (0, 2, 3)])
    _cap(b, top, y1, True); _cap(b, bottom, y0, False)
def _append_pyramid(b: _Builder, y0: float, y1: float, r0: float, sides: int = 8) -> None:
    """Closed pyramid: outward CCW side triangles plus a downward base fan."""
    ring = _ring(y0, r0, sides)
    apex = (0.0, y1, 0.0)
    for i in range(sides):
        a, bb = ring[i], ring[(i + 1) % sides]
        n = _unit(_cross(tuple(apex[k] - a[k] for k in range(3)),  # type: ignore[arg-type]
                         tuple(bb[k] - a[k] for k in range(3))))  # type: ignore[arg-type]
        b.emit([(a, n, (0, 1)), (apex, n, (0.5, 0)), (bb, n, (1, 1))], [(0, 1, 2)])
    _cap(b, ring, y0, False)
def _finalize(b: _Builder, name: str, texture: TextureImage) -> MeshData:
    mesh = MeshData(name, b.positions, b.normals, b.uvs, None, b.indices, texture); mesh.validate()
    return mesh
def _plank_texture() -> TextureImage:
    pixels: list[list[RGB]] = []
    for y in range(64):
        row: list[RGB] = []
        for x in range(64):
            border = x < 6 or x >= 58 or y < 6 or y >= 58
            if border:
                rivet = (x - 3) ** 2 + (y - 3) ** 2 <= 5 or (x - 60) ** 2 + (y - 3) ** 2 <= 5 or \
                        (x - 3) ** 2 + (y - 60) ** 2 <= 5 or (x - 60) ** 2 + (y - 60) ** 2 <= 5
                row.append((188, 184, 170) if rivet else (44, 42, 40)); continue
            if (y - 6) % 16 in (0, 1):
                row.append((28, 20, 12)); continue
            grain = int(11 * math.sin(y * 0.31 + x * 0.09) + 6 * math.sin(y * 0.93 + x * 0.21))
            fleck = int(4 * math.sin(x * 1.7 + y * 0.53))
            base = (126 + grain + fleck, 88 + grain // 2 + fleck // 2, 48 + grain // 3 + fleck // 3)
            row.append(tuple(max(0, min(255, c)) for c in base))  # type: ignore[arg-type]
        pixels.append(row)
    return TextureImage(64, 64, pixels)
def _totem_texture() -> TextureImage:
    pixels: list[list[RGB]] = []
    for y in range(64):
        row: list[RGB] = []
        for x in range(64):
            strata = int(9 * math.sin(y * 0.42 + 2 * math.sin(x * 0.07)))
            grit = int(7 * math.sin(x * 0.87 + y * 0.31) + 4 * math.cos(x * 1.63 - y * 0.77))
            stone: tuple[int, int, int] = (94 + strata + grit, 106 + strata + grit // 2,
                                           118 + strata + grit // 3)
            if y % 21 in (0, 1, 2):
                stone = (178, 146, 72)
            if abs(abs(x - 32) - abs(y - 32)) <= 2 and 18 < y < 46:
                stone = (52, 168, 158)
            if 12 <= y <= 19 and x in (17, 18, 19, 44, 45, 46):
                stone = (244, 168, 60)
            row.append(tuple(max(0, min(255, c)) for c in stone))  # type: ignore[arg-type]
        pixels.append(row)
    return TextureImage(64, 64, pixels)
def build_lowpoly_crate() -> MeshData:
    """Deterministic 204-triangle wooden crate with a 64x64 plank texture."""
    b = _Builder()
    _append_box(b, (-0.44, -0.44, -0.44), (0.44, 0.44, 0.44))
    for sx in (-1, 1):
        for sz in (-1, 1): x, z = 0.46 * sx, 0.46 * sz; _append_box(b, (x - 0.07, -0.5, z - 0.07), (x + 0.07, 0.5, z + 0.07))
    for y in (-0.46, 0.40):
        for axis in (0, 1):
            for sign in (-1, 1):
                if axis == 0:
                    _append_box(b, (sign * 0.46 - 0.07, y, -0.5), (sign * 0.46 + 0.07, y + 0.10, 0.5))
                else:
                    _append_box(b, (-0.5, y, sign * 0.46 - 0.07), (0.5, y + 0.10, sign * 0.46 + 0.07))
    for sign in (-1, 1):
        _append_box(b, (-0.5, -0.05, sign * 0.46 - 0.06), (0.5, 0.09, sign * 0.46 + 0.06))
        _append_box(b, (sign * 0.46 - 0.06, -0.05, -0.5), (sign * 0.46 + 0.06, 0.09, 0.5))
    return _finalize(b, "lowpoly_crate", _plank_texture())
def build_retro_totem() -> MeshData:
    """Deterministic 372-triangle carved totem with a 64x64 stone texture."""
    b = _Builder()
    _append_prism(b, -0.90, -0.62, 0.62, 0.54); _append_prism(b, -0.62, -0.40, 0.54, 0.44)
    for y0, y1, r0, r1 in ((-0.40, -0.10, 0.40, 0.38), (-0.10, 0.18, 0.38, 0.41),
                           (0.18, 0.42, 0.41, 0.44)):
        _append_prism(b, y0, y1, r0, r1)
    for side in (-1, 1):
        for i, y in enumerate((-0.20, 0.04, 0.28)):
            x = side * (0.42 + 0.035 * i)
            _append_box(b, (min(x, x + side * 0.30), y, -0.13), (max(x, x + side * 0.30), y + 0.15, 0.13))
    for p0, p1 in (
        ((-0.32, 0.36, 0.40), (0.32, 0.43, 0.50)),
        ((-0.09, 0.12, 0.40), (0.09, 0.31, 0.52)),
        ((-0.25, 0.24, 0.50), (-0.09, 0.33, 0.55)),
        ((0.09, 0.24, 0.50), (0.25, 0.33, 0.55)),
        ((-0.23, -0.05, 0.42), (0.23, 0.08, 0.52)),
    ):
        _append_box(b, p0, p1)
    _append_prism(b, 0.42, 0.56, 0.48, 0.40); _append_prism(b, 0.56, 0.68, 0.40, 0.30)
    _append_pyramid(b, 0.68, 0.94, 0.30)
    return _finalize(b, "retro_totem", _totem_texture())
BUILTIN_MESHES: dict[str, Callable[[], MeshData]] = {
    "lowpoly_crate": build_lowpoly_crate,
    "retro_totem": build_retro_totem,
}

def load_mesh(spec: str | Path) -> MeshData:
    """Resolve a ``builtin:<name>`` spec or load an OBJ/GLB file."""
    text = str(spec)
    if text.startswith("builtin:"):
        name = text.split(":", 1)[1]
        if name not in BUILTIN_MESHES: raise ValueError(f"Unknown builtin mesh: {name!r}")
        return BUILTIN_MESHES[name]()
    path = Path(spec)
    if not path.exists(): raise FileNotFoundError(str(path))
    suffix = path.suffix.lower()
    if suffix == ".obj": return load_obj(path)
    if suffix == ".glb": return read_glb(path)
    raise ValueError(f"Unsupported mesh extension: {suffix!r}")
