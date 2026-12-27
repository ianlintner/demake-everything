"""Pure-stdlib OBJ/GLB mesh IR, procedural meshes and glTF helpers."""
from __future__ import annotations
import base64
import json
import math
import os
import re
import struct
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from dmk.art.render import encode_png_rgb
from dmk.rules.profiles import _png_pixels
from .presets import RGB, RGBA8, Vec2, Vec3
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_COMPONENT_TYPE = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}
_NUM_COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
@dataclass
class TextureImage:
    width: int
    height: int
    pixels: list[list[RGB]]
    name: str = "albedo"
    def __post_init__(self) -> None:
        if min(self.width, self.height) <= 0:
            raise ValueError("texture width and height must be positive")
        if (len(self.pixels) != self.height or any(
            len(row) != self.width for row in self.pixels
        ) or any(len(px) != 3 for row in self.pixels for px in row)):
            raise ValueError("texture pixels must be a width x height RGB grid")
    def to_png_bytes(self) -> bytes:
        return encode_png_rgb(self.pixels)
def decode_png_bytes(data: bytes, name: str = "albedo") -> TextureImage:
    """Decode an RGB PNG into a TextureImage using the existing stdlib decoder."""
    if bytes(data[:8]) != _PNG_MAGIC:
        raise ValueError("not a PNG image")
    with tempfile.TemporaryDirectory(prefix="dmk-mesh-png-") as tmp:
        path = Path(tmp) / "texture.png"
        path.write_bytes(data)
        flat, width, height = _png_pixels(path)
    rows = [list(flat[y * width:(y + 1) * width]) for y in range(height)]
    return TextureImage(width, height, rows, name)  # type: ignore[arg-type]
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
    @property
    def triangle_count(self) -> int: return len(self.indices)
    @property
    def vertex_count(self) -> int: return len(self.positions)
    def bounds(self) -> tuple[Vec3, Vec3]:
        if not self.positions:
            raise ValueError("mesh has no positions")
        return (tuple(min(p[i] for p in self.positions) for i in range(3)),  # type: ignore[return-value]
                tuple(max(p[i] for p in self.positions) for i in range(3)))  # type: ignore[return-value]
    def validate(self) -> None:
        if not self.positions or not self.indices:
            raise ValueError("mesh must have positions and indices")
        n = len(self.positions)
        if len(self.normals) != n or len(self.uvs) != n:
            raise ValueError("normals and uvs must match positions")
        if self.colors is not None and (len(self.colors) != n or any(
            len(c) != 4 or any(not 0 <= v <= 255 for v in c) for c in self.colors)):
            raise ValueError("colors must be RGBA8 and match positions")
        if any(not math.isfinite(v) for a in (self.positions, self.normals,
               self.uvs) for p in a for v in p):
            raise ValueError("non-finite vertex attribute")
        if any(len(t) != 3 or any(not isinstance(i, int) or not 0 <= i < n
               for i in t) for t in self.indices):
            raise ValueError("triangle index out of range")
def compute_vertex_normals(
    positions: Sequence[Vec3], indices: Sequence[tuple[int, int, int]]
) -> list[Vec3]:
    """Area-weighted, unit-length vertex normals with a +Y degenerate fallback."""
    acc = [[0.0] * 3 for _ in positions]
    for ia, ib, ic in indices:
        a, b, c = positions[ia], positions[ib], positions[ic]
        u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
             u[0] * v[1] - u[1] * v[0])
        for idx in (ia, ib, ic):
            for k in range(3): acc[idx][k] += n[k]
    return [(x / mag, y / mag, z / mag) if (mag := math.sqrt(
        x * x + y * y + z * z)) >= 1e-12 else (0.0, 1.0, 0.0)
        for x, y, z in acc]
def _contained(base: Path, rel: str) -> Path:
    """Resolve rel under base, rejecting escapes, absolute paths and symlinks."""
    if not rel or Path(rel).is_absolute(): raise ValueError(f"path escapes directory: {rel!r}")
    root = base.resolve()
    raw = root / rel
    if any(c.is_symlink() for c in (raw,) + tuple(raw.parents) if c != root): raise ValueError(f"symlink escapes directory: {rel!r}")
    target = raw.resolve()
    if target != root and root not in target.parents: raise ValueError(f"path escapes directory: {rel!r}")
    return target
