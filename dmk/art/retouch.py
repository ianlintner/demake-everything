"""Pure-stdlib sparse retouch diffs so manual sprite/CHR polish survives re-bakes.

Adapted from DeadInternetStudios/wet-pixels (retouch.py): records exact
``[x, y, before_rgba_hex, after_rgba_hex]`` stamps against a base render, reapplies
them cleanly onto regenerated frames without mutating the base, and reports any
pixel conflicts plus a 3-panel visual conflict sheet.
"""
from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any

from dmk.art.palettes import RGB, RGBA
from dmk.art.qa import RGBAGrid, normalize_rgba_grid
from dmk.art.render import RenderBuffers

SCHEMA_VERSION = 1


def rgba_to_hex(px: RGBA) -> str:
    return "#{:02X}{:02X}{:02X}{:02X}".format(*px)


def hex_to_rgba(value: str) -> RGBA:
    text = value[1:] if value.startswith("#") else value
    if len(text) == 6:
        r, g, b = bytes.fromhex(text)
        return (r, g, b, 255)
    if len(text) == 8:
        r, g, b, a = bytes.fromhex(text)
        return (r, g, b, a)
    raise ValueError(f"bad RGBA hex color: {value!r}")


def _fingerprint_frames(frames: Sequence[RGBAGrid]) -> str:
    digest = hashlib.sha256()
    for frame in frames:
        h = len(frame)
        w = len(frame[0]) if h else 0
        digest.update(f"{w}x{h}:".encode("ascii"))
        buf = bytearray()
        for row in frame:
            for r, g, b, a in row:
                buf.extend((r, g, b, a))
        digest.update(buf)
    return digest.hexdigest()


@dataclass(frozen=True)
class RetouchPixel:
    x: int
    y: int
    before: RGBA
    after: RGBA


@dataclass(frozen=True)
class FrameRetouch:
    frame: int
    pixels: tuple[RetouchPixel, ...]


@dataclass(frozen=True)
class RetouchConflict:
    frame: int
    at: tuple[int, int]
    under: RGBA
    new: RGBA
    artist: RGBA


