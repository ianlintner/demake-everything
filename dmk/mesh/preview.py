"""Pure-stdlib six-panel contact sheet for baked retro meshes.

All 3D panels share one deterministic software rasteriser and 3/4 view.
Only stdlib and public dmk rendering helpers are used.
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


# FONT_5X7 lacks '?'; a visible fallback keeps report text readable and crash-free.
QUERY_GLYPH = ("#####", "    #", "   # ", "  #  ", "  #  ", "     ", "  #  ")

def _glyph(ch: str) -> tuple[str, ...]:
    """Glyph pattern lookup with a visible '?' fallback."""
    return QUERY_GLYPH if ch == "?" else FONT_5X7.get(ch, FONT_5X7[" "])

def _glyph_bounds(ch: str) -> tuple[int, int]:
    """Inclusive left/right ink columns of a 5x7 glyph (both margins trimmed)."""
    rows = _glyph(ch)
    filled = [x for x in range(5) if any(row[x] == "#" for row in rows)]
    return (filled[0], filled[-1]) if filled else (0, -1)

def _text_width(text: str) -> int:
    if not text:
        return 0
    bounds = [_glyph_bounds(c) for c in text]
    total = 0
    for i, (left, right) in enumerate(bounds):
        if right < left:
            total += 1
            continue
        total += right - left + 1 + (max(1, left - bounds[i - 1][1]) if i else 0)
    return total

def _wrap(text: str, width: int, max_lines: int) -> list[str]:
    """Word-wrap on real whitespace; no glyph compression (space is ink-free)."""
    lines: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}" if line else word
        if _text_width(candidate) <= width or not line:
            line = candidate
        else:
            lines.append(line)
            line = word
    lines.append(line)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
    return lines

def _label(rows: list[list[RGB]], label: str, x0: int, y0: int, width: int,
           colour: RGB = FG, max_lines: int = 2) -> None:
    """Draw up to two intact 7px lines inside 16px bands; never compress glyphs."""
    for row, text in enumerate(_wrap(label.upper(), width, max_lines)):
        base_y = y0 + row * 8
        if base_y + 7 > len(rows):
            break
        pos = 0
        for i, ch in enumerate(text):
            left, right = _glyph_bounds(ch)
            if right < left:
                pos += 1
                continue
            pattern = _glyph(ch)
            if i:
                prev_right = _glyph_bounds(text[i - 1])[1]
                pos += max(1, left - prev_right)
            for gx in range(left, right + 1):
                px = x0 + pos + gx - left
                if px >= x0 + width:
                    break
                for gy in range(7):
                    if pattern[gy][gx] == "#":
                        rows[base_y + gy][px] = colour
            pos += right - left + 1

def _project(mesh: MeshData, size: int) -> tuple[list[tuple[float, float, float]],
                                                 list[tuple[float, float]], list[float]]:
    """Fit the ROTATED projected XY bounds in one aspect-preserving scale."""
    lo, hi = mesh.bounds()
    center = tuple((a + b) * .5 for a, b in zip(lo, hi))
    yaw, pitch = math.radians(35), math.radians(20)
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    points: list[tuple[float, float, float]] = []
    for p in mesh.positions:
        x, y, z = (v - c for v, c in zip(p, center))
        rx = x * cy + z * sy
        rz = z * cy - x * sy
        ry = y * cp - rz * sp
        points.append((rx, y * sp + rz * cp, ry))
    xs = [p[0] for p in points]
    ys = [p[2] for p in points]
    # Relative floor keeps sub-unit meshes scale-invariant.
    extent = max(abs(v) for p in mesh.positions for v in p) or 1.
    epsilon = extent * 1e-12
    span_x = max(max(xs) - min(xs), epsilon)
    span_y = max(max(ys) - min(ys), epsilon)
    inset = 4
    usable = max(1, size - 2 * inset)
    scale = usable / max(span_x, span_y)
    draw_w, draw_h = span_x * scale, span_y * scale
    ox = (size - draw_w) * .5 - min(xs) * scale
    oy = (size - draw_h) * .5 + max(ys) * scale
    screen = [(ox + rx * scale, oy - ry * scale) for rx, _, ry in points]
    depth = [p[1] for p in points]
    return points, screen, depth

def _raster(size: int, mesh: MeshData, screen: list[tuple[float, float]],
            depth: list[float], shade) -> list[list[RGB]]:
    rows: list[list[RGB]] = [[EMPTY for _ in range(size)] for _ in range(size)]
    zbuf: list[list[float]] = [[-math.inf] * size for _ in range(size)]
    for face in mesh.indices:
        a, b, c = face
        ax, ay, bx, by, cx, cy = (*screen[a], *screen[b], *screen[c])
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
                # Camera at +Z: larger camera-space z is nearer (as in bake.py).
                if z <= zbuf[py][px]:
                    continue
                zbuf[py][px] = z
                rows[py][px] = shade(face, (w0, w1, w2))
    return rows

def _line(rows: list[list[RGB]], p: tuple[float, float], q: tuple[float, float],
          colour: RGB) -> None:
    """Integer Bresenham between rounded (integer-snapped) screen vertices."""
    x, y = round(p[0]), round(p[1])
    x1, y1 = round(q[0]), round(q[1])
    dx, dy = abs(x1 - x), abs(y1 - y)
    sx = 1 if x < x1 else -1
    sy = 1 if y < y1 else -1
    err, height, width = dx - dy, len(rows), len(rows[0])
    while True:
        if 0 <= x < width and 0 <= y < height:
            rows[y][x] = colour
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x += sx
        if e2 < dx:
            err += dx
            y += sy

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
    """Interpolated COLOR_0 only: no second depth-based darkening factor."""
    colors = mesh.colors or [(255, 255, 255, 255)] * mesh.vertex_count

    def shade(face, weights):
        total = sum(weights) or 1.
        return tuple(round(sum(w / total * colors[i][axis] for w, i in zip(weights, face)))
                     for axis in range(3))
    return _raster(size, mesh, screen, depth, shade)


def _sample(texture: TextureImage, u: float, v: float) -> RGB:
    x = int(u * texture.width) % texture.width
    y = int(v * texture.height) % texture.height
    return texture.pixels[y][x]


def _sample_3point(texture: TextureImage, u: float, v: float) -> RGB:
    """N64 3-point filter: triangle-interpolated texels on a half-texel grid."""
    w, h = texture.width, texture.height
    sx, sy = u * w - .5, v * h - .5
    tx, ty = math.floor(sx), math.floor(sy)
    fx, fy = sx - tx, sy - ty
    px = (texture.pixels[ty % h][tx % w], texture.pixels[ty % h][(tx + 1) % w],
          texture.pixels[(ty + 1) % h][tx % w], texture.pixels[(ty + 1) % h][(tx + 1) % w])
    if fx + fy <= 1.:
        weights = (1. - fx - fy, fx, fy, 0.)
    else:
        weights = (0., 1. - fy, 1. - fx, fx + fy - 1.)
    return tuple(_clamp(sum(a * c[axis] for a, c in zip(weights, px)))
                 for axis in range(3))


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
    colors = mesh.colors or [(255, 255, 255, 255)] * mesh.vertex_count
    if result.preset.affine_uv:
        # PS1: snap screen vertices to integers BEFORE rasterising, so coverage
        # and affine UV interpolation use the same integer lattice.
        screen = [(round(x), round(y)) for x, y in screen]

    def shade(face, weights):
        lit = tuple(sum(w * colors[i][axis] for w, i in zip(weights, face)) / 255.
                    for axis in range(3))
        u = sum(w * mesh.uvs[i][0] for w, i in zip(weights, face))
        v = sum(w * mesh.uvs[i][1] for w, i in zip(weights, face))
        if texture is None:
            # Untextured panels modulate COLOR_0 by white: no checkerboard.
            base = (255, 255, 255)
        else:
            sampler = (_sample_3point if result.preset.filter_mode == "n64_3point"
                       else _sample)
            base = sampler(texture, u, v)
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
    # Downsample the whole palette so no entries are silently dropped.
    for x in range(size):
        colour = palette[min(len(palette) - 1, x * len(palette) // size)]
        for y in range(tex_h, size):
            rows[y][x] = colour
    return rows


def _summary_panel(size: int, result: BakeResult) -> list[list[RGB]]:
    rows: list[list[RGB]] = [[EMPTY for _ in range(size)] for _ in range(size)]
    rep = result.report
    dkc = rep.get("dkc_snes") or {}
    small = size < 128
    tris = f"TRIS {rep.get('tris', 0)}/{rep.get('max_tris', 0)}"
    if _text_width(tris.upper()) > size - (4 if size >= 128 else 0):
        tris = f"T{rep.get('tris', 0)}/{rep.get('max_tris', 0)}"
    fields = [
        f"PRESET {rep.get('preset', '?')}", tris,
        f"TEX {rep.get('tex_width', 0)}x{rep.get('tex_height', 0)}",
        f"TMEM {rep.get('tex_bytes', 0)}B",
        (f"C{rep.get('used_colors', 0)} CHR{dkc.get('chr_bytes', 0)}"
         if small else f"COLORS {rep.get('used_colors', 0)}"),
        f"DITHER {rep.get('dither', '?')}",
    ]
    if not small:
        fields.append(f"CHR {dkc.get('chr_bytes', 0)}B")
    fields.append(f"STATUS: {'PASS' if rep.get('ok') else 'FAIL'}")
    step = 8 if small else 16
    text_x, text_w = (0, size) if small else (2, size - 4)
    lines: list[str] = []
    for field in fields:
        lines.extend(_wrap(field.upper(), text_w, 8 - len(lines)))
    # STATUS is appended last; truncation would silently hide pass/fail.
    if not lines or not lines[-1].startswith("STATUS"):
        raise ValueError("summary panel cannot fit STATUS in 8 lines")
    for i, text in enumerate(lines[:8]):
        colour = (GREEN if rep.get("ok") else RED) if text.startswith("STATUS") else FG
        _label(rows, text, text_x, i * step, text_w, colour)
        # Row 7 is the gap between 7px lines; painting there never covers glyphs.
        sep = i * step + 7
        if sep + 7 < size and i + 1 < len(lines):
            rows[sep] = [(24, 30, 44) for _ in range(size)]
    return rows


def _publish(path: Path, data: bytes) -> None:
    """Guarded exclusive staging: never follow a destination symlink."""
    path = Path(path)
    fd = os.open(path.parent.resolve(), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            old = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
            if old.st_mode & 0o170000 != 0o100000 or old.st_uid != os.geteuid():
                raise ValueError("expected a regular owned output file")
            mode = old.st_mode & 0o600
        except FileNotFoundError:
            mode = 0o600
        tmp = ".mesh-preview-" + os.urandom(16).hex()
        try:
            staged = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
            with os.fdopen(staged, "wb") as dest:
                dest.write(data)
                os.fchmod(dest.fileno(), mode)
            os.replace(tmp, path.name, src_dir_fd=fd, dst_dir_fd=fd)
        except BaseException:
            os.unlink(tmp, dir_fd=fd)
            raise
    finally:
        os.close(fd)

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
        _label(rows, LABELS[i], x0, y0 + panel_size, panel_size)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    _publish(out_path, encode_png_rgb(rows))
    return out_path
