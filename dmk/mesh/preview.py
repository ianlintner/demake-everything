"""Mesh Forge ticket 3: pure-stdlib six-panel baked-mesh contact sheet.

Panels share one deterministic 3/4 software rasteriser, so the wireframe,
normals, AO and textured previews show the same geometry from the same view.
Only Python's stdlib and the public dmk rendering helpers are used.
"""
from __future__ import annotations

import math
import os
from pathlib import Path

from dmk.art.preview import BG, FG, FONT_5X7, LABEL_H, PAD
from dmk.art.render import encode_png_rgb
from dmk.mesh.bake import BakeResult
from dmk.mesh.io import MeshData, TextureImage

RGB = tuple[int, int, int]
Vec3 = tuple[float, float, float]
CYAN = (56, 210, 230)
EMPTY = (16, 20, 32)
GREEN = (144, 206, 108)
RED = (239, 68, 68)
LABELS = ("1. WIREFRAME + TRIS", "2. NORMALS", "3. ALBEDO + CLUT",
          "4. VERTEX AO / COLOR", "5. RETRO PREVIEW", "6. BUDGET SUMMARY")


def _clamp(value: float) -> int:
    return max(0, min(255, int(value)))


def _glyph_width(ch: str) -> int:
    rows = FONT_5X7.get(ch, FONT_5X7[" "])
    cols = [any(row[x] == "#" for row in rows) for x in range(5)]
    return max((x + 1 for x, filled in enumerate(cols) if filled), default=0)


def _label(rows: list[list[RGB]], label: str, x0: int, y0: int, width: int,
           colour: RGB = FG, nowrap: bool = False) -> None:
    """Draw a label in up to two 7px lines, trimming blank glyph columns."""
    words, line = label.split(), ""
    lines: list[str] = []
    if nowrap:
        lines = [label]
    else:
        for word in words:
            candidate = f"{line} {word}" if line else word
            if sum(_glyph_width(c) + 1 for c in candidate) - 1 > width and line:
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
    for row, text in enumerate(lines[:2]):
        widths = [_glyph_width(c) for c in text]
        total = sum(w + 1 for w in widths) - 1
        factor = min(1., width / total) if total else 1.
        pos = 0
        for ch, gw in zip(text, widths):
            pattern = FONT_5X7.get(ch, FONT_5X7[" "])
            for gx in range(gw):
                if any(pattern[gy][gx] == "#" for gy in range(7)):
                    px = x0 + round((pos + gx) * factor)
                    for gy in range(7):
                        if pattern[gy][gx] == "#":
                            py = y0 + row * 8 + gy
                            if py < len(rows) and px < width + x0:
                                rows[py][px] = colour
            pos += gw + 1


def _project(mesh: MeshData, size: int) -> tuple[list[tuple[float, float, float]],
                                                 list[tuple[float, float]], list[float]]:
    lo, hi = mesh.bounds()
    center = tuple((a + b) * .5 for a, b in zip(lo, hi))
    radius = max(max(b - a for a, b in zip(lo, hi)), 1e-6) * .5
    yaw, pitch = math.radians(35), math.radians(20)
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    scale = (size - 8) * .5 / radius
    points, screen, depth = [], [], []
    for p in mesh.positions:
        x, y, z = (v - c for v, c in zip(p, center))
        rx = x * cy + z * sy
        rz = z * cy - x * sy
        ry = y * cp - rz * sp
        rz = y * sp + rz * cp
        points.append((rx, ry, rz))
        screen.append((size * .5 + rx * scale, size * .5 - ry * scale))
        depth.append(rz)
    return points, screen, depth


def _raster(size: int, mesh: MeshData, screen: list[tuple[float, float]],
            depth: list[float], shade) -> list[list[RGB]]:
    rows: list[list[RGB]] = [[EMPTY for _ in range(size)] for _ in range(size)]
    zbuf: list[list[float]] = [[math.inf] * size for _ in range(size)]
    for face in mesh.indices:
        a, b, c = face
        ax, ay = screen[a]
        bx, by = screen[b]
        cx, cy = screen[c]
        area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        if abs(area) < 1e-9:
            continue
        x0 = max(0, int(math.floor(min(ax, bx, cx))))
        x1 = min(size - 1, int(math.ceil(max(ax, bx, cx))))
        y0 = max(0, int(math.floor(min(ay, by, cy))))
        y1 = min(size - 1, int(math.ceil(max(ay, by, cy))))
        for py in range(y0, y1 + 1):
            for px in range(x0, x1 + 1):
                w0 = ((bx - px) * (cy - py) - (by - py) * (cx - px)) / area
                w1 = ((cx - px) * (ay - py) - (cy - py) * (ax - px)) / area
                w2 = 1. - w0 - w1
                if w0 < 0 or w1 < 0 or w2 < 0:
                    continue
                z = w0 * depth[a] + w1 * depth[b] + w2 * depth[c]
                if z >= zbuf[py][px]:
                    continue
                zbuf[py][px] = z
                rows[py][px] = shade(face, (w0, w1, w2))
    return rows


