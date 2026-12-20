"""Deterministic 9-stage voxel rasterizer (ART-FORGE ticket 1).

Geometry -> voxelization -> projection/z-buffer -> normals -> lighting/shadow ->
edges -> step quantization -> ramps -> pure-stdlib PNG.
"""
from __future__ import annotations

import math
import struct
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dmk.art.geom import VoxelGrid
from dmk.art.palettes import DEFAULT_MATERIALS, MaterialRamp

RGB = tuple[int, int, int]
Normal = tuple[float, float, float]
PROJECTIONS = ("iso", "ortho_front", "ortho_side", "ortho_top")
DITHER_MODES = ("none", "bayer2x2")


@dataclass(frozen=True)
class RenderConfig:
    width: int = 128
    height: int = 96
    projection: Literal["iso", "ortho_front", "ortho_side", "ortho_top"] = "iso"
    origin_x: float | None = None
    origin_y: float | None = None
    light_dir: Normal = (-0.52, 0.35, 0.78)
    steps: int = 6
    edge_strength: float = 0.28
    rim_strength: float = 0.16
    bg_color: RGB = (24, 30, 48)
    dither_mode: Literal["none", "bayer2x2"] = "none"

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("width and height must be positive")
        if self.steps < 2:
            raise ValueError("steps must be >= 2")
        if self.projection not in PROJECTIONS:
            raise ValueError(f"unknown projection: {self.projection!r}")
        if self.dither_mode not in DITHER_MODES:
            raise ValueError(f"unknown dither_mode: {self.dither_mode!r}")
        if math.sqrt(sum(v * v for v in self.light_dir)) < 1e-9:
            raise ValueError("light_dir must be non-zero")


@dataclass
class RenderBuffers:
    width: int
    height: int
    rgb: list[list[RGB]]
    normals: list[list[Normal | None]]
    depth: list[list[float | None]]
    materials: list[list[str | None]]
    steps: list[list[int]]
    grayscale: list[list[int]]
    foreground_count: int
    dither_mode: Literal["none", "bayer2x2"]
    bg_color: RGB
    sources: list[list[tuple[int, int, int] | None]] | None = None


def _project(config: RenderConfig, x: float, y: float, z: float
             ) -> tuple[float, float]:
    if config.projection == "iso":
        return x - y, 0.5 * (x + y) - z
    if config.projection == "ortho_front":
        return x, -z
    if config.projection == "ortho_side":
        return y, -z
    return x, y


def _blank_buffers(config: RenderConfig) -> RenderBuffers:
    return RenderBuffers(
        width=config.width, height=config.height,
        rgb=[[config.bg_color for _ in range(config.width)]
             for _ in range(config.height)],
        normals=[[None for _ in range(config.width)] for _ in range(config.height)],
        depth=[[None for _ in range(config.width)] for _ in range(config.height)],
        materials=[[None for _ in range(config.width)] for _ in range(config.height)],
        steps=[[0 for _ in range(config.width)] for _ in range(config.height)],
        grayscale=[[int(0.299 * config.bg_color[0] + 0.587 * config.bg_color[1]
                        + 0.114 * config.bg_color[2])
                    for _ in range(config.width)] for _ in range(config.height)],
        foreground_count=0,
        dither_mode=config.dither_mode,
        bg_color=config.bg_color,
        sources=[[None for _ in range(config.width)] for _ in range(config.height)],
    )


