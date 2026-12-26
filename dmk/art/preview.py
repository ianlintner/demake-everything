"""Pure-stdlib diagnostic contact sheet renderer (ART-FORGE ticket 3).

Six fixed panels (normals, lit+edges, packed target, grayscale, depth, tile
reuse) are laid out on one PNG.  No Pillow, no numpy: pixels are assembled as
RGB rows and encoded with dmk.art.render.encode_png_rgb.
"""
from __future__ import annotations

import os
from pathlib import Path

from dmk.art.pack import PackedArtifact
from dmk.art.render import RenderBuffers, encode_png_rgb

RGB = tuple[int, int, int]
PAD = 12
LABEL_H = 16
BG = (14, 17, 23)
FG = (232, 237, 242)
CYAN = (56, 210, 230)
AMBER = (244, 172, 64)
GREEN = (144, 206, 108)
EMPTY = (16, 20, 32)

# 5x7 glyphs copied verbatim from showcases/blockcraft-gb/tools/gen_tiles.py
# (FONT_5X7), restricted to the printable labels used by the contact sheet.
FONT_5X7: dict[str, list[str]] = {
    ' ': ['.....', '.....', '.....', '.....', '.....', '.....', '.....'],
    'A': ['.###.', '#...#', '#...#', '#####', '#...#', '#...#', '#...#'],
    'B': ['####.', '#...#', '#...#', '####.', '#...#', '#...#', '####.'],
    'C': ['.###.', '#...#', '#....', '#....', '#....', '#...#', '.###.'],
    'D': ['####.', '#...#', '#...#', '#...#', '#...#', '#...#', '####.'],
    'E': ['#####', '#....', '#....', '####.', '#....', '#....', '#####'],
    'F': ['#####', '#....', '#....', '####.', '#....', '#....', '#....'],
    'G': ['.###.', '#...#', '#....', '#..##', '#...#', '#...#', '.###.'],
    'H': ['#...#', '#...#', '#...#', '#####', '#...#', '#...#', '#...#'],
    'I': ['.###.', '..#..', '..#..', '..#..', '..#..', '..#..', '.###.'],
    'J': ['..###', '...#.', '...#.', '...#.', '#..#.', '#..#.', '.##..'],
    'K': ['#...#', '#..#.', '#.#..', '##...', '#.#..', '#..#.', '#...#'],
    'L': ['#....', '#....', '#....', '#....', '#....', '#....', '#####'],
    'M': ['#...#', '##.##', '#.#.#', '#...#', '#...#', '#...#', '#...#'],
    'N': ['#...#', '##..#', '#.#.#', '#..##', '#...#', '#...#', '#...#'],
    'O': ['.###.', '#...#', '#...#', '#...#', '#...#', '#...#', '.###.'],
    'P': ['####.', '#...#', '#...#', '####.', '#....', '#....', '#....'],
    'Q': ['.###.', '#...#', '#...#', '#...#', '#.#.#', '#..#.', '.##.#'],
    'R': ['####.', '#...#', '#...#', '####.', '#.#..', '#..#.', '#...#'],
    'S': ['.####', '#....', '#....', '.###.', '....#', '....#', '####.'],
    'T': ['#####', '..#..', '..#..', '..#..', '..#..', '..#..', '..#..'],
    'U': ['#...#', '#...#', '#...#', '#...#', '#...#', '#...#', '.###.'],
    'V': ['#...#', '#...#', '#...#', '#...#', '.#.#.', '.#.#.', '..#..'],
    'W': ['#...#', '#...#', '#...#', '#...#', '#.#.#', '##.##', '#...#'],
    'X': ['#...#', '#...#', '.#.#.', '..#..', '.#.#.', '#...#', '#...#'],
    'Y': ['#...#', '#...#', '.#.#.', '..#..', '..#..', '..#..', '..#..'],
    'Z': ['#####', '....#', '...#.', '..#..', '.#...', '#....', '#####'],
    '0': ['.###.', '#...#', '#..##', '#.#.#', '##..#', '#...#', '.###.'],
    '1': ['..#..', '.##..', '..#..', '..#..', '..#..', '..#..', '.###.'],
    '2': ['.###.', '#...#', '....#', '..##.', '.#...', '#....', '#####'],
    '3': ['.###.', '#...#', '....#', '..##.', '....#', '#...#', '.###.'],
    '4': ['...#.', '..##.', '.#.#.', '#..#.', '#####', '...#.', '...#.'],
    '5': ['#####', '#....', '####.', '....#', '....#', '#...#', '.###.'],
    '6': ['.###.', '#....', '####.', '#...#', '#...#', '#...#', '.###.'],
    '7': ['#####', '....#', '...#.', '..#..', '.#...', '.#...', '.#...'],
    '8': ['.###.', '#...#', '#...#', '.###.', '#...#', '#...#', '.###.'],
    '9': ['.###.', '#...#', '#...#', '.####', '....#', '...#.', '.##..'],
    '.': ['.....', '.....', '.....', '.....', '.....', '.....', '..#..'],
    ':': ['.....', '..#..', '.....', '.....', '.....', '..#..', '.....'],
    '/': ['....#', '...#.', '...#.', '..#..', '.#...', '.#...', '#....'],
    '-': ['.....', '.....', '.....', '#####', '.....', '.....', '.....'],
    '+': ['.....', '..#..', '..#..', '#####', '..#..', '..#..', '.....'],
    '(': ['..#..', '.#...', '#....', '#....', '#....', '.#...', '..#..'],
    ')': ['..#..', '...#.', '....#', '....#', '....#', '...#.', '..#..'],
    '=': ['.....', '.....', '#####', '.....', '#####', '.....', '.....'],
    '_': ['.....', '.....', '.....', '.....', '.....', '.....', '#####'],
    '%': ['##..#', '##.#.', '...#.', '..#..', '.#...', '.#.##', '#..##'],
    '*': ['..#..', '#.#.#', '.###.', '#####', '.###.', '#.#.#', '..#..'],
    '#': ['.#.#.', '#####', '.#.#.', '.#.#.', '#####', '.#.#.', '.....'],
    '@': ['.###.', '#...#', '#.###', '#.#.#', '#.###', '#....', '.###.'],
    '░': ['#...#', '..#..', '#...#', '..#..', '#...#', '..#..', '#...#'],
    '▒': ['#.#.#', '.#.#.', '#.#.#', '.#.#.', '#.#.#', '.#.#.', '#.#.#'],
    '▓': ['##.##', '.###.', '##.##', '.###.', '##.##', '.###.', '##.##'],
    '█': ['#####', '#####', '#####', '#####', '#####', '#####', '#####'],
}

