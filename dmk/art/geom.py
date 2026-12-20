"""Deterministic pure-Python voxel CSG primitives (ART-FORGE ticket 1)."""
from __future__ import annotations

import math
import random
from collections.abc import Sequence

Point3 = tuple[float, float, float]
Point2 = tuple[float, float]


class VoxelGrid:
    """A bounded integer voxel lattice with world-coordinate writes."""

    def __init__(self, nx: int, ny: int, nz: int,
                 ox: int = 0, oy: int = 0, oz: int = 0) -> None:
        if nx <= 0 or ny <= 0 or nz <= 0:
            raise ValueError(f"invalid grid dimensions: {nx}, {ny}, {nz}")
        self.nx, self.ny, self.nz = nx, ny, nz
        self.ox, self.oy, self.oz = ox, oy, oz
        self._cells: list[str | None] = [None] * (nx * ny * nz)

    def _idx(self, ix: int, iy: int, iz: int) -> int:
        return (iz * self.ny + iy) * self.nx + ix

    def _local(self, x: float, y: float, z: float) -> tuple[int, int, int]:
        return int(x) - self.ox, int(y) - self.oy, int(z) - self.oz

    def _inside(self, ix: int, iy: int, iz: int) -> bool:
        return 0 <= ix < self.nx and 0 <= iy < self.ny and 0 <= iz < self.nz

    def set_voxel(self, x: int, y: int, z: int, material: str | None) -> None:
        ix, iy, iz = self._local(x, y, z)
        if self._inside(ix, iy, iz):
            self._cells[self._idx(ix, iy, iz)] = material

    def get_voxel(self, x: int, y: int, z: int) -> str | None:
        ix, iy, iz = self._local(x, y, z)
        return self.get_local(ix, iy, iz)

    def get_local(self, ix: int, iy: int, iz: int) -> str | None:
        if not self._inside(ix, iy, iz):
            return None
        return self._cells[self._idx(ix, iy, iz)]

    def _bounds(self, p0: Point3, p1: Point3
                ) -> tuple[int, int, int, int, int, int]:
        ix0, ix1 = math.floor(min(p0[0], p1[0])), math.ceil(max(p0[0], p1[0]))
        iy0, iy1 = math.floor(min(p0[1], p1[1])), math.ceil(max(p0[1], p1[1]))
        iz0, iz1 = math.floor(min(p0[2], p1[2])), math.ceil(max(p0[2], p1[2]))
        return ix0, iy0, iz0, ix1, iy1, iz1

    def box(self, p0: Point3, p1: Point3, material: str,
            hollow: bool = False) -> VoxelGrid:
        ix0, iy0, iz0, ix1, iy1, iz1 = self._bounds(p0, p1)
        for iz in range(iz0, iz1):
            for iy in range(iy0, iy1):
                for ix in range(ix0, ix1):
                    if hollow and not (ix in (ix0, ix1 - 1)
                                       or iy in (iy0, iy1 - 1)
                                       or iz in (iz0, iz1 - 1)):
                        continue
                    self.set_voxel(ix, iy, iz, material)
        return self

    def carve_box(self, p0: Point3, p1: Point3) -> VoxelGrid:
        ix0, iy0, iz0, ix1, iy1, iz1 = self._bounds(p0, p1)
        for iz in range(iz0, iz1):
            for iy in range(iy0, iy1):
                for ix in range(ix0, ix1):
                    self.set_voxel(ix, iy, iz, None)
        return self

    def tube(self, a: Point3, b: Point3, ra: float, rb: float,
             material: str) -> VoxelGrid:
        rmax = max(ra, rb) + 1.0
        ab = tuple(q - p for p, q in zip(a, b))
        denom = sum(v * v for v in ab)
        lo = tuple(math.floor(min(p, q) - rmax) for p, q in zip(a, b))
        hi = tuple(math.ceil(max(p, q) + rmax) + 1 for p, q in zip(a, b))
        for x in range(lo[0], hi[0]):
            for y in range(lo[1], hi[1]):
                for z in range(lo[2], hi[2]):
                    p = (x + 0.5, y + 0.5, z + 0.5)
                    if denom == 0.0:
                        t = 0.0
                    else:
                        proj = sum((pv - av) * dv
                                   for pv, av, dv in zip(p, a, ab))
                        t = max(0.0, min(1.0, proj / denom))
                    radius = ra + (rb - ra) * t
                    axis = tuple(av + t * dv for av, dv in zip(a, ab))
                    d2 = sum((pv - qv) ** 2 for pv, qv in zip(p, axis))
                    if d2 <= radius * radius:
                        self.set_voxel(x, y, z, material)
        return self

    def ball(self, center: Point3, radius: float,
             material: str) -> VoxelGrid:
        cx, cy, cz = center
        lo = tuple(math.floor(c - radius) for c in center)
        hi = tuple(math.ceil(c + radius) + 1 for c in center)
        for x in range(lo[0], hi[0]):
            for y in range(lo[1], hi[1]):
                for z in range(lo[2], hi[2]):
                    d2 = ((x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2
                          + (z + 0.5 - cz) ** 2)
                    if d2 <= radius * radius:
                        self.set_voxel(x, y, z, material)
        return self

    def dome(self, center: Point3, radius: float, material: str,
             shell_only: bool = True) -> VoxelGrid:
        if radius <= 0:
            return self
        cx, cy, cz = center
        inner = max(0.0, radius - 1.0)
        for x in range(math.floor(cx - radius), math.ceil(cx + radius) + 1):
            for y in range(math.floor(cy - radius), math.ceil(cy + radius) + 1):
                for z in range(math.floor(cz), math.ceil(cz + radius) + 1):
                    if z + 0.5 < cz:
                        continue
                    d2 = ((x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2
                          + (z + 0.5 - cz) ** 2)
                    if d2 > radius * radius:
                        continue
                    if shell_only and d2 < inner * inner:
                        continue
                    self.set_voxel(x, y, z, material)
        return self

    def slab(self, poly2d: Sequence[Point2], z0: float, z1: float,
             material: str) -> VoxelGrid:
        n = len(poly2d)
        if n < 3:
            raise ValueError("slab needs at least 3 polygon points")
        xs = [p[0] for p in poly2d]
        ys = [p[1] for p in poly2d]
        for x in range(math.floor(min(xs)), math.ceil(max(xs))):
            for y in range(math.floor(min(ys)), math.ceil(max(ys))):
                px, py = x + 0.5, y + 0.5
                inside = False
                for i in range(n):
                    xi, yi = poly2d[i]
                    xj, yj = poly2d[(i + 1) % n]
                    if ((yi > py) != (yj > py)) and (
                        px < (xj - xi) * (py - yi) / (yj - yi) + xi
                    ):
                        inside = not inside
                if inside:
                    for z in range(math.floor(z0), math.ceil(z1)):
                        self.set_voxel(x, y, z, material)
        return self

    def extrude(self, footprint: Sequence[tuple[int, int]], z0: int, z1: int,
                material: str) -> VoxelGrid:
        for x, y in footprint:
            for z in range(z0, z1):
                self.set_voxel(x, y, z, material)
        return self

    def terrace(self, x0: int, y0: int, x1: int, y1: int, z: int, steps: int,
                step_inset: int, floor_h: int, wall: str, trim: str = "trim",
                roof: str = "stone", window: str | None = "window",
                seed: int = 0) -> int:
        if steps < 1:
            raise ValueError("steps must be >= 1")
        if floor_h < 1:
            raise ValueError("floor_h must be >= 1")
        rng = random.Random(seed)
        cur_z = z
        for tier in range(steps):
            tx0 = x0 + tier * step_inset
            tx1 = x1 - tier * step_inset
            ty0 = y0 + tier * step_inset
            ty1 = y1 - tier * step_inset
            if tx0 >= tx1 or ty0 >= ty1:
                break
            self.box((tx0, ty0, cur_z), (tx1, ty1, cur_z + floor_h), wall)
            cap = cur_z + floor_h - 1
            for yy in range(ty0, ty1):
                for xx in range(tx0, tx1):
                    if xx in (tx0, tx1 - 1) or yy in (ty0, ty1 - 1):
                        self.set_voxel(xx, yy, cap, trim)
                    else:
                        self.set_voxel(xx, yy, cap, roof)
            if window is not None and floor_h >= 3 and tx1 - tx0 >= 4 and ty1 - ty0 >= 4:
                zw = cur_z + 1
                for xx in range(tx0 + 1, tx1 - 1, 3):
                    if rng.random() < 0.75:
                        self.set_voxel(xx, ty1 - 1, zw, window)
                for yy in range(ty0 + 1, ty1 - 1, 3):
                    if rng.random() < 0.75:
                        self.set_voxel(tx1 - 1, yy, zw, window)
            cur_z += floor_h
        return cur_z

    def filled_count(self) -> int:
        return sum(cell is not None for cell in self._cells)

    def bounds(self) -> tuple[tuple[int, int, int], tuple[int, int, int]] | None:
        lo = [None, None, None]
        hi = [None, None, None]
        for iz in range(self.nz):
            for iy in range(self.ny):
                for ix in range(self.nx):
                    if self._cells[self._idx(ix, iy, iz)] is None:
                        continue
                    wx, wy, wz = ix + self.ox, iy + self.oy, iz + self.oz
                    for axis, value in enumerate((wx, wy, wz)):
                        if lo[axis] is None or value < lo[axis]:
                            lo[axis] = value
                        if hi[axis] is None or value > hi[axis]:
                            hi[axis] = value
        if lo[0] is None or hi[0] is None:
            return None
        return (lo[0], lo[1], lo[2]), (hi[0], hi[1], hi[2])