def render_scene(grid: VoxelGrid, config: RenderConfig | None = None,
                 materials: Mapping[str, MaterialRamp] | None = None
                 ) -> RenderBuffers:
    config = RenderConfig() if config is None else config
    mats = DEFAULT_MATERIALS if materials is None else materials
    buffers = _blank_buffers(config)

    bounds = grid.bounds()
    if bounds is None:
        return buffers
    (x0, y0, z0), (x1, y1, z1) = bounds

    # Stage 2 auto-centering from the projected corners of the world bounds.
    corners = [_project(config, cx, cy, cz)
               for cx in (x0, x1) for cy in (y0, y1) for cz in (z0, z1)]
    min_px, max_px = min(p[0] for p in corners), max(p[0] for p in corners)
    min_py, max_py = min(p[1] for p in corners), max(p[1] for p in corners)
    ox = (config.width - (min_px + max_px + 1)) * 0.5 if config.origin_x is None else config.origin_x
    oy = (config.height - (min_py + max_py + 1)) * 0.5 if config.origin_y is None else config.origin_y

    # Stage 3: surface voxels only, orthographic projection with depth buffer.
    for iz in range(grid.nz):
        for iy in range(grid.ny):
            for ix in range(grid.nx):
                mat = grid.get_local(ix, iy, iz)
                if mat is None:
                    continue
                wx, wy, wz = ix + grid.ox, iy + grid.oy, iz + grid.oz
                if all(grid.get_voxel(wx + dx, wy + dy, wz + dz) is not None
                       for dx, dy, dz in ((1, 0, 0), (-1, 0, 0),
                                          (0, 1, 0), (0, -1, 0),
                                          (0, 0, 1), (0, 0, -1))):
                    continue
                if config.projection == "iso":
                    ux, uy = wx - wy, 0.5 * (wx + wy) - wz
                    depth = wx + wy + 1.15 * wz
                elif config.projection == "ortho_front":
                    ux, uy, depth = wx, -wz, wy
                elif config.projection == "ortho_side":
                    ux, uy, depth = wy, -wz, wx
                else:
                    ux, uy, depth = wx, wy, wz
                px, py = math.floor(ox + ux), math.floor(oy + uy)
                if not (0 <= px < config.width and 0 <= py < config.height):
                    continue
                old = buffers.depth[py][px]
                if old is not None and old >= depth:
                    continue
                if mat not in mats:
                    raise ValueError(f"Unknown material: {mat!r}")
                buffers.depth[py][px] = depth
                buffers.materials[py][px] = mat
                if buffers.sources is not None:
                    buffers.sources[py][px] = (ix, iy, iz)

                # Stage 4: local surface normal from 3x3x3 empty neighbours.
                nx = ny = nz = 0.0
                for dz in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            if dx == dy == dz == 0:
                                continue
                            if grid.get_local(ix + dx, iy + dy, iz + dz) is None:
                                nx += dx
                                ny += dy
                                nz += dz
                mag = math.sqrt(nx * nx + ny * ny + nz * nz)
                normal = (nx / mag, ny / mag, nz / mag) if mag >= 1e-6 else (0.0, 0.0, 1.0)
                buffers.normals[py][px] = normal

    lmag = math.sqrt(sum(v * v for v in config.light_dir))
    lx, ly, lz = (v / lmag for v in config.light_dir)

    for py in range(config.height):
        for px in range(config.width):
            mat = buffers.materials[py][px]
            if mat is None:
                continue
            n = buffers.normals[py][px]
            depth = buffers.depth[py][px]
            assert n is not None and depth is not None
            ndotl = max(0.0, n[0] * lx + n[1] * ly + n[2] * lz)

            # Stage 5: 44-step voxel-ray shadow from the local voxel centre.
            shadowed = False
            source = (buffers.sources[py][px]
                      if buffers.sources is not None else None)
            if source is not None:
                six, siy, siz = source
                fx, fy, fz = (six + 0.5 + lx * 1.6,
                              siy + 0.5 + ly * 1.6,
                              siz + 0.5 + lz * 1.6)
                for _ in range(44):
                    vx, vy, vz = math.floor(fx), math.floor(fy), math.floor(fz)
                    if not (0 <= vx < grid.nx and 0 <= vy < grid.ny
                            and 0 <= vz < grid.nz):
                        break
                    if grid.get_local(vx, vy, vz) is not None:
                        shadowed = True
                        break
                    fx += lx * 0.85
                    fy += ly * 0.85
                    fz += lz * 0.85
            brightness = 0.22 + (0.20 if shadowed else 0.78) * ndotl

            # Stage 6: silhouette / depth-crease / lit-rim contrast.
            is_silhouette = any(
                0 <= px + dx < config.width and 0 <= py + dy < config.height
                and buffers.materials[py + dy][px + dx] is None
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)))
            is_crease = False
            for dx, dy in ((-1, 0), (0, -1)):
                qx, qy = px + dx, py + dy
                if 0 <= qx < config.width and 0 <= qy < config.height:
                    qd = buffers.depth[qy][qx]
                    if (buffers.materials[qy][qx] is not None and qd is not None
                            and qd - depth > 6.0):
                        is_crease = True
            is_lit_rim = False
            if py > 0:
                up = buffers.normals[py - 1][px]
                if up is not None and up[2] < 0.4 and n[2] >= 0.7:
                    is_lit_rim = True
            if is_silhouette or is_crease:
                brightness -= config.edge_strength
            elif is_lit_rim and not shadowed:
                brightness += config.rim_strength
            brightness = max(0.0, min(1.0, brightness))

            # Stage 7: discrete step quantization with optional Bayer dither.
            ramp = mats[mat]
            if ramp.emissive:
                step = config.steps - 1
            else:
                if config.dither_mode == "bayer2x2":
                    brightness += (((px & 1) * 2 + (py & 1)) - 1.5) * 0.08
                brightness = max(0.0, min(1.0, brightness))
                step = min(config.steps - 1, int(brightness * (config.steps - 0.001)))
            buffers.steps[py][px] = step

            # Stage 8: ramp lookup and Rec.601 luma.
            if len(ramp.colors) == config.steps:
                color = ramp.colors[step]
            else:
                color = ramp.colors[round(step * (len(ramp.colors) - 1) / (config.steps - 1))]
            buffers.rgb[py][px] = color
            buffers.grayscale[py][px] = int(
                0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2])

    buffers.foreground_count = sum(row is not None for row in buffers.materials
                                   for row in row)
    return buffers


def _chunk(tag: bytes, body: bytes) -> bytes:
    return (struct.pack(">I", len(body)) + tag + body
            + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF))


def encode_png_rgb(grid: Sequence[Sequence[RGB]]) -> bytes:
    """Encode a row-major RGB grid as an 8-bit non-interlaced RGB PNG."""
    height = len(grid)
    width = len(grid[0]) if height else 0
    raw = bytearray()
    for row in grid:
        if len(row) != width:
            raise ValueError("ragged PNG grid")
        raw.append(0)  # filter: none
        for r, g, b in row:
            raw.extend((max(0, min(255, r)), max(0, min(255, g)),
                        max(0, min(255, b))))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + _chunk(b"IEND", b""))


def write_png_rgb(path: Path, grid: Sequence[Sequence[RGB]]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode_png_rgb(grid))
    return path