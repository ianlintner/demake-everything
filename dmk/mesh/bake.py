"""Deterministic retro mesh baker: vertex snap, Gouraud AO, CLUT/Bayer, DKC->SNES.

Standard library plus existing dmk modules only. All geometry uses right-handed
Y-up coordinates, CCW front faces and top-left glTF UVs.
"""
from __future__ import annotations

import functools
import json
import math
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from dmk.art.pack import BudgetError, PackBudgets, PackedArtifact, pack_render
from dmk.art.palettes import PaletteSpec, quantize_rgb_to_palette
from dmk.art.render import RenderBuffers, encode_png_rgb
from dmk.validator import REPO_ROOT, load_target_platform

from .io import MeshData, TextureImage, load_mesh, write_glb
from .presets import (PRESETS, RGB, RGBA8, Vec3, RetroMeshPreset,
                      compute_texture_bytes, get_preset, snap_rgb555_channel)

BAYER_4X4: tuple[tuple[int, ...], ...] = ((0, 8, 2, 10), (12, 4, 14, 6),
                                          (3, 11, 1, 9), (15, 7, 13, 5))
_SYMBOL = re.compile(r"[A-Z_][A-Z0-9_]*\Z")


def _valid_mesh(mesh: MeshData) -> MeshData:
    """Reject malformed geometry at every public baker/raster entry point."""
    mesh.validate()
    if not all(math.isfinite(_dot(p, p)) for p in mesh.positions):
        raise ValueError("invalid vertex data: non-finite positions")
    low, high = mesh.bounds()
    if low == high:
        raise ValueError("mesh needs geometry with nonzero extent")
    return mesh


def _int_limit(name: str, value: int | None, minimum: int, maximum: int | None = None) -> int | None:
    """Strict integer limit: bools, floats and infinities are not valid limits."""
    if value is None:
        return None
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        upper = maximum if maximum is not None else "inf"
        raise ValueError(f"{name} must be an integer in [{minimum}, {upper}]")
    return value


def _positive_int(name: str, value: int, minimum: int = 1,
                  maximum: int | None = None) -> int:
    checked = _int_limit(name, value, minimum, maximum)
    if checked is None:
        raise ValueError(f"{name} must be specified")
    return checked


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _unit(v: Sequence[float]) -> tuple[float, float, float]:
    length = math.sqrt(_dot(v, v))
    return (v[0] / length, v[1] / length, v[2] / length) if length else (0., 0., 0.)


class MeshBudgetError(BudgetError):
    """A mesh exceeded a preset or requested hardware budget."""


@dataclass(frozen=True)
class MeshBakeOptions:
    preset: Literal["ps1", "n64", "dkc"] = "ps1"
    max_tris: int | None = None
    tex_size: int | None = None
    max_colors: int | None = None
    max_tex_bytes: int | None = None
    dither: Literal["bayer4x4", "none"] = "bayer4x4"
    vertex_snap_bits: int | None = None
    light_dir: Vec3 = (-0.52, 0.78, 0.35)
    ambient_sky: RGB = (145, 165, 200)
    ambient_ground: RGB = (52, 46, 62)
    use_blender: bool = False
    blender_bin: str | None = None
    symbol_prefix: str = "MESH"
    targets_dir: Path | None = None

    def __post_init__(self) -> None:
        if self.preset not in PRESETS:
            raise ValueError(f"Unknown retro mesh preset: {self.preset!r}")
        if self.dither not in ("bayer4x4", "none"):
            raise ValueError(f"unknown dither mode: {self.dither!r}")
        _int_limit("tex_size", self.tex_size, 1)
        _int_limit("max_colors", self.max_colors, 2, 256)
        _int_limit("max_tris", self.max_tris, 1)
        _int_limit("max_tex_bytes", self.max_tex_bytes, 1)
        _int_limit("vertex_snap_bits", self.vertex_snap_bits, 4, 16)
        if (len(self.light_dir) != 3
                or not all(math.isfinite(float(v)) for v in self.light_dir)
                or math.sqrt(_dot(self.light_dir, self.light_dir)) < 1e-9):
            raise ValueError("light_dir must be a finite non-zero vector")
        for name, color in (("ambient_sky", self.ambient_sky),
                            ("ambient_ground", self.ambient_ground)):
            if (len(color) != 3
                    or not all(type(c) is int and 0 <= c <= 255 for c in color)):
                raise ValueError(f"{name} must be three RGB bytes")
        if not _SYMBOL.fullmatch(self.symbol_prefix):
            raise ValueError(f"invalid symbol_prefix: {self.symbol_prefix!r}")