LABELS = (
    "1. NORMALS", "2. LIT + EDGES", "3. TARGET PACKED",
    "4. GRAYSCALE CHECK", "5. DEPTH BUFFER", "6. TILE REUSE",
)


def _clamp(value: float) -> int:
    return max(0, min(255, int(value)))


def _mix(a: RGB, b: RGB, t: float) -> RGB:
    return (_clamp(a[0] + (b[0] - a[0]) * t),
            _clamp(a[1] + (b[1] - a[1]) * t),
            _clamp(a[2] + (b[2] - a[2]) * t))


def _normals_panel(buffers: RenderBuffers, scale: int) -> list[list[RGB]]:
    rows: list[list[RGB]] = []
    for y in range(buffers.height):
        row: list[RGB] = []
        for x in range(buffers.width):
            n = buffers.normals[y][x]
            if n is None:
                row.append(EMPTY)
            else:
                encoded = tuple(_clamp((v * 0.5 + 0.5) * 255) for v in n)
                row.append((encoded[0], encoded[1], encoded[2]))
        expanded = [px for px in row for _ in range(scale)]
        for _ in range(scale):
            rows.append(list(expanded))
    return rows


def _depth_panel(buffers: RenderBuffers, scale: int) -> list[list[RGB]]:
    depths = [d for row in buffers.depth for d in row if d is not None]
    d_min, d_max = (min(depths), max(depths)) if depths else (0.0, 0.0)
    span = d_max - d_min
    rows: list[list[RGB]] = []
    for y in range(buffers.height):
        row: list[RGB] = []
        for x in range(buffers.width):
            d = buffers.depth[y][x]
            if d is None:
                row.append(EMPTY)
            else:
                v = 128 if span == 0 else _clamp((d - d_min) * 255 / span)
                row.append((v, v, v))
        expanded = [px for px in row for _ in range(scale)]
        for _ in range(scale):
            rows.append(list(expanded))
    return rows


