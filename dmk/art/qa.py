"""Pure-stdlib sprite QA gates: style lint, connected components, and frame steadiness.

Adapted from DeadInternetStudios/wet-pixels (style.py, components.py, steady.py)
using only the Python standard library so it works directly on 2D RGB/RGBA pixel
grids and :class:`~dmk.art.render.RenderBuffers` without third-party dependencies.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from dmk.art.palettes import PaletteSpec, RGB, RGBA, hex_to_rgb

Pair = tuple[int, int]
RGBAGrid = list[list[RGBA]]

_EDGE_AXIS = {"left": 0, "top": 1, "right": 0, "bottom": 1}
_ADJACENT = ((-1, 0), (1, 0), (0, -1), (0, 1))
_DIAGONAL = _ADJACENT + ((-1, -1), (1, -1), (-1, 1), (1, 1))
_PAINTED = 1
_CLEAR = 2


def _rgb_hex(color: RGB) -> str:
    return "#{:02X}{:02X}{:02X}".format(*color)


def normalize_rgba_grid(
    image: Any,
    *,
    transparent_rgb: RGB | None = None,
) -> RGBAGrid:
    """Coerce a 2D RGB/RGBA pixel grid or RenderBuffers into a rectangular RGBA grid."""
    if hasattr(image, "rgb") and hasattr(image, "materials") and hasattr(image, "width"):
        # RenderBuffers: materials[y][x] is None for background/clear pixels.
        height = image.height
        width = image.width
        out: RGBAGrid = []
        for y in range(height):
            row: list[RGBA] = []
            for x in range(width):
                r, g, b = image.rgb[y][x]
                a = 0 if image.materials[y][x] is None else 255
                row.append((int(r), int(g), int(b), a))
            out.append(row)
        return out

    if not isinstance(image, Sequence) or isinstance(image, (str, bytes)):
        raise ValueError("image must be a 2D sequence of RGB/RGBA pixels or RenderBuffers")
    height = len(image)
    if height == 0:
        return []
    width = len(image[0])
    out = []
    for y, row in enumerate(image):
        if len(row) != width:
            raise ValueError(f"ragged pixel grid at row {y}: expected {width}, got {len(row)}")
        norm_row: list[RGBA] = []
        for px in row:
            if len(px) == 4:
                norm_row.append((int(px[0]), int(px[1]), int(px[2]), int(px[3])))
            elif len(px) == 3:
                rgb = (int(px[0]), int(px[1]), int(px[2]))
                alpha = 0 if transparent_rgb is not None and rgb == transparent_rgb else 255
                norm_row.append((rgb[0], rgb[1], rgb[2], alpha))
            else:
                raise ValueError(f"expected RGB or RGBA pixel tuple, got {px!r}")
        out.append(norm_row)
    return out


def _coerce_palette(
    palette: PaletteSpec | Sequence[RGB | str] | set[RGB] | frozenset[RGB] | None,
) -> frozenset[RGB] | None:
    if palette is None:
        return None
    if isinstance(palette, PaletteSpec):
        return frozenset(palette.colors)
    colors: set[RGB] = set()
    for entry in palette:
        if isinstance(entry, str):
            colors.add(hex_to_rgb(entry))
        else:
            colors.add((int(entry[0]), int(entry[1]), int(entry[2])))
    return frozenset(colors)


@dataclass(frozen=True)
class SpriteStyleSpec:
    """Declarative lint contract for a native-resolution pixel sprite or sheet."""

    size: Pair | None = None
    pixel_scale: int = 1
    alpha: Literal["binary", "opaque", "any"] = "binary"
    palette: PaletteSpec | Sequence[RGB | str] | frozenset[RGB] | None = None
    bounds: Mapping[str, Pair] = field(default_factory=dict)
    ground: Pair | None = None

    def __post_init__(self) -> None:
        if self.size is not None:
            w, h = self.size
            if w < 1 or h < 1:
                raise ValueError("size must have positive width and height")
        if type(self.pixel_scale) is not int or self.pixel_scale < 1:
            raise ValueError("pixel_scale must be a positive integer")
        if self.size is not None and any(dim % self.pixel_scale for dim in self.size):
            raise ValueError("pixel_scale must divide both dimensions in size")
        if self.alpha not in ("binary", "opaque", "any"):
            raise ValueError('alpha must be "binary", "opaque", or "any"')
        for edge, limits in self.bounds.items():
            if edge not in _EDGE_AXIS:
                raise ValueError(f"unknown bounds edge: {edge!r}")
            if limits[0] > limits[1] or limits[0] < 0:
                raise ValueError(f"invalid bounds range for {edge}: {limits!r}")
        if self.ground is not None and (self.ground[0] > self.ground[1] or self.ground[0] < 0):
            raise ValueError(f"invalid ground range: {self.ground!r}")


@dataclass(frozen=True)
class StyleIssue:
    """One deterministic style lint failure."""

    rule: str
    message: str
    pixel: Pair | None = None


def check_sprite_style(
    image: Any,
    spec: SpriteStyleSpec,
    *,
    transparent_rgb: RGB | None = None,
) -> list[StyleIssue]:
    """Check canvas size, integer pixel_scale purity, alpha, palette, bounds, and ground."""
    grid = normalize_rgba_grid(image, transparent_rgb=transparent_rgb)
    height = len(grid)
    width = len(grid[0]) if height else 0
    issues: dict[str, StyleIssue] = {}

    if spec.size is not None and (width, height) != spec.size:
        return [
            StyleIssue(
                "size",
                f"Expected size {spec.size[0]}x{spec.size[1]}, found {width}x{height}.",
            )
        ]

    allowed_alpha = {"binary": (0, 255), "opaque": (255,)}.get(spec.alpha)
    approved = _coerce_palette(spec.palette)
    scale = spec.pixel_scale

    min_x, min_y = width, height
    max_x, max_y = -1, -1

    for y in range(height):
        row = grid[y]
        for x in range(width):
            pixel = row[x]
            r, g, b, a = pixel
            if a > 0:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
            if allowed_alpha is not None and "alpha" not in issues and a not in allowed_alpha:
                allowed = " or ".join(str(v) for v in allowed_alpha)
                issues["alpha"] = StyleIssue(
                    "alpha", f"Found alpha {a}. Expected {allowed}.", (x, y)
                )
            if a > 0 and approved is not None and "palette" not in issues and (r, g, b) not in approved:
                issues["palette"] = StyleIssue(
                    "palette", f"{_rgb_hex((r, g, b))} is outside the approved palette.", (x, y)
                )
            if scale > 1 and "grid" not in issues:
                bx = x - (x % scale)
                by = y - (y % scale)
                origin = grid[by][bx]
                if pixel != origin and (a > 0 or origin[3] > 0):
                    issues["grid"] = StyleIssue(
                        "grid",
                        f"Mixed pixel inside {scale}x{scale} block anchored at ({bx}, {by}).",
                        (x, y),
                    )

    result = list(issues.values())
    if spec.bounds or spec.ground is not None:
        if max_x < 0:
            result.append(StyleIssue("occupancy", "Image has no occupied pixels to measure."))
        else:
            edges = {"left": min_x, "top": min_y, "right": max_x, "bottom": max_y}
            for edge, limits in spec.bounds.items():
                pos = edges[edge]
                if not limits[0] <= pos <= limits[1]:
                    result.append(
                        StyleIssue(
                            "bounds",
                            f"Occupied {edge} is {pos}. Expected {limits[0]} to {limits[1]} inclusive.",
                        )
                    )
            if spec.ground is not None:
                pos = edges["bottom"]
                if not spec.ground[0] <= pos <= spec.ground[1]:
                    result.append(
                        StyleIssue(
                            "ground",
                            f"Occupied ground row is {pos}. Expected {spec.ground[0]} to {spec.ground[1]} inclusive.",
                        )
                    )
    return result


@dataclass(frozen=True)
class SmallComponent:
    """A stray painted island or enclosed transparent pinhole."""

    kind: Literal["island", "hole"]
    at: Pair
    size: int
    bounds: tuple[int, int, int, int]  # (x, y, w, h)


@dataclass(frozen=True)
class ComponentReport:
    """Connected-region audit of an alpha mask."""

    islands: int
    holes: int
    small: tuple[SmallComponent, ...]


def _visit(mask: bytearray, start: int, width: int, height: int) -> tuple[int, int, int, int]:
    value = mask[start]
    steps = _DIAGONAL if value == _PAINTED else _ADJACENT
    bottom, left = divmod(start, width)
    right = left
    size = 0
    pending = deque([start])
    mask[start] = 0
    while pending:
        current = pending.popleft()
        y, x = divmod(current, width)
        size += 1
        if x < left:
            left = x
        if x > right:
            right = x
        if y > bottom:
            bottom = y
        for dx, dy in steps:
            nx, ny = x + dx, y + dy
            if 0 <= nx < width and 0 <= ny < height:
                idx = ny * width + nx
                if mask[idx] == value:
                    mask[idx] = 0
                    pending.append(idx)
    return size, left, right, bottom


def check_components(
    image: Any,
    *,
    threshold: int = 1,
    largest: int = 4,
    transparent_rgb: RGB | None = None,
) -> ComponentReport:
    """Count 8-connected painted islands and 4-connected enclosed transparent holes."""
    if not (1 <= threshold <= 255):
        raise ValueError("threshold must be between 1 and 255")
    if largest < 0:
        raise ValueError("largest must be a nonnegative integer")

    grid = normalize_rgba_grid(image, transparent_rgb=transparent_rgb)
    height = len(grid)
    width = len(grid[0]) if height else 0
    if not width or not height:
        return ComponentReport(islands=0, holes=0, small=())

    mask = bytearray(width * height)
    any_painted = False
    any_clear = False
    for y, row in enumerate(grid):
        base = y * width
        for x, px in enumerate(row):
            if px[3] >= threshold:
                mask[base + x] = _PAINTED
                any_painted = True
            else:
                mask[base + x] = _CLEAR
                any_clear = True

    if not any_painted:
        return ComponentReport(islands=0, holes=0, small=())
    if not any_clear:
        total = width * height
        small = (
            (SmallComponent("island", (0, 0), total, (0, 0, width, height)),)
            if total <= largest
            else ()
        )
        return ComponentReport(islands=1, holes=0, small=small)

    islands = 0
    holes = 0
    small_list: list[SmallComponent] = []
    for start in range(len(mask)):
        value = mask[start]
        if not value:
            continue
        y, x = divmod(start, width)
        size, left, right, bottom = _visit(mask, start, width, height)
        if value == _PAINTED:
            kind: Literal["island", "hole"] = "island"
            islands += 1
        elif left == 0 or y == 0 or right == width - 1 or bottom == height - 1:
            # Touches canvas border -> exterior air, not an enclosed hole.
            continue
        else:
            kind = "hole"
            holes += 1
        if size <= largest:
            small_list.append(
                SmallComponent(kind, (x, y), size, (left, y, right - left + 1, bottom - y + 1))
            )
    return ComponentReport(islands=islands, holes=holes, small=tuple(small_list))


@dataclass(frozen=True)
class SteadyFrameComparison:
    """Pixel-level delta between one animation frame and the reference frame."""

    frame: int
    changed: int
    lost: int
    gained: int
    recolored: int
    local_bounds: tuple[int, int, int, int] | None


@dataclass(frozen=True)
class SteadyReport:
    """Anchor-registered local paint stability report across animation frames."""

    ok: bool
    budget: int
    shape_only: bool
    model_pixels: int
    peak: int
    worst_frame: int
    failed_frames: tuple[int, ...]
    comparisons: tuple[SteadyFrameComparison, ...]


def _sample_window(grid: RGBAGrid, region: tuple[int, int, int, int], pivot: Pair) -> RGBAGrid:
    rx, ry, rw, rh = region
    px0, py0 = pivot
    height = len(grid)
    width = len(grid[0]) if height else 0
    out: RGBAGrid = []
    for dy in range(rh):
        sy = py0 + ry + dy
        row: list[RGBA] = []
        for dx in range(rw):
            sx = px0 + rx + dx
            if 0 <= sx < width and 0 <= sy < height:
                row.append(grid[sy][sx])
            else:
                row.append((0, 0, 0, 0))
        out.append(row)
    return out


def check_steady(
    frames: Sequence[Any],
    *,
    region: tuple[int, int, int, int],
    pivots: Sequence[Pair] | None = None,
    budget: int = 0,
    shape_only: bool = False,
    transparent_rgb: RGB | None = None,
) -> SteadyReport:
    """Check local silhouette/paint steadiness across frames relative to frame 0.

    ``region`` is ``(x, y, width, height)`` relative to each frame's pivot
    (defaulting to ``(0, 0)``). ``budget`` applies strictly to every frame, never
    to the average.
    """
    if len(frames) < 2:
        raise ValueError("check_steady requires at least 2 frames")
    rx, ry, rw, rh = region
    if rw < 1 or rh < 1:
        raise ValueError("region width and height must be positive")
    if budget < 0 or budget > rw * rh:
        raise ValueError("budget must be between 0 and region area")

    grids = [normalize_rgba_grid(f, transparent_rgb=transparent_rgb) for f in frames]
    anchors = [(0, 0)] * len(grids) if pivots is None else list(pivots)
    if len(anchors) != len(grids):
        raise ValueError("pivots length must match frames length")

    ref = _sample_window(grids[0], region, anchors[0])
    model_pixels = sum(1 for row in ref for px in row if px[3] > 0)
    if model_pixels == 0:
        raise ValueError("No occupied reference pixels in region on frame 0")

    comparisons: list[SteadyFrameComparison] = []
    peak = -1
    worst_frame = 1

    for idx in range(1, len(grids)):
        cur = _sample_window(grids[idx], region, anchors[idx])
        lost = gained = recolored = 0
        min_x, min_y = rw, rh
        max_x, max_y = -1, -1
        for y in range(rh):
            for x in range(rw):
                a = ref[y][x]
                b = cur[y][x]
                occ_a = a[3] > 0
                occ_b = b[3] > 0
                changed = False
                if occ_a and not occ_b:
                    lost += 1
                    changed = True
                elif occ_b and not occ_a:
                    gained += 1
                    changed = True
                elif occ_a and occ_b and a != b:
                    recolored += 1
                    if not shape_only:
                        changed = True
                if changed:
                    if x < min_x:
                        min_x = x
                    if x > max_x:
                        max_x = x
                    if y < min_y:
                        min_y = y
                    if y > max_y:
                        max_y = y
        delta = (lost + gained) if shape_only else (lost + gained + recolored)
        bounds = (
            (rx + min_x, ry + min_y, max_x - min_x + 1, max_y - min_y + 1)
            if max_x >= 0
            else None
        )
        comparisons.append(
            SteadyFrameComparison(
                frame=idx,
                changed=delta,
                lost=lost,
                gained=gained,
                recolored=recolored,
                local_bounds=bounds,
            )
        )
        if delta > peak:
            peak = delta
            worst_frame = idx

    failed = tuple(c.frame for c in comparisons if c.changed > budget)
    return SteadyReport(
        ok=peak <= budget,
        budget=budget,
        shape_only=shape_only,
        model_pixels=model_pixels,
        peak=peak,
        worst_frame=worst_frame,
        failed_frames=failed,
        comparisons=tuple(comparisons),
    )