@dataclass
class BakeResult:
    preset: RetroMeshPreset
    mesh: MeshData
    glb_bytes: bytes
    palette: list[RGB]
    report: dict[str, Any]
    dkc_packed: PackedArtifact | None = None
    dkc_buffers: RenderBuffers | None = None
    dkc_sheet_png: bytes | None = None
    blender_used: bool = False


def quantize_positions(positions: Sequence[Vec3], snap_bits: int) -> list[Vec3]:
    """Snap positions onto a uniform grid after normalizing to mesh bounds."""
    checked_bits = _positive_int("snap_bits", snap_bits, 4, 16)
    if not positions:
        return []
    if not all(len(p) == 3 and all(type(v) in (int, float) and math.isfinite(v)
                                   for v in p) for p in positions):
        raise ValueError("positions must be finite 3D vectors")
    lo = [min(p[i] for p in positions) for i in range(3)]
    hi = [max(p[i] for p in positions) for i in range(3)]
    # Compute the center without adding two huge coordinates of opposite sign.
    span = [h - l for l, h in zip(lo, hi)]
    extent = max(span)
    if not math.isfinite(extent):
        # Difference of opposite huge bounds overflows; fall back to magnitude
        # and use the origin as center so no half of an infinite range persists.
        extent = max(abs(v) for p in positions for v in p)
        center = (0., 0., 0.)
    else:
        center = tuple(l + s * .5 for l, s in zip(lo, span))
    half = max(extent, 1e-6) * .5
    steps = (1 << checked_bits) - 1
    out: list[Vec3] = []
    for p in positions:
        normalized = tuple((v - c) / half for v, c in zip(p, center))
        snapped = tuple(round((v + 1.0) * .5 * steps) / steps * 2.0 - 1.0
                        for v in normalized)
        point = tuple(v * half + c for v, c in zip(snapped, center))
        if not all(math.isfinite(v) for v in point):
            raise ValueError("quantized positions must be finite")
        out.append(point)  # type: ignore[arg-type]
    return out


def bake_gouraud_ao(
    positions: Sequence[Vec3], normals: Sequence[Vec3],
    indices: Sequence[tuple[int, int, int]], *, light_dir: Vec3,
    ambient_sky: RGB, ambient_ground: RGB,
    base_colors: Sequence[RGBA8] | None = None,
) -> list[RGBA8]:
    """Deterministic per-vertex hemisphere/directional lighting with 1-ring AO."""
    if len(positions) != len(normals) or (base_colors is not None and len(base_colors) != len(positions)):
        raise ValueError("vertex arrays must have matching lengths")
    if not all(len(v) == 3 and math.isfinite(_dot(v, v)) for v in (*positions, *normals)):
        raise ValueError("positions and normals must be finite 3D vectors")
    if not all(isinstance(face, (list, tuple)) and len(face) == 3 and
               all(type(i) is int and 0 <= i < len(positions) for i in face) for face in indices):
        raise ValueError("expected three integer vertex indices in range")
    neighbors: list[set[int]] = [set() for _ in positions]
    for a, b, c in indices:
        for i, j in ((a, b), (b, c), (c, a), (b, a), (c, b), (a, c)):
            neighbors[i].add(j)
    ys = [p[1] for p in positions]
    min_y, max_y = min(ys, default=0.), max(ys, default=0.)
    unit_light = _unit(light_dir)
    out: list[RGBA8] = []
    for i, pos in enumerate(positions):
        h = _clamp((pos[1] - min_y) / max(max_y - min_y, 1e-6), 0., 1.)
        n = normals[i]
        diffs = []
        for j in sorted(neighbors[i]):
            d = tuple(v - u for u, v in zip(pos, positions[j]))
            length = math.sqrt(_dot(d, d))
            if length > 1e-12:
                diffs.append(max(0., _dot(n, tuple(v / length for v in d))))
        avg_concavity = sum(diffs) / len(diffs) if diffs else 0.
        ao = _clamp(.45 + .55 * (.5 + .5 * n[1]) * (.75 + .25 * h) - .35 * avg_concavity,
                    .20, 1.0)
        hemi_t = .5 * n[1] + .5
        ndotl = max(0., _dot(n, unit_light))
        channels = []
        for c in range(3):
            amb_c = (ambient_ground[c] + (ambient_sky[c] - ambient_ground[c]) * hemi_t) / 255.
            lit = _clamp((amb_c * .55 + ndotl * .72) * ao, 0., 1.)
            if base_colors is not None:
                lit *= base_colors[i][c] / 255.
            channels.append(snap_rgb555_channel(round(lit * 255)))
        out.append((channels[0], channels[1], channels[2], 255))
    return out