def _line(rows: list[list[RGB]], p: tuple[float, float], q: tuple[float, float],
          colour: RGB) -> None:
    x0, y0 = round(p[0]), round(p[1])
    x1, y1 = round(q[0]), round(q[1])
    steps = max(abs(x1 - x0), abs(y1 - y0))
    for i in range(steps + 1):
        x = round(x0 + (x1 - x0) * i / max(steps, 1))
        y = round(y0 + (y1 - y0) * i / max(steps, 1))
        if 0 <= x < len(rows[0]) and 0 <= y < len(rows):
            rows[y][x] = colour


def _wire_panel(size: int, mesh: MeshData, screen, depth) -> list[list[RGB]]:
    def shade(face, weights):
        z = sum(w * depth[i] for w, i in zip(weights, face))
        v = _clamp(38 + 26 * max(0., 1. - abs(z)))
        return (v, v + 4, v + 10)
    rows = _raster(size, mesh, screen, depth, shade)
    for face in mesh.indices:
        a, b, c = face
        for p, q in ((a, b), (b, c), (c, a)):
            _line(rows, screen[p], screen[q], CYAN)
    return rows


def _normal_panel(size: int, mesh: MeshData, screen, depth) -> list[list[RGB]]:
    def shade(face, weights):
        n = [sum(w * mesh.normals[i][axis] for w, i in zip(weights, face))
             for axis in range(3)]
        length = math.sqrt(sum(v * v for v in n)) or 1.
        return tuple(_clamp((v / length * .5 + .5) * 255) for v in n)
    return _raster(size, mesh, screen, depth, shade)


def _ao_panel(size: int, mesh: MeshData, screen, depth) -> list[list[RGB]]:
    colors = mesh.colors or [(255, 255, 255, 255)] * mesh.vertex_count
    hi, lo = max(depth), min(depth)
    span = max(hi - lo, 1e-6)

    def shade(face, weights):
        z = sum(w * depth[i] for w, i in zip(weights, face))
        # Cheap ambient occlusion: recessed (farther) faces receive less light.
        ao = .55 + .45 * (hi - z) / span
        return tuple(_clamp(sum(w * colors[i][axis] for w, i in zip(weights, face)) * ao)
                     for axis in range(3))
    return _raster(size, mesh, screen, depth, shade)


def _sample(texture: TextureImage, u: float, v: float) -> RGB:
    x = int(u * texture.width) % texture.width
    y = int(v * texture.height) % texture.height
    return texture.pixels[y][x]