def _text(path: Path) -> str:
    """Read UTF-8 text, reporting decoding failures as ValueError."""
    try: return path.read_text(encoding="utf-8-sig")
    except UnicodeError as exc: raise ValueError(f"invalid UTF-8 in {path}: {exc}") from exc
_MTL_ARITY = {"-s": 3, "-o": 3, "-t": 3, "-b": 3, "-mm": 2, "-bm": 1, "-blendu": 1, "-blendv": 1, "-cc": 1, "-co": 1, "-clamp": 1}
def _mtl_name(rest: str) -> str:
    """Strip known MTL options, honour quotes and keep filenames with spaces."""
    tokens = [a or b for a, b in re.findall(r'"([^"]*)"|(\S+)', rest) if a or b]
    i = 0
    while i < len(tokens) and tokens[i].startswith("-"):
        if tokens[i] not in _MTL_ARITY: raise ValueError(f"unknown MTL option: {tokens[i]!r}")
        i += _MTL_ARITY[tokens[i]] + 1
    if i >= len(tokens): raise ValueError("map_Kd has no filename")
    return " ".join(tokens[i:])
_FACE_RE = re.compile(r"(-?\d+)(?:/(-?\d*))?(?:/(-?\d*))?/?")
def _face_index(token: str, count: int) -> int:
    value = int(token)
    idx = value if value > 0 else count + value + 1
    if idx <= 0 or idx > count:
        raise ValueError("OBJ face index out of range")
    return idx - 1