@dataclass(frozen=True)
class RetouchPatch:
    """Serializable sparse pixel retouch layer anchored to a frame layout."""

    schema: int
    width: int
    height: int
    frame_count: int
    source_fingerprint: str
    edits: tuple[FrameRetouch, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "layout": {
                "size": [self.width, self.height],
                "frames": self.frame_count,
            },
            "source": self.source_fingerprint,
            "edits": [
                {
                    "frame": edit.frame,
                    "pixels": [
                        [p.x, p.y, rgba_to_hex(p.before), rgba_to_hex(p.after)]
                        for p in edit.pixels
                    ],
                }
                for edit in self.edits
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RetouchPatch:
        if not isinstance(data, dict) or data.get("schema") != SCHEMA_VERSION:
            raise ValueError(f"Expected retouch schema version {SCHEMA_VERSION}")
        layout = data.get("layout")
        if not isinstance(layout, dict):
            raise ValueError("Missing retouch layout")
        size = layout.get("size")
        frame_count = layout.get("frames")
        if (
            not isinstance(size, list)
            or len(size) != 2
            or any(type(v) is not int or v < 1 for v in size)
            or type(frame_count) is not int
            or frame_count < 1
        ):
            raise ValueError("Invalid retouch layout dimensions")
        raw_edits = data.get("edits")
        if not isinstance(raw_edits, list):
            raise ValueError("Retouch edits must be a list")
        edits: list[FrameRetouch] = []
        for entry in raw_edits:
            if not isinstance(entry, dict) or type(entry.get("frame")) is not int:
                raise ValueError("Invalid retouch frame entry")
            raw_pixels = entry.get("pixels")
            if not isinstance(raw_pixels, list):
                raise ValueError("Retouch pixels must be a list")
            pixels: list[RetouchPixel] = []
            for p in raw_pixels:
                if not isinstance(p, (list, tuple)) or len(p) != 4:
                    raise ValueError("Retouch pixel must be [x, y, before, after]")
                x, y, before, after = p
                if type(x) is not int or type(y) is not int:
                    raise ValueError("Retouch coordinates must be integers")
                pixels.append(RetouchPixel(x, y, hex_to_rgba(before), hex_to_rgba(after)))
            edits.append(FrameRetouch(entry["frame"], tuple(pixels)))
        return cls(
            schema=SCHEMA_VERSION,
            width=size[0],
            height=size[1],
            frame_count=frame_count,
            source_fingerprint=str(data.get("source", "")),
            edits=tuple(edits),
        )


def save_retouch(path: Path | str, patch: RetouchPatch) -> Path:
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(patch.to_dict(), indent=2) + "\n", encoding="utf-8")
    return dest


def load_retouch(path: Path | str) -> RetouchPatch:
    return RetouchPatch.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def diff_frames(
    base_frames: Sequence[Any],
    edited_frames: Sequence[Any],
    *,
    transparent_rgb: RGB | None = None,
) -> RetouchPatch:
    """Compute a sparse retouch patch between base and artist-edited frames."""
    if not base_frames or len(base_frames) != len(edited_frames):
        raise ValueError("base_frames and edited_frames must be nonempty and equal length")
    bases = [normalize_rgba_grid(f, transparent_rgb=transparent_rgb) for f in base_frames]
    edits_grids = [normalize_rgba_grid(f, transparent_rgb=transparent_rgb) for f in edited_frames]

    height = len(bases[0])
    width = len(bases[0][0]) if height else 0
    if width < 1 or height < 1:
        raise ValueError("Frames must be non-empty")

    frame_edits: list[FrameRetouch] = []
    for idx, (src, dst) in enumerate(zip(bases, edits_grids)):
        if len(src) != height or len(src[0]) != width or len(dst) != height or len(dst[0]) != width:
            raise ValueError(f"Frame {idx} dimensions do not match {width}x{height}")
        pixels: list[RetouchPixel] = []
        for y in range(height):
            for x in range(width):
                before = src[y][x]
                after = dst[y][x]
                if before != after:
                    pixels.append(RetouchPixel(x, y, before, after))
        if pixels:
            frame_edits.append(FrameRetouch(idx, tuple(pixels)))

    return RetouchPatch(
        schema=SCHEMA_VERSION,
        width=width,
        height=height,
        frame_count=len(bases),
        source_fingerprint=_fingerprint_frames(bases),
        edits=tuple(frame_edits),
    )


def apply_retouch(
    base_frames: Sequence[Any],
    patch: RetouchPatch,
    *,
    transparent_rgb: RGB | None = None,
) -> tuple[list[RGBAGrid], list[RetouchConflict]]:
    """Reapply sparse retouch edits to regenerated frames without mutating inputs."""
    bases = [normalize_rgba_grid(f, transparent_rgb=transparent_rgb) for f in base_frames]
    if len(bases) != patch.frame_count:
        raise ValueError(
            f"Frame count changed ({patch.frame_count} -> {len(bases)}); re-register retouch"
        )
    height = len(bases[0])
    width = len(bases[0][0]) if height else 0
    if (width, height) != (patch.width, patch.height):
        raise ValueError(
            f"Frame size changed ({patch.width}x{patch.height} -> {width}x{height}); re-register retouch"
        )

    out = deepcopy(bases)
    conflicts: list[RetouchConflict] = []
    seen: set[tuple[int, int, int]] = set()

    for edit in patch.edits:
        if not (0 <= edit.frame < patch.frame_count):
            raise ValueError(f"Retouch frame index out of range: {edit.frame}")
        grid = out[edit.frame]
        for px in edit.pixels:
            if not (0 <= px.x < width and 0 <= px.y < height):
                raise ValueError(f"Retouch coordinate ({px.x}, {px.y}) outside {width}x{height}")
            key = (edit.frame, px.x, px.y)
            if key in seen:
                raise ValueError(f"Duplicate retouch location at frame {edit.frame} ({px.x}, {px.y})")
            seen.add(key)
            current = grid[px.y][px.x]
            if current not in (px.before, px.after):
                conflicts.append(
                    RetouchConflict(
                        frame=edit.frame,
                        at=(px.x, px.y),
                        under=px.before,
                        new=current,
                        artist=px.after,
                    )
                )
            grid[px.y][px.x] = px.after
    return out, conflicts


def apply_retouch_to_buffers(
    buffers: RenderBuffers,
    patch: RetouchPatch,
    *,
    retouch_material: str = "retouch",
) -> tuple[RenderBuffers, list[RetouchConflict]]:
    """Apply a single-frame RetouchPatch to a RenderBuffers copy before pack_render()."""
    if patch.frame_count != 1:
        raise ValueError("apply_retouch_to_buffers expects a single-frame RetouchPatch")
    frames_out, conflicts = apply_retouch([buffers], patch)
    patched = deepcopy(buffers)
    grid = frames_out[0]
    fg_count = 0
    for y in range(patched.height):
        for x in range(patched.width):
            r, g, b, a = grid[y][x]
            if a == 0:
                patched.materials[y][x] = None
                patched.rgb[y][x] = patched.bg_color
                br, bg, bb = patched.bg_color
                patched.grayscale[y][x] = int(0.299 * br + 0.587 * bg + 0.114 * bb)
            else:
                if patched.materials[y][x] is None:
                    patched.materials[y][x] = retouch_material
                patched.rgb[y][x] = (r, g, b)
                patched.grayscale[y][x] = int(0.299 * r + 0.587 * g + 0.114 * b)
                fg_count += 1
    patched.foreground_count = fg_count
    return patched, conflicts


def _composite_over(px: RGBA, bg: RGB) -> RGB:
    r, g, b, a = px
    if a >= 255:
        return (r, g, b)
    if a <= 0:
        return bg
    inv = 255 - a
    return (
        (r * a + bg[0] * inv) // 255,
        (g * a + bg[1] * inv) // 255,
        (b * a + bg[2] * inv) // 255,
    )


def render_conflict_sheet(
    base_frames: Sequence[Any],
    candidate_frames: Sequence[Any],
    conflicts: Sequence[RetouchConflict],
    *,
    scale: int = 2,
    transparent_rgb: RGB | None = None,
) -> list[list[RGB]]:
    """Render a 3-panel RGB sheet (base | retouched | conflict markers) for encode_png_rgb."""
    if scale < 1:
        raise ValueError("scale must be >= 1")
    bases = [normalize_rgba_grid(f, transparent_rgb=transparent_rgb) for f in base_frames]
    cands = [normalize_rgba_grid(f, transparent_rgb=transparent_rgb) for f in candidate_frames]
    grouped: dict[int, list[tuple[int, int]]] = {}
    for c in conflicts:
        grouped.setdefault(c.frame, []).append(c.at)
    if not grouped:
        raise ValueError("No conflicts to render")

    rows_data = list(grouped.items())[:24]
    h = len(bases[0])
    w = len(bases[0][0])
    bg: RGB = (36, 34, 52)
    panel_bg: RGB = (17, 22, 39)
    mask_fg: RGB = (105, 100, 119)
    marker: RGB = (255, 115, 74)

    out_w = 3 * w + 8
    out_h = len(rows_data) * (h + 2)
    canvas: list[list[RGB]] = [[bg for _ in range(out_w)] for _ in range(out_h)]

    for row_idx, (frame_idx, points) in enumerate(rows_data):
        y0 = row_idx * (h + 2) + 1
        base = bases[frame_idx]
        cand = cands[frame_idx]
        point_set = set(points)
        for y in range(h):
            for x in range(w):
                canvas[y0 + y][1 + x] = _composite_over(base[y][x], bg)
                canvas[y0 + y][1 + (w + 3) + x] = _composite_over(cand[y][x], bg)
                if (x, y) in point_set:
                    canvas[y0 + y][1 + 2 * (w + 3) + x] = marker
                elif base[y][x][3] > 0:
                    canvas[y0 + y][1 + 2 * (w + 3) + x] = mask_fg
                else:
                    canvas[y0 + y][1 + 2 * (w + 3) + x] = panel_bg

    if scale == 1:
        return canvas
    scaled: list[list[RGB]] = []
    for row in canvas:
        stretched = [px for px in row for _ in range(scale)]
        for _ in range(scale):
            scaled.append(list(stretched))
    return scaled