def _retro_panel(size: int, result: BakeResult, screen, depth) -> list[list[RGB]]:
    if result.preset.name == "dkc" and result.dkc_packed is not None:
        source = result.dkc_packed.quantized_rgb
        sh, sw = len(source), len(source[0])
        scale = min(size / sw, size / sh)
        dw, dh = max(1, round(sw * scale)), max(1, round(sh * scale))
        ox, oy = (size - dw) // 2, (size - dh) // 2
        rows: list[list[RGB]] = [[EMPTY for _ in range(size)] for _ in range(size)]
        for py in range(dh):
            sy = min(sh - 1, py * sh // dh)
            for px in range(dw):
                sx = min(sw - 1, px * sw // dw)
                if oy + py < size and ox + px < size:
                    rows[oy + py][ox + px] = source[sy][sx]
        return rows
    mesh = result.mesh
    texture = mesh.texture

    def shade(face, weights):
        lit = tuple(sum(w * (mesh.colors or [(255, 255, 255, 255)] * mesh.vertex_count)[i][axis]
                        for w, i in zip(weights, face)) / 255. for axis in range(3))
        if texture is None:
            u = sum(w * mesh.uvs[i][0] for w, i in zip(weights, face))
            v = sum(w * mesh.uvs[i][1] for w, i in zip(weights, face))
            base = (58, 62, 74) if (int(u * 8) + int(v * 8)) % 2 else (96, 102, 118)
        else:
            u = sum(w * mesh.uvs[i][0] for w, i in zip(weights, face))
            v = sum(w * mesh.uvs[i][1] for w, i in zip(weights, face))
            if result.preset.affine_uv:
                u = math.floor(u * texture.width) / texture.width
                v = math.floor(v * texture.height) / texture.height
            base = _sample(texture, u, v)
        return tuple(_clamp(c * channel) for c, channel in zip(base, lit))
    return _raster(size, mesh, screen, depth, shade)


def _albedo_panel(size: int, result: BakeResult) -> list[list[RGB]]:
    tex_h = size * 3 // 4
    rows: list[list[RGB]] = [[EMPTY for _ in range(size)] for _ in range(size)]
    texture = result.mesh.texture
    for y in range(tex_h):
        for x in range(size):
            if texture is None:
                rows[y][x] = (68, 74, 88) if (x // 8 + y // 8) % 2 else (104, 112, 130)
            else:
                rows[y][x] = _sample(texture, x / size, y / tex_h)
    palette = result.palette or [(0, 0, 0)]
    swatches = max(1, min(len(palette), size))
    for i in range(swatches):
        x0 = i * size // swatches
        x1 = (i + 1) * size // swatches
        for y in range(tex_h, size):
            for x in range(x0, x1):
                rows[y][x] = palette[i]
    return rows


def _summary_panel(size: int, result: BakeResult) -> list[list[RGB]]:
    rows: list[list[RGB]] = [[EMPTY for _ in range(size)] for _ in range(size)]
    rep = result.report
    dkc = rep.get("dkc_snes") or {}
    fields = [
        f"PRESET {rep.get('preset', '?')}",
        f"TRIS {rep.get('tris', 0)}/{rep.get('max_tris', 0)}",
        f"TEX {rep.get('tex_width', 0)}x{rep.get('tex_height', 0)}",
        f"TMEM {rep.get('tex_bytes', 0)}B",
        f"COLORS {rep.get('used_colors', 0)}",
        f"DITHER {rep.get('dither', '?')}",
        f"CHR {dkc.get('chr_bytes', 0)}B",
        f"STATUS: {'PASS' if rep.get('ok') else 'FAIL'}",
    ]
    step = 8 if size < 128 else 16
    for i, text in enumerate(fields):
        colour = (GREEN if rep.get("ok") else RED) if text.startswith("STATUS") else FG
        _label(rows, text.upper(), 2, i * step, size - 4, colour, nowrap=True)
        if i * step + 7 < size:
            rows[i * step + 7] = [(24, 30, 44) for _ in range(size)]
    if not rep.get("ok"):
        for y in range(size - 3, size):
            for x in range(size):
                rows[y][x] = RED
    return rows


def render_mesh_contact_sheet(result: BakeResult, out_path: Path,
                              panel_size: int = 160) -> Path:
    """Render the six diagnostics atomically and return the output path."""
    if type(panel_size) is not int or not 64 <= panel_size <= 512:
        raise ValueError(f"panel_size must be an integer in [64, 512]: {panel_size!r}")
    sheet_w = 2 * panel_size + 3 * PAD
    sheet_h = 3 * (panel_size + LABEL_H) + 4 * PAD
    if sheet_w > 1365 or sheet_h > 4096:
        raise ValueError(f"contact sheet {sheet_w}x{sheet_h} exceeds PNG row or height limit")
    screen_points, screen, depth = _project(result.mesh, panel_size)
    panels = (
        _wire_panel(panel_size, result.mesh, screen, depth),
        _normal_panel(panel_size, result.mesh, screen, depth),
        _albedo_panel(panel_size, result),
        _ao_panel(panel_size, result.mesh, screen, depth),
        _retro_panel(panel_size, result, screen, depth),
        _summary_panel(panel_size, result),
    )
    rows: list[list[RGB]] = [[BG for _ in range(sheet_w)] for _ in range(sheet_h)]
    for i, panel in enumerate(panels):
        x0 = PAD + (i % 2) * (panel_size + PAD)
        y0 = PAD + (i // 2) * (panel_size + LABEL_H + PAD)
        for y, row in enumerate(panel):
            rows[y0 + y][x0:x0 + panel_size] = row
        _label(rows, LABELS[i], x0, y0 + panel_size + 3, panel_size)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(f".{out_path.name}.tmp.{os.getpid()}")
    tmp.write_bytes(encode_png_rgb(rows))
    os.replace(tmp, out_path)
    return out_path