def build_median_cut_palette(pixels: Sequence[RGB], max_colors: int) -> list[RGB]:
    """Deterministic weighted median-cut palette of RGB555-snapped colours."""
    checked_colors = _positive_int("max_colors", max_colors)
    if not pixels:
        return []
    counts: dict[RGB, int] = {}
    for px in pixels:
        if (len(px) != 3
                or not all(type(c) is int and 0 <= c <= 255 for c in px)):
            raise ValueError("pixels must be three RGB bytes")
        color = (snap_rgb555_channel(px[0]), snap_rgb555_channel(px[1]), snap_rgb555_channel(px[2]))
        counts[color] = counts.get(color, 0) + 1
    buckets: list[list[tuple[RGB, int]]] = [[(color, count) for color, count in sorted(counts.items())]]
    while len(buckets) < checked_colors:
        splits = []
        for bi, bucket in enumerate(buckets):
            if len(bucket) <= 1:
                continue
            lows = [min(entry[0][c] for entry in bucket) for c in range(3)]
            highs = [max(entry[0][c] for entry in bucket) for c in range(3)]
            spans = [hi - lo for lo, hi in zip(lows, highs)]
            widest = max(range(3), key=lambda c: (spans[c], -c))
            splits.append((spans[widest], sum(n for _, n in bucket), bucket[0][0], bi, widest))
        if not splits:
            break
        _, _, _, bi, channel = max(splits)
        bucket = buckets[bi]
        bucket.sort(key=lambda e: e[0][channel])
        half = sum(n for _, n in bucket) / 2.
        acc = 0
        cut = 1
        for i, (_, count) in enumerate(bucket[:-1]):
            acc += count
            if acc >= half:
                cut = i + 1
                break
        else:
            # The weighted median lies in the final bin: split immediately
            # before it instead of falling back to the first bin's boundary.
            cut = len(bucket) - 1
        buckets[bi:bi + 1] = [bucket[:cut], bucket[cut:]]
    palette: list[RGB] = []
    for bucket in buckets:
        total = sum(n for _, n in bucket)
        mean = tuple(snap_rgb555_channel(round(sum(px[axis] * n for px, n in bucket) / total))
                     for axis in range(3))
        if mean not in palette:
            palette.append(mean)
    palette.sort(key=lambda c: (.299 * c[0] + .587 * c[1] + .114 * c[2], c[0], c[1], c[2]))
    return palette