def load_obj(path: Path) -> MeshData:
    """Load an OBJ (plus contained MTL/PNG) into the mesh IR."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    positions: list[Vec3] = []
    uvs_obj: list[Vec2] = []
    normals_obj: list[Vec3] = []
    colors: list[RGBA8] = []
    faces: list[list[tuple[int, int | None, int | None]]] = []
    mtllibs: list[str] = []
    color_arity: int | None = None
    for lineno, line in enumerate(_text(path).splitlines(), 1):
        parts = line.split("#", 1)[0].split()
        if not parts:
            continue
        tag = parts[0]
        try:
            if tag == "v" and len(parts) >= 4:
                positions.append(tuple(float(x) for x in parts[1:4]))  # type: ignore[arg-type]
                arity = len(parts) - 4
                if color_arity is None:
                    color_arity = arity
                elif arity != color_arity:
                    raise ValueError("mixed OBJ vertex colour formats")
                if arity >= 3:
                    channels = [float(x) for x in parts[4:7]]
                    if any(not math.isfinite(c) for c in channels):
                        raise ValueError("non-finite OBJ vertex colour")
                    rgb = tuple((int(c) if c > 1 else round(c * 255)) for c in channels)
                    colors.append((*rgb, 255))  # type: ignore[arg-type]
            elif tag == "vt" and len(parts) >= 3:
                uvs_obj.append((float(parts[1]), 1.0 - float(parts[2])))
            elif tag == "vn" and len(parts) >= 4:
                normals_obj.append(tuple(float(x) for x in parts[1:4]))  # type: ignore[arg-type]
            elif tag == "f" and len(parts) >= 4:
                face: list[tuple[int, int | None, int | None]] = []
                for token in parts[1:]:
                    match = _FACE_RE.fullmatch(token)
                    if not match:
                        raise ValueError(f"bad OBJ face token: {token!r}")
                    vi, vti, vni = match.groups()
                    face.append((
                        _face_index(vi, len(positions)),
                        _face_index(vti, len(uvs_obj)) if vti else None,
                        _face_index(vni, len(normals_obj)) if vni else None,
                    ))
                faces.append(face)
            elif tag == "mtllib": mtllibs.extend(parts[1:])
        except (TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"{path}:{lineno}: {exc}") from exc
    if not positions or not faces:
        raise ValueError("OBJ has no vertices or no faces")
    has_normals = all(vn is not None for face in faces for _, _, vn in face)
    unique: dict[tuple[int, int | None, int | None], int] = {}
    out_positions: list[Vec3] = []
    out_normals: list[Vec3] = []
    out_uvs: list[Vec2] = []
    out_colors: list[RGBA8] = []
    indices: list[tuple[int, int, int]] = []
    for face in faces:
        mapped = []
        for key in face:
            if key not in unique:
                unique[key] = len(out_positions)
                vi, vti, vni = key
                out_positions.append(positions[vi])
                if colors:
                    out_colors.append(colors[vi])
                out_uvs.append(uvs_obj[vti] if vti is not None else (0.0, 0.0))
                out_normals.append(normals_obj[vni] if vni is not None else (0.0, 1.0, 0.0))
            mapped.append(unique[key])
        for i in range(1, len(mapped) - 1):
            indices.append((mapped[0], mapped[i], mapped[i + 1]))
    if not has_normals:
        out_normals = compute_vertex_normals(out_positions, indices)
    texture = None
    for lib in mtllibs:
        mtl_path = _contained(path.parent, lib)
        if not mtl_path.is_file():
            if len(mtllibs) == 1: raise FileNotFoundError(str(mtl_path))
            continue
        for line in _text(mtl_path).splitlines():
            parts = line.split("#", 1)[0].strip().split(None, 1)
            if len(parts) >= 2 and parts[0] == "map_Kd":
                image_path = _contained(mtl_path.parent, _mtl_name(parts[1]))
                if not image_path.is_file(): raise FileNotFoundError(str(image_path))
                texture = decode_png_bytes(image_path.read_bytes(), image_path.stem)
                break
        if texture is not None: break
    mesh = MeshData(
        path.stem, out_positions, out_normals, out_uvs,
        out_colors or None, indices, texture, {"source": str(path.name)},
    )
    mesh.validate()
    return mesh
class _Buffer:
    def __init__(self) -> None:
        self.data = bytearray()
        self.views: list[dict[str, Any]] = []
    def add(self, payload: bytes) -> int:
        offset = len(self.data)
        self.data.extend(payload)
        while len(self.data) % 4:
            self.data.append(0)
        self.views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(payload)})
        return len(self.views) - 1
def _accessor(buf: _Buffer, values: Sequence[Sequence[float]], type_: str,
              component: int, *, minmax: bool = False) -> dict[str, Any]:
    code = _COMPONENT_TYPE[component]
    flat = [v for row in values for v in row]
    payload = struct.pack(f"<{len(flat)}{code}", *flat)
    view = buf.add(payload)
    acc: dict[str, Any] = {
        "bufferView": view, "componentType": component,
        "count": len(values), "type": type_,
    }
    if minmax:
        acc["min"] = [min(row[i] for row in values) for i in range(len(values[0]))]
        acc["max"] = [max(row[i] for row in values) for i in range(len(values[0]))]
    return acc
def write_glb(mesh: MeshData, path: Path | None = None) -> bytes:
    """Serialize a mesh to a single-primitive GLB with embedded PNG."""
    mesh.validate()
    buf = _Buffer()
    accessors: list[dict[str, Any]] = []
    pos = _accessor(buf, mesh.positions, "VEC3", 5126, minmax=True)
    nrm = _accessor(buf, mesh.normals, "VEC3", 5126)
    uv = _accessor(buf, mesh.uvs, "VEC2", 5126)
    component = 5123 if mesh.vertex_count <= 65535 else 5125
    code = _COMPONENT_TYPE[component]
    flat = [i for tri in mesh.indices for i in tri]
    idx_view = buf.add(struct.pack(f"<{len(flat)}{code}", *flat))
    accessors.extend((pos, nrm, uv))
    attrs: dict[str, Any] = {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}
    if mesh.colors is not None:
        payload = struct.pack(f"<{4 * mesh.vertex_count}B", *(
            c for rgba in mesh.colors for c in rgba))
        attrs["COLOR_0"] = len(accessors)
        accessors.append({"bufferView": buf.add(payload), "componentType": 5121,
                          "count": mesh.vertex_count, "type": "VEC4",
                          "normalized": True})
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
        buf.add(mesh.texture.to_png_bytes())  # image view index equals len(images)-1
        image_view = len(buf.views) - 1
        gltf.update(images=[{"bufferView": image_view, "mimeType": "image/png"}],
                    samplers=[{"magFilter": 9728, "minFilter": 9728,
                               "wrapS": 10497, "wrapT": 10497}],
                    textures=[{"sampler": 0, "source": 0}],
                    materials=[{"pbrMetallicRoughness": {
                        "baseColorTexture": {"index": 0},
                        "metallicFactor": 0.0, "roughnessFactor": 1.0}}])
        prim["material"] = 0
    gltf["buffers"][0]["byteLength"] = len(buf.data)
    json_chunk = json.dumps(gltf, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    json_chunk += b" " * ((-len(json_chunk)) % 4)
    bin_chunk = bytes(buf.data)
    total = 12 + 8 + len(json_chunk)
    if bin_chunk:
        total += 8 + len(bin_chunk)
    out = (struct.pack("<4sII", b"glTF", 2, total)
           + struct.pack("<I4s", len(json_chunk), b"JSON") + json_chunk)
    if bin_chunk:
        out += struct.pack("<I4s", len(bin_chunk), b"BIN\x00") + bin_chunk
    if path is not None:
        path = Path(path)
        tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
        tmp.write_bytes(out)
        os.replace(tmp, path)
    return out
def _gltf_int(value: Any, label: str) -> int:
    """Coerce a glTF JSON number to a non-negative int with a clear error."""
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or int(value) != value or int(value) < 0):
        raise ValueError(f"invalid GLB {label}: {value!r}")
    return int(value)
def _gltf_ref(container: Any, index: Any, label: str) -> dict[str, Any]:
    """Look up a glTF object by index, translating bad indices to ValueError."""
    idx = _gltf_int(index, f"{label} index")
    if not isinstance(container, list) or idx >= len(container) or not isinstance(container[idx], dict):
        raise ValueError(f"GLB {label} index out of range: {idx}")
    return container[idx]
def _read_accessors(gltf: dict[str, Any], binary: bytes) -> list[list[tuple[float, ...]]]:
    views, accessors = gltf.get("bufferViews", []), gltf.get("accessors", [])
    if not isinstance(views, list) or not isinstance(accessors, list):
        raise ValueError("GLB bufferViews/accessors must be arrays")
    result = []
    for acc in accessors:
        if not isinstance(acc, dict):
            raise ValueError("GLB accessor must be an object")
        view = _gltf_ref(views, acc.get("bufferView"), "bufferView")
        comp = _COMPONENT_TYPE.get(acc.get("componentType"))
        ncomp = _NUM_COMPONENTS.get(acc.get("type", ""))
        if comp is None or ncomp is None: raise ValueError("unsupported GLB accessor")
        count = _gltf_int(acc.get("count"), "accessor count")
        if count < 1: raise ValueError("GLB accessor count must be positive")
        width = ncomp * struct.calcsize(comp)
        stride = _gltf_int(view.get("byteStride", width), "byteStride")
        if stride < width: raise ValueError("GLB byteStride smaller than element size")
        offset = _gltf_int(view.get("byteOffset", 0), "byteOffset")
        start = offset + _gltf_int(acc.get("byteOffset", 0), "accessor byteOffset")
        length = _gltf_int(view.get("byteLength", len(binary) - offset), "byteLength")
        if offset + length > len(binary) or start < offset or (
            start + (count - 1) * stride + width > offset + length):
            raise ValueError("GLB accessor out of bounds")
        try:
            result.append([tuple(struct.unpack_from(f"<{ncomp}{comp}", binary,
                           start + i * stride)) for i in range(count)])
        except struct.error as exc:
            raise ValueError(f"GLB accessor decode failed: {exc}") from exc
    return result
def read_glb(source: Path | bytes) -> MeshData:
    """Parse the strict single-mesh/primitive GLB subset into the mesh IR."""
    data = Path(source).read_bytes() if isinstance(source, Path) else bytes(source)
    if len(data) < 12 or data[:4] != b"glTF":
        raise ValueError("bad GLB magic")
    version, declared = struct.unpack_from("<II", data, 4)
    if version != 2 or declared != len(data):
        raise ValueError("bad GLB version or length")
    pos, chunks = 12, []
    while pos + 8 <= len(data):
        length, tag = struct.unpack_from("<I4s", data, pos)
        if pos + 8 + length > len(data):
            raise ValueError("truncated GLB chunk")
        chunks.append((tag, data[pos + 8:pos + 8 + length]))
        pos += 8 + length
    if not chunks or chunks[0][0] != b"JSON":
        raise ValueError("GLB must start with a JSON chunk")
    try:
        gltf = json.loads(chunks[0][1].decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError(f"invalid GLB JSON chunk: {exc}") from exc
    if not isinstance(gltf, dict):
        raise ValueError("GLB JSON chunk must be an object")
    binary = next((body for tag, body in chunks[1:] if tag == b"BIN\x00"), b"")
    meshes, nodes = gltf.get("meshes"), gltf.get("nodes", [])
    prims = meshes[0].get("primitives") if isinstance(meshes, list) and len(
        meshes) == 1 and isinstance(meshes[0], dict) else None
    if not isinstance(prims, list) or len(prims) != 1 or not isinstance(prims[0], dict):
        raise ValueError("GLB must contain exactly one mesh and one primitive")
    if not isinstance(nodes, list) or any(not isinstance(n, dict) for n in nodes) or sum(
        1 for n in nodes if "mesh" in n) > 1:
        raise ValueError("GLB must contain at most one mesh node")
    prim = prims[0]
    if prim.get("mode", 4) != 4:
        raise ValueError("GLB primitive mode must be TRIANGLES")
    attrs = prim.get("attributes")
    if not isinstance(attrs, dict) or "POSITION" not in attrs:
        raise ValueError("GLB primitive has no POSITION attribute")
    values = _read_accessors(gltf, binary)
    def rows(key: str) -> list[tuple[float, ...]]:
        ref = prim.get("indices") if key == "indices" else attrs.get(key)
        idx = _gltf_int(ref, f"{key} accessor")
        if idx >= len(values):
            raise ValueError(f"GLB {key} accessor out of range")
        return values[idx]
    positions = [tuple(map(float, r[:3])) for r in rows("POSITION")]
    if not positions:
        raise ValueError("GLB has no positions")
    def optional(key: str) -> list[tuple[float, ...]] | None:
        if key not in attrs:
            return None
        found = rows(key)
        if len(found) != len(positions):
            raise ValueError(f"GLB {key} count does not match POSITION")
        return found
    nvals, uvals, cvals = (optional(k) for k in ("NORMAL", "TEXCOORD_0", "COLOR_0"))
    colors: list[RGBA8] | None = None
    if cvals is not None:
        acc = _gltf_ref(gltf.get("accessors", []), attrs["COLOR_0"], "COLOR_0 accessor")
        ctype, norm = acc.get("componentType"), acc.get("normalized", False)
        colors = []
        for row in cvals:
            if ctype == 5121:
                ch = [int(v) for v in row]
            elif ctype == 5123:
                ch = [min(255, int(v) * 255 // 65535) if norm else int(v) >> 8
                      for v in row]
            else:
                ch = [max(0, min(255, round(float(v) * 255))) for v in row]
            colors.append(tuple((ch + [255])[:4]))  # type: ignore[arg-type]
    if "indices" in prim:
        ivals = rows("indices")
        if len(ivals) % 3:
            raise ValueError("GLB index count must be a multiple of 3")
        indices = [tuple(int(row[0]) for row in ivals[i:i + 3])
                   for i in range(0, len(ivals), 3)]
        if any(any(i < 0 or i >= len(positions) for i in tri) for tri in indices):
            raise ValueError("GLB index out of range")
    else:
        indices = [(i, i + 1, i + 2) for i in range(0, len(positions) - 2, 3)]
    normals = ([tuple(map(float, r[:3])) for r in nvals] if nvals is not None
               else compute_vertex_normals(positions, indices))
    uvs = ([tuple(map(float, r[:2])) for r in uvals] if uvals is not None
           else [(0.0, 0.0)] * len(positions))
    texture = None
    if prim.get("material") is not None:
        material = _gltf_ref(gltf.get("materials", []), prim["material"], "material")
        pbr = material.get("pbrMetallicRoughness", {})
        base = pbr.get("baseColorTexture") if isinstance(pbr, dict) else None
        if base is not None:
            if not isinstance(base, dict):
                raise ValueError("GLB baseColorTexture must be an object")
            tex = _gltf_ref(gltf.get("textures", []), base.get("index"), "texture")
            image = _gltf_ref(gltf.get("images", []), tex.get("source"), "image")
            if "bufferView" in image:
                view = _gltf_ref(gltf.get("bufferViews", []), image["bufferView"], "view")
                offset = _gltf_int(view.get("byteOffset", 0), "byteOffset")
                length = _gltf_int(view.get("byteLength", 0), "byteLength")
                if offset + length > len(binary):
                    raise ValueError("GLB image out of bounds")
                png = binary[offset:offset + length]
            elif str(image.get("uri", "")).startswith("data:image/png;base64,"):
                try:
                    png = base64.b64decode(image["uri"].split(",", 1)[1], validate=True)
                except (ValueError, TypeError) as exc:
                    raise ValueError(f"invalid embedded GLB image: {exc}") from exc
            else:
                raise ValueError("external GLB image URI is not supported")
            texture = decode_png_bytes(png)
    name = meshes[0].get("name")
    if not isinstance(name, str):
        name = nodes[0].get("name", "mesh") if nodes and isinstance(
            nodes[0].get("name"), str) else "mesh"
    extras = meshes[0].get("extras") or {}
    if not isinstance(extras, dict) or not isinstance(
        extras.get("dmk_mesh", {}), dict
    ):
        raise ValueError("GLB mesh extras must be objects")
    mesh = MeshData(name, positions, normals, uvs, colors, indices, texture,
                    dict(extras.get("dmk_mesh", {})))
    mesh.validate()
    return mesh
class _Builder:
    def __init__(self) -> None:
        self.positions: list[Vec3] = []
        self.normals: list[Vec3] = []
        self.uvs: list[Vec2] = []
        self.indices: list[tuple[int, int, int]] = []
    def emit(self, verts: list[tuple[Vec3, Vec3, Vec2]], tris: list[tuple[int, int, int]]) -> None:
        base = len(self.positions)
        for p, n, uv in verts:
            self.positions.append(p)
            self.normals.append(n)
            self.uvs.append(uv)
        self.indices.extend(tuple(base + i for i in tri) for tri in tris)
def _append_box(b: _Builder, p0: Vec3, p1: Vec3) -> None:
    """Six outward-facing quads (24 vertices, 12 triangles)."""
    x0, y0, z0 = p0
    x1, y1, z1 = p1
    faces = (
        ((1, 0, 0), [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)]),
        ((-1, 0, 0), [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)]),
        ((0, 1, 0), [(x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)]),
        ((0, -1, 0), [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]),
        ((0, 0, 1), [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]),
        ((0, 0, -1), [(x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)]),
    )
    uv = ((0, 1), (1, 1), (1, 0), (0, 0))
    for normal, quad in faces:
        b.emit([(p, normal, t) for p, t in zip(quad, uv)],
               [(0, 1, 2), (0, 2, 3)])
def _ring(y: float, r: float, sides: int) -> list[Vec3]:
    return [(r * math.cos(2 * math.pi * i / sides), y,
             r * math.sin(2 * math.pi * i / sides)) for i in range(sides)]
def _cap(b: _Builder, ring: list[Vec3], y: float, up: bool) -> None:
    sides = len(ring)
    normal: Vec3 = (0, 1, 0) if up else (0, -1, 0)
    verts = [((0.0, y, 0.0), normal, (0.5, 0.5))]
    for i, p in enumerate(ring):
        a = 2 * math.pi * i / sides
        verts.append((p, normal, (0.5 + 0.5 * math.cos(a),
                                  0.5 + 0.5 * math.sin(a))))
    tris = [(0, i + 1, (i + 1) % sides + 1) for i in range(sides)]
    b.emit(verts, tris if up else [(a, c, bb) for a, bb, c in tris])
def _append_prism(b: _Builder, y0: float, y1: float, r0: float, r1: float,
                  sides: int = 8) -> None:
    """Closed tapered frustum with side quads and top/bottom fan caps."""
    bottom, top = _ring(y0, r0, sides), _ring(y1, r1, sides)
    for i in range(sides):
        j = (i + 1) % sides
        u0, u1 = i / sides, (i + 1) / sides
        normal = (math.cos(math.pi * (i + j) / sides), 0.0,
                  math.sin(math.pi * (i + j) / sides))
        b.emit([(bottom[i], normal, (u0, 1)), (bottom[j], normal, (u1, 1)),
                (top[j], normal, (u1, 0)), (top[i], normal, (u0, 0))],
               [(0, 1, 2), (0, 2, 3)])
    _cap(b, top, y1, True)
    _cap(b, bottom, y0, False)
def _append_pyramid(b: _Builder, y0: float, y1: float, r0: float,
                    sides: int = 8) -> None:
    """Closed pyramid: outward side triangles plus a downward fan base cap."""
    ring = _ring(y0, r0, sides)
    for i in range(sides):
        a, bb = ring[i], ring[(i + 1) % sides]
        u = (bb[0] - a[0], bb[1] - a[1], bb[2] - a[2])
        v = (-a[0], y1 - a[1], -a[2])
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
             u[0] * v[1] - u[1] * v[0])
        mag = math.sqrt(sum(c * c for c in n)) or 1.0
        normal = tuple(c / mag for c in n)
        b.emit([(a, normal, (0, 1)), (bb, normal, (1, 1)),
                ((0.0, y1, 0.0), normal, (0.5, 0))], [(0, 1, 2)])
    _cap(b, ring, y0, False)
def _finalize(b: _Builder, name: str, texture: TextureImage) -> MeshData:
    mesh = MeshData(name, b.positions, b.normals, b.uvs,
                    None, b.indices, texture)
    mesh.validate()
    return mesh
def build_lowpoly_crate() -> MeshData:
    """Deterministic 204-triangle wooden crate with a 64x64 plank texture."""
    b = _Builder()
    _append_box(b, (-0.44, -0.44, -0.44), (0.44, 0.44, 0.44))
    for sx in (-1, 1):
        for sz in (-1, 1):
            x, z = 0.46 * sx, 0.46 * sz
            _append_box(b, (x - 0.07, -0.5, z - 0.07), (x + 0.07, 0.5, z + 0.07))
    for y in (-0.46, 0.40):
        for axis in (0, 1):
            for sign in (-1, 1):
                if axis == 0:
                    _append_box(b, (sign * 0.46 - 0.07, y, -0.5),
                                (sign * 0.46 + 0.07, y + 0.10, 0.5))
                else:
                    _append_box(b, (-0.5, y, sign * 0.46 - 0.07),
                                (0.5, y + 0.10, sign * 0.46 + 0.07))
    for sign in (-1, 1):
        _append_box(b, (-0.5, -0.05, sign * 0.46 - 0.06),
                    (0.5, 0.09, sign * 0.46 + 0.06))
        _append_box(b, (sign * 0.46 - 0.06, -0.05, -0.5),
                    (sign * 0.46 + 0.06, 0.09, 0.5))
    pixels: list[list[RGB]] = []
    for y in range(64):
        row: list[RGB] = []
        for x in range(64):
            if x < 6 or x >= 58 or y < 6 or y >= 58:
                rivet = any((x - cx) ** 2 + (y - cy) ** 2 <= 5
                            for cx in (8, 55) for cy in (8, 55))
                row.append((150, 148, 138) if rivet else (44, 42, 40))
                continue
            seam = (y - 6) % 16 in (0, 1)
            grain = int(11 * math.sin(y * 0.31 + x * 0.09) +
                        6 * math.sin(y * 0.93 + x * 0.21))
            fleck = int(4 * math.sin(x * 1.7 + y * 0.53))
            base = (126 + grain + fleck, 88 + grain // 2 + fleck // 2,
                    48 + grain // 3 + fleck // 3)
            row.append((28, 20, 12) if seam else
                       tuple(max(0, min(255, c)) for c in base))  # type: ignore[arg-type]
        pixels.append(row)
    return _finalize(b, "lowpoly_crate", TextureImage(64, 64, pixels))
def build_retro_totem() -> MeshData:
    """Deterministic 372-triangle carved totem with a 64x64 stone texture."""
    b = _Builder()
    _append_prism(b, -0.90, -0.62, 0.62, 0.54)
    _append_prism(b, -0.62, -0.40, 0.54, 0.44)
    for y0, y1, r0, r1 in ((-0.40, -0.10, 0.40, 0.38),
                           (-0.10, 0.18, 0.38, 0.41),
                           (0.18, 0.42, 0.41, 0.44)):
        _append_prism(b, y0, y1, r0, r1)
    for side in (-1, 1):
        for i, y in enumerate((-0.20, 0.04, 0.28)):
            x = side * (0.42 + 0.035 * i)
            _append_box(b, (min(x, x + side * 0.30), y, -0.13),
                        (max(x, x + side * 0.30), y + 0.15, 0.13))
    for p0, p1 in (
        ((-0.32, 0.36, 0.40), (0.32, 0.43, 0.50)),
        ((-0.09, 0.12, 0.40), (0.09, 0.31, 0.52)),
        ((-0.25, 0.24, 0.50), (-0.09, 0.33, 0.55)),
        ((0.09, 0.24, 0.50), (0.25, 0.33, 0.55)),
        ((-0.23, -0.05, 0.42), (0.23, 0.08, 0.52)),
    ):
        _append_box(b, p0, p1)
    _append_prism(b, 0.42, 0.56, 0.48, 0.40)
    _append_prism(b, 0.56, 0.68, 0.40, 0.30)
    _append_pyramid(b, 0.68, 0.94, 0.30)
    pixels: list[list[RGB]] = []
    for y in range(64):
        row: list[RGB] = []
        for x in range(64):
            strata = int(9 * math.sin(y * 0.42 + 2 * math.sin(x * 0.07)))
            grit = int(7 * math.sin(x * 0.87 + y * 0.31) +
                       4 * math.cos(x * 1.63 - y * 0.77))
            stone = (94 + strata + grit, 106 + strata + grit // 2,
                     118 + strata + grit // 3)
            if y % 21 in (0, 1, 2):
                stone = (178, 146, 72)
            if abs(abs(x - 32) - abs(y - 32)) <= 2 and 18 < y < 46:
                stone = (52, 168, 158)
            if 12 <= y <= 19 and x in (17, 18, 19, 44, 45, 46):
                stone = (244, 168, 60)
            row.append(tuple(max(0, min(255, c)) for c in stone))  # type: ignore[arg-type]
        pixels.append(row)
    return _finalize(b, "retro_totem", TextureImage(64, 64, pixels))
BUILTIN_MESHES: dict[str, Callable[[], MeshData]] = {
    "lowpoly_crate": build_lowpoly_crate,
    "retro_totem": build_retro_totem,
}
def load_mesh(spec: str | Path) -> MeshData:
    """Resolve a ``builtin:<name>`` spec or load an OBJ/GLB file."""
    text = str(spec)
    if text.startswith("builtin:"):
        name = text.split(":", 1)[1]
        if name not in BUILTIN_MESHES:
            raise ValueError(f"Unknown builtin mesh: {name!r}")
        return BUILTIN_MESHES[name]()
    path = Path(spec)
    if not path.exists():
        raise FileNotFoundError(str(path))
    suffix = path.suffix.lower()
    if suffix == ".obj":
        return load_obj(path)
    if suffix == ".glb":
        return read_glb(path)
    raise ValueError(f"Unsupported mesh extension: {suffix!r}")