def _simple_panel(source: list[list[RGB]], scale: int) -> list[list[RGB]]:
    rows: list[list[RGB]] = []
    for row in source:
        expanded = [px for px in row for _ in range(scale)]
        for _ in range(scale):
            rows.append(list(expanded))
    return rows


def _gray_panel(buffers: RenderBuffers, scale: int) -> list[list[RGB]]:
    return _simple_panel([[ (v, v, v) for v in row]
                          for row in buffers.grayscale], scale)


def _text_layout(packed: PackedArtifact, pw: int, ph: int
                 ) -> tuple[int, int, int, int, list[str]]:
    cols, rows = packed.width, packed.height
    cell_w = max(1, pw // cols)
    cell_h = max(1, ph // rows)
    ox = max(0, (pw - cols * cell_w) // 2)
    oy = max(0, (ph - rows * cell_h) // 2)
    lines = packed.text_grid.splitlines() if packed.text_grid else []
    return cell_w, cell_h, ox, oy, lines


def _draw_glyph(rows: list[list[RGB]], ch: str, x0: int, y0: int,
                cw: int, ch_h: int, colour: RGB, pw: int, ph: int) -> None:
    pattern = FONT_5X7.get(ch, FONT_5X7[" "])
    for gy, bits in enumerate(pattern):
        for gx, bit in enumerate(bits):
            if bit != "#":
                continue
            x_start = x0 + (gx * cw) // 5
            x_end = x0 + ((gx + 1) * cw) // 5
            y_start = y0 + (gy * ch_h) // 7
            y_end = y0 + ((gy + 1) * ch_h) // 7
            for py in range(max(0, y_start), min(ph, y_end)):
                for px in range(max(0, x_start), min(pw, x_end)):
                    rows[py][px] = colour


def _draw_cell(rows: list[list[RGB]], x0: int, y0: int, cw: int, ch_h: int,
               colour: RGB, pw: int, ph: int) -> None:
    for py in range(max(0, y0), min(ph, y0 + ch_h)):
        for px in range(max(0, x0), min(pw, x0 + cw)):
            rows[py][px] = colour


def _draw_border(rows: list[list[RGB]], x0: int, y0: int, cw: int, ch_h: int,
                 colour: RGB, pw: int, ph: int) -> None:
    for py in range(max(0, y0), min(ph, y0 + ch_h)):
        for px in range(max(0, x0), min(pw, x0 + cw)):
            if py in (y0, y0 + ch_h - 1) or px in (x0, x0 + cw - 1):
                rows[py][px] = colour


def _text_packed_panel(packed: PackedArtifact, pw: int, ph: int
                       ) -> list[list[RGB]]:
    rows: list[list[RGB]] = [[BG for _ in range(pw)] for _ in range(ph)]
    cw, ch_h, ox, oy, lines = _text_layout(packed, pw, ph)
    ramp = " ░▒▓█" if packed.encoding == "cp437" else " .:-=+*#%@"
    for cy, line in enumerate(lines):
        for cx, ch in enumerate(line):
            x0, y0 = ox + cx * cw, oy + cy * ch_h
            if cw >= 5 and ch_h >= 7:
                _draw_glyph(rows, ch, x0, y0, cw, ch_h, GREEN, pw, ph)
            elif ch != " ":
                idx = ramp.find(ch)
                t = 0.0 if idx <= 0 else idx / max(1, len(ramp) - 1)
                _draw_cell(rows, x0, y0, cw, ch_h, _mix(BG, GREEN, t), pw, ph)
    return rows


def _reuse_panel(buffers: RenderBuffers, packed: PackedArtifact,
                 scale: int) -> list[list[RGB]]:
    pw, ph = buffers.width * scale, buffers.height * scale
    if packed.format == "text_grid":
        rows = _simple_panel(buffers.rgb, scale)
        cw, ch_h, ox, oy, lines = _text_layout(packed, pw, ph)
        for cy, line in enumerate(lines):
            for cx, ch in enumerate(line):
                if ch == " ":
                    continue
                x0, y0 = ox + cx * cw, oy + cy * ch_h
                if cw < 3 or ch_h < 3:
                    _draw_cell(rows, x0, y0, cw, ch_h, CYAN, pw, ph)
                else:
                    _draw_border(rows, x0, y0, cw, ch_h, CYAN, pw, ph)
        return rows

    rows = _simple_panel(
        [[(px[0] // 3, px[1] // 3, px[2] // 3) for px in row]
         for row in packed.quantized_rgb], scale)

    if packed.format == "bitmap":
        for y in range(buffers.height):
            for x in range(buffers.width):
                if buffers.materials[y][x] is None:
                    continue
                for dy in range(scale):
                    for dx in range(scale):
                        py, px = y * scale + dy, x * scale + dx
                        rows[py][px] = _mix(rows[py][px], CYAN, 0.5)
        return rows

    seen: set[int] = set()
    for k, tile_idx in enumerate(packed.tilemap_indices):
        if packed.tile_size == 8:
            cols = buffers.width // 8
            tx, ty = k % cols, k // cols
        else:
            cell_cols = buffers.width // 16
            cell, sub = k // 4, k % 4
            cx, cy = cell % cell_cols, cell // cell_cols
            dx, dy = ((0, 0), (1, 0), (0, 1), (1, 1))[sub]
            tx, ty = cx * 2 + dx, cy * 2 + dy
        colour = AMBER if tile_idx in seen else CYAN
        seen.add(tile_idx)
        x0, y0 = tx * 8 * scale, ty * 8 * scale
        x1, y1 = min(pw, (tx + 1) * 8 * scale), min(ph, (ty + 1) * 8 * scale)
        for py in range(max(0, y0), y1):
            for px in range(max(0, x0), x1):
                if py in (y0, y1 - 1) or px in (x0, x1 - 1):
                    rows[py][px] = colour
    return rows


def _draw_label(rows: list[list[RGB]], label: str, x: int, y: int,
                width: int) -> None:
    for gy in range(7):
        py = y + gy
        if py >= len(rows):
            return
        for gx, ch in enumerate(label):
            pattern = FONT_5X7.get(ch, FONT_5X7[" "])
            for bx, bit in enumerate(pattern[gy]):
                if bit == "#":
                    px = x + gx * 6 + bx
                    if 0 <= px < x + width and px < len(rows[py]):
                        rows[py][px] = FG


def render_contact_sheet(buffers: RenderBuffers, packed: PackedArtifact,
                         out_path: Path, scale: int = 2) -> Path:
    """Render a six-panel diagnostic PNG atomically and return its path."""
    pad = PAD
    if buffers.width > (1365 - 3 * pad) // 2:
        raise ValueError(f"buffer width {buffers.width} exceeds contact sheet limit")
    if buffers.height > (4096 - 4 * pad - 3 * LABEL_H) // 3:
        raise ValueError(f"buffer height {buffers.height} exceeds contact sheet limit")
    eff_scale = max(1, min(scale,
                           (1365 - 3 * pad) // (2 * buffers.width),
                           (4096 - 4 * pad - 3 * LABEL_H) // (3 * buffers.height)))
    pw, ph = buffers.width * eff_scale, buffers.height * eff_scale
    sheet_w = 2 * pw + 3 * pad
    sheet_h = 3 * (ph + LABEL_H) + 4 * pad

    if packed.format == "text_grid":
        packed_panel = _text_packed_panel(packed, pw, ph)
    else:
        packed_panel = _simple_panel(packed.quantized_rgb, eff_scale)
    panels = (
        _normals_panel(buffers, eff_scale),
        _simple_panel(buffers.rgb, eff_scale),
        packed_panel,
        _gray_panel(buffers, eff_scale),
        _depth_panel(buffers, eff_scale),
        _reuse_panel(buffers, packed, eff_scale),
    )

    rows: list[list[RGB]] = [[BG for _ in range(sheet_w)]
                             for _ in range(sheet_h)]
    for i, panel in enumerate(panels):
        px0 = pad + (i % 2) * (pw + pad)
        py0 = pad + (i // 2) * (ph + LABEL_H + pad)
        for y, row in enumerate(panel):
            rows[py0 + y][px0:px0 + pw] = row
        _draw_label(rows, LABELS[i], px0, py0 + ph + 3, pw)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(f".{out_path.name}.tmp.{os.getpid()}")
    tmp.write_bytes(encode_png_rgb(rows))
    os.replace(tmp, out_path)
    return out_path