def quantize_texture(
    texture: TextureImage, *, tex_size: int, max_colors: int,
    dither: Literal["bayer4x4", "none"] = "bayer4x4",
) -> tuple[TextureImage, list[RGB], list[RGB]]:
    """Nearest-resample, median-cut and dither an RGB texture to a CLUT."""
    checked_size = _positive_int("tex_size", tex_size)
    checked_colors = _positive_int("max_colors", max_colors)
    if dither not in ("bayer4x4", "none"):
        raise ValueError(f"unknown dither mode: {dither!r}")
    resampled = []
    for y in range(checked_size):
        sy = min(texture.height - 1, y * texture.height // checked_size)
        resampled.append([texture.pixels[sy][min(texture.width - 1, x * texture.width // checked_size)]
                          for x in range(checked_size)])
    flat = [px for row in resampled for px in row]
    palette = build_median_cut_palette(flat, checked_colors)
    out: list[list[RGB]] = []
    for y, row in enumerate(resampled):
        newrow = []
        for x, px in enumerate(row):
            if dither == "bayer4x4":
                delta = ((BAYER_4X4[y & 3][x & 3] + .5) / 16. - .5) * 24.
                # Keep the fractional Bayer perturbation until nearest-palette lookup.
                sample = tuple(_clamp(c + delta, 0, 255) for c in px)
            else:
                sample = px
            newrow.append(palette[quantize_rgb_to_palette(sample, palette)])
        out.append(newrow)
    used = sorted({px for row in out for px in row})
    return TextureImage(checked_size, checked_size, out, texture.name), palette, used


def render_dkc_spritesheet(mesh: MeshData, *, frame_size: int = 64,
                           angles: int = 8) -> RenderBuffers:
    """Rasterize 8 turntable views into a 4x2 SNES-sized indexed spritesheet."""
    if type(angles) is not int or type(frame_size) is not int or angles != 8 or frame_size not in (32, 48, 64):
        raise ValueError("expected 8 angles and frame_size in (32, 48, 64)")
    _valid_mesh(mesh)
    width, height = frame_size * 4, frame_size * 2
    rgb = [[(0, 0, 0) for _ in range(width)] for _ in range(height)]
    normals: list[list[tuple[float, float, float] | None]] = [[None] * width for _ in range(height)]
    depth: list[list[float | None]] = [[None] * width for _ in range(height)]
    materials: list[list[str | None]] = [[None] * width for _ in range(height)]
    steps = [[0] * width for _ in range(height)]
    gray = [[0] * width for _ in range(height)]
    key, view = _unit((-0.45, 0.72, 0.52)), (0., 0., 1.)
    half = _unit((key[0] + view[0], key[1] + view[1], key[2] + view[2]))
    pitch = math.radians(18.)
    margin = 4
    span = frame_size - 2 * margin
    low, high = mesh.bounds()
    center = tuple((lo + hi) * .5 for lo, hi in zip(low, high))
    extent = max(hi - lo for lo, hi in zip(low, high))
    # Fit ONE constant scale to the XY extrema of every turntable pose about
    # the same center; a per-axis or per-pose scale breaks the 4px inner margin.
    # The floor is relative to the model so unit scaling cannot change output.
    cp, sp = math.cos(pitch), math.sin(pitch)
    half_extent = 0.
    for k in range(angles):
        theta = math.tau * k / angles
        ct, st = math.cos(theta), math.sin(theta)
        for p in mesh.positions:
            x, y, z = (p[i] - center[i] for i in range(3))
            x, z = x * ct + z * st, -x * st + z * ct
            y, z = y * cp - z * sp, y * sp + z * cp
            half_extent = max(half_extent, abs(x), abs(y))
    half_extent = max(half_extent, extent * 1e-6)
    tex = mesh.texture
    count = 0
    for k in range(angles):
        theta = math.tau * k / angles
        ct, st = math.cos(theta), math.sin(theta)
        cp, sp = math.cos(pitch), math.sin(pitch)
        ox, oy = (k % 4) * frame_size, (k // 4) * frame_size

        def project(p: Vec3) -> tuple[float, float, float]:
            x, y, z = (p[i] - center[i] for i in range(3))
            x, z = x * ct + z * st, -x * st + z * ct
            y, z = y * cp - z * sp, y * sp + z * cp
            return x, y, z

        def rotate(v: Vec3) -> tuple[float, float, float]:
            x, y, z = v
            x, z = x * ct + z * st, -x * st + z * ct
            return x, y * cp - z * sp, y * sp + z * cp

        for a, b, c in mesh.indices:
            pts = [project(mesh.positions[i]) for i in (a, b, c)]
            screen = [(ox + margin + (x / (2. * half_extent) + .5) * span,
                       oy + margin + (.5 - y / (2. * half_extent)) * span, z) for x, y, z in pts]
            (ax, ay, az), (bx, by, bz), (cx, cy, cz) = screen
            area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
            # Camera looks down -Z from +Z. For the CCW index winding used by
            # every built-in GLB, a front face has a +Z camera-space normal;
            # screen Y flips its projected signed area to negative. Cull by the
            # verified camera-space convention, not by screen area alone (which
            # draws both inward and outward copies of the same triangle).
            gn = _unit(tuple(
                (pts[1][axis] - pts[0][axis]) * (pts[2][axis2] - pts[0][axis2])
                - (pts[1][axis2] - pts[0][axis2]) * (pts[2][axis] - pts[0][axis])
                for axis, axis2 in ((1, 2), (2, 0), (0, 1))))
            if gn[2] <= 1e-12 or area == 0.:
                continue
            face_normals = [rotate(mesh.normals[i]) for i in (a, b, c)]
            min_x = max(ox, min(int(math.floor(p[0])) for p in screen))
            max_x = min(ox + frame_size - 1, max(int(math.ceil(p[0])) for p in screen))
            min_y = max(oy, min(int(math.floor(p[1])) for p in screen))
            max_y = min(oy + frame_size - 1, max(int(math.ceil(p[1])) for p in screen))
            for py in range(min_y, max_y + 1):
                for px in range(min_x, max_x + 1):
                    sx, sy = px + .5, py + .5
                    w0 = ((bx - ax) * (sy - ay) - (by - ay) * (sx - ax)) / area
                    w1 = ((cx - bx) * (sy - by) - (cy - by) * (sx - bx)) / area
                    w2 = ((ax - cx) * (sy - cy) - (ay - cy) * (sx - cx)) / area
                    if w0 < -1e-9 or w1 < -1e-9 or w2 < -1e-9:
                        continue
                    z = w1 * az + w2 * bz + w0 * cz
                    if depth[py][px] is not None and depth[py][px] >= z:
                        continue
                    ids = (a, b, c)
                    weights = (w1, w2, w0)
                    n = _unit(tuple(sum(w * fn[axis] for fn, w in zip(face_normals, weights))
                                    for axis in range(3)))
                    if _dot(n, gn) < 0.:
                        n = tuple(-v for v in n)  # type: ignore[assignment]
                    albedo = (255, 255, 255)
                    if tex is not None:
                        uvw = tuple(sum(w * mesh.uvs[i][axis] for i, w in zip(ids, weights))
                                    for axis in range(2))
                        u, v = uvw
                        tx = min(tex.width - 1, max(0, int(u * tex.width)))
                        ty = min(tex.height - 1, max(0, int(v * tex.height)))
                        albedo = tex.pixels[ty][tx]
                    if mesh.colors is not None:
                        # COLOR_0 (baked Gouraud/AO) modulates the base albedo,
                        # whether it came from the texture or defaults to white.
                        vertex = tuple(sum(w * mesh.colors[i][axis]
                                           for i, w in zip(ids, weights))
                                       for axis in range(3))
                        albedo = tuple(round(albedo[c] * vertex[c] / 255.) for c in range(3))
                    ndl = max(0., _dot(n, key))
                    spec = max(0., _dot(n, half)) ** 24 * .65
                    rim = (1. - max(0., _dot(n, view))) ** 2.5 * .22
                    lit = []
                    for channel in range(3):
                        intensity = (.26 + .74 * ndl) * (albedo[channel] / 255.) + spec + rim
                        lit.append(snap_rgb555_channel(round(_clamp(intensity, 0., 1.) * 255)))
                    was_background = materials[py][px] is None
                    rgb[py][px] = tuple(lit)  # type: ignore[assignment]
                    normals[py][px] = n
                    depth[py][px] = z
                    materials[py][px] = "dkc_mesh"
                    shade = round(.299 * lit[0] + .587 * lit[1] + .114 * lit[2])
                    gray[py][px] = shade
                    steps[py][px] = max(0, min(3, (shade * 4) // 256))
                    if was_background:
                        count += 1
    return RenderBuffers(width=width, height=height, rgb=rgb, normals=normals,
                         depth=depth, materials=materials, steps=steps,
                         grayscale=gray, foreground_count=count, dither_mode="none",
                         bg_color=(0, 0, 0), sources=None)


def _build_blender_command(blender_bin: str, in_path: Path, out_path: Path,
                           max_tris: int) -> list[str]:
    """The host and the standalone command helper must pass identical flags."""
    _positive_int("max_tris", max_tris)
    tool = REPO_ROOT / "tools" / "blender_retro_bake.py"
    return [blender_bin, "--background", "--python-exit-code", "1", "--python", str(tool),
            "--", "--in", str(in_path), "--out", str(out_path), "--max-tris", str(max_tris)]


def _blender_bake(mesh: MeshData, options: MeshBakeOptions) -> MeshData:
    requested = options.blender_bin or "blender"
    found = shutil.which(requested)
    if found is None:
        candidate = Path(requested)
        if candidate.is_file() and (candidate.stat().st_mode & 0o111):
            found = str(candidate)
    if found is None:
        raise RuntimeError(f"Blender executable not found: {requested!r}")
    max_tris = options.max_tris or PRESETS[options.preset].max_tris
    if max_tris < 1:
        raise ValueError("max_tris must be positive")
    with tempfile.TemporaryDirectory(prefix="dmk-mesh-blender-") as folder:
        tmp = Path(folder)
        source, dest = tmp / "in.glb", tmp / "out.glb"
        source.write_bytes(write_glb(mesh))
        command = _build_blender_command(found, source, dest, max_tris)
        try:
            subprocess.run(command, check=True, capture_output=True)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"Blender bake failed (exit {exc.returncode})") from exc
        except OSError as exc:
            raise RuntimeError(f"Blender could not be executed: {exc}") from exc
        if not dest.is_file():
            raise RuntimeError("Blender did not produce an output GLB")
        return load_mesh(dest)


def bake_mesh(mesh: MeshData, options: MeshBakeOptions | None = None) -> BakeResult:
    """Bake one MeshData into deterministic, budget-checked retro assets."""
    opts = options or MeshBakeOptions()
    _valid_mesh(mesh)
    preset = PRESETS[opts.preset]
    blender_used = False
    if opts.use_blender:
        mesh = _blender_bake(mesh, opts)
        blender_used = True
    max_tris = opts.max_tris or preset.max_tris
    tex_size = opts.tex_size or preset.tex_size
    max_colors = opts.max_colors or preset.max_colors
    max_tex_bytes = opts.max_tex_bytes or preset.max_tex_bytes
    if mesh.triangle_count > max_tris:
        raise MeshBudgetError(f"{mesh.triangle_count} triangles exceed limit {max_tris}")
    if tex_size not in preset.allowed_tex_sizes:
        raise MeshBudgetError(f"unsupported texture size {tex_size} for {preset.name}")
    if preset.hard_max_tex_bytes is not None and max_tex_bytes > preset.hard_max_tex_bytes:
        raise MeshBudgetError(
            f"texture budget {max_tex_bytes} exceeds hardware limit {preset.hard_max_tex_bytes}")
    if mesh.texture is not None:
        _, requested_bytes = compute_texture_bytes(tex_size, tex_size, max_colors)
        if requested_bytes > max_tex_bytes:
            raise MeshBudgetError(
                f"requested texture of {requested_bytes} B exceeds limit {max_tex_bytes} B")
    snap_bits = opts.vertex_snap_bits or preset.vertex_snap_bits
    positions = quantize_positions(mesh.positions, snap_bits)
    normals = [_unit(n) for n in mesh.normals]
    colors = bake_gouraud_ao(positions, normals, mesh.indices, light_dir=opts.light_dir,
                             ambient_sky=opts.ambient_sky,
                             ambient_ground=opts.ambient_ground,
                             base_colors=mesh.colors)
    texture = mesh.texture
    palette: list[RGB] = []
    used_colors: list[RGB] = []
    tex_bpp = tex_bytes = 0
    uvs = list(mesh.uvs)
    if texture is not None:
        texture, palette, used_colors = quantize_texture(
            texture, tex_size=tex_size, max_colors=max_colors, dither=opts.dither)
        lo = .5 / tex_size
        hi = 1. - lo
        uvs = [tuple(_clamp(v, lo, hi) for v in uv) for uv in uvs]
        tex_bpp, tex_bytes = compute_texture_bytes(texture.width, texture.height, len(used_colors))
    baked = MeshData(mesh.name, positions, normals, uvs, colors,
                     list(mesh.indices), texture, dict(mesh.extras))
    packed: PackedArtifact | None = None
    buffers: RenderBuffers | None = None
    sheet_png: bytes | None = None
    dkc_report: dict[str, Any] | None = None
    if preset.name == "dkc":
        buffers = render_dkc_spritesheet(baked, frame_size=preset.dkc_frame_size,
                                          angles=preset.dkc_angles)
        fg_pixels = [buffers.rgb[y][x] for y in range(buffers.height)
                     for x in range(buffers.width) if buffers.materials[y][x] is not None]
        if not fg_pixels:
            raise ValueError("DKC mesh produced no visible pixels")
        fg_colors = build_median_cut_palette(fg_pixels, 15)
        # Index 0 is reserved for the transparent background. Never let a
        # foreground entry collide with it, or dark pixels quantize to alpha 0.
        fg_colors = [color for color in fg_colors if color != (0, 0, 0)]
        pad = next((color for color in reversed(fg_colors)
                    if color != (0, 0, 0)), (24, 24, 24))
        fg_colors = (fg_colors + [pad] * 15)[:15]
        dkc_palette = PaletteSpec(name="dkc-snes-4bpp", colors=((0, 0, 0),) + tuple(fg_colors),
                                  transparent_index=0, max_on_screen=16)
        _, snes = load_target_platform("snes", targets_dir=opts.targets_dir)
        packed = pack_render(buffers, snes, fmt="snes-4bpp", palette=dkc_palette,
                             tile_size=8, budgets=PackBudgets(max_colors=16),
                             symbol_prefix=opts.symbol_prefix)
        sheet_png = encode_png_rgb(packed.quantized_rgb)
        dkc_report = {**packed.report, "angles": preset.dkc_angles,
                      "frame_size": preset.dkc_frame_size}
    baked.extras = {
        "schema_version": "1.0", "preset": preset.name, "affine_uv": preset.affine_uv,
        "filter_mode": preset.filter_mode, "vertex_snap_bits": snap_bits,
        "dither": opts.dither, "max_tris": max_tris, "max_tex_bytes": max_tex_bytes,
        "max_colors": max_colors, "tex_width": texture.width if texture else 0,
        "tex_height": texture.height if texture else 0, "tex_bpp": tex_bpp,
        "tex_bytes": tex_bytes, "used_colors": len(used_colors),
        "has_vertex_colors": True,
    }
    glb = write_glb(baked)
    report = {
        "ok": True, "error": None, "preset": preset.name, "mesh_name": mesh.name,
        "tris": mesh.triangle_count, "verts": mesh.vertex_count, "max_tris": max_tris,
        "tex_width": baked.extras["tex_width"], "tex_height": baked.extras["tex_height"],
        "tex_bpp": tex_bpp, "tex_bytes": tex_bytes, "max_tex_bytes": max_tex_bytes,
        "used_colors": len(used_colors), "max_colors": max_colors,
        "vertex_color_count": len(colors), "vertex_snap_bits": snap_bits,
        "filter_mode": preset.filter_mode, "affine_uv": preset.affine_uv,
        "dither": opts.dither, "has_vertex_colors": True, "glb_bytes": len(glb),
        "blender_used": blender_used, "dkc_snes": dkc_report,
    }
    return BakeResult(preset=preset, mesh=baked, glb_bytes=glb, palette=palette,
                      report=report, dkc_packed=packed, dkc_buffers=buffers,
                      dkc_sheet_png=sheet_png, blender_used=blender_used)


def check_mesh(source: Path | MeshData, *, preset: str,
               max_tris: int | None = None, max_tex_bytes: int | None = None,
               max_colors: int | None = None) -> dict[str, Any]:
    """Verify actual mesh geometry and decoded pixels against preset budgets."""
    preset_obj = get_preset(preset)
    mesh = _valid_mesh(source if isinstance(source, MeshData) else load_mesh(source))
    for name, value, cap in (("max_tris", max_tris, None),
                             ("max_tex_bytes", max_tex_bytes, None),
                             ("max_colors", max_colors, 256)):
        _int_limit(name, value, 1, cap)
    eff_max_tris = max_tris if max_tris is not None else preset_obj.max_tris
    eff_max_colors = max_colors if max_colors is not None else preset_obj.max_colors
    eff_max_tex_bytes = max_tex_bytes if max_tex_bytes is not None else preset_obj.max_tex_bytes
    tris, verts = mesh.triangle_count, mesh.vertex_count
    has_colors = bool(mesh.colors)
    errors: list[str] = []
    if (preset_obj.hard_max_tex_bytes is not None
            and max_tex_bytes is not None
            and max_tex_bytes > preset_obj.hard_max_tex_bytes):
        errors.append(
            f"texture budget {max_tex_bytes} exceeds hardware limit {preset_obj.hard_max_tex_bytes}")
    clamped_max = eff_max_tex_bytes
    if preset_obj.hard_max_tex_bytes is not None:
        clamped_max = min(clamped_max, preset_obj.hard_max_tex_bytes)
    if tris > eff_max_tris:
        errors.append(f"{tris} triangles exceed limit {eff_max_tris}")
    tex_width = tex_height = tex_bpp = tex_bytes = actual_colors = 0
    if mesh.texture is not None:
        tex_width, tex_height = mesh.texture.width, mesh.texture.height
        actual_colors = len({px for row in mesh.texture.pixels for px in row})
        tex_bpp, tex_bytes = compute_texture_bytes(tex_width, tex_height, actual_colors)
        if tex_width != tex_height or tex_width not in preset_obj.allowed_tex_sizes:
            errors.append(f"unsupported texture size {tex_width}x{tex_height} for {preset_obj.name}")
        if actual_colors > eff_max_colors:
            errors.append(f"{actual_colors} colours exceed limit {eff_max_colors}")
        if tex_bytes > clamped_max:
            errors.append(f"texture of {tex_bytes} B exceeds limit {clamped_max} B")
    if preset_obj.bake_vertex_colors and not has_colors:
        errors.append("missing COLOR_0 vertex colours")
    return {
        "ok": not errors, "errors": errors, "preset": preset_obj.name,
        "tris": tris, "verts": verts, "max_tris": eff_max_tris,
        "tex_width": tex_width, "tex_height": tex_height,
        "tex_bpp": tex_bpp, "tex_bytes": tex_bytes,
        "max_tex_bytes": clamped_max, "used_colors": actual_colors,
        "max_colors": eff_max_colors, "has_vertex_colors": has_colors,
        "extras": dict(mesh.extras),
    }


_DEMO_SPECS: tuple[tuple[str, str, str, str], ...] = (
    ("retro_totem_ps1", "Retro Totem (PS1)", "retro_totem", "ps1"),
    ("retro_totem_n64", "Retro Totem (N64)", "retro_totem", "n64"),
    ("lowpoly_crate_ps1", "Lowpoly Crate (PS1)", "lowpoly_crate", "ps1"),
    ("retro_totem_dkc", "Retro Totem (DKC)", "retro_totem", "dkc"),
)


@functools.lru_cache(maxsize=1)
def build_mesh_demo_bundle() -> dict[str, bytes]:
    """Bake the four web/mesh demo entries once per process, deterministically."""
    from .io import BUILTIN_MESHES

    files: dict[str, bytes] = {}
    demos: list[dict[str, Any]] = []
    for demo_id, label, mesh_key, preset in _DEMO_SPECS:
        result = bake_mesh(BUILTIN_MESHES[mesh_key](), MeshBakeOptions(preset=preset))  # type: ignore[arg-type]
        glb_name = f"{demo_id}.glb"
        report_name = f"{demo_id}_report.json"
        sheet_name = f"{demo_id}_sheet.png" if preset == "dkc" else None
        files[glb_name] = result.glb_bytes
        files[report_name] = (json.dumps(result.report, indent=2) + "\n").encode("utf-8")
        if sheet_name is not None:
            assert result.dkc_sheet_png is not None
            files[sheet_name] = result.dkc_sheet_png
        demos.append({"id": demo_id, "label": label, "meshKey": mesh_key,
                      "preset": preset, "glb": glb_name, "report": report_name,
                      "spriteSheet": sheet_name})
    files["index.json"] = (json.dumps({"demos": demos}, indent=2) + "\n").encode("utf-8")
    return files


def write_mesh_demo_bundle(out_dir: Path) -> list[str]:
    """Write the cached demo bundle into `out_dir`; return sorted filenames."""
    out_dir.mkdir(parents=True, exist_ok=True)
    names = sorted(build_mesh_demo_bundle())
    for name in names:
        (out_dir / name).write_bytes(build_mesh_demo_bundle()[name])
    return names
