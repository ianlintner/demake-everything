"""Pinned deterministic example scenes for the ART-FORGE compiler (ticket 4).

Standard library only.  Scenes are hand-authored clean-room geometry, not
ripped sprites or third-party assets.
"""
from __future__ import annotations

from dmk.art.geom import VoxelGrid
from dmk.art.render import RenderConfig


def build_martian_compound() -> tuple[VoxelGrid, RenderConfig]:
    """A three-tier Martian residence, greenhouse and rooftop service deck."""
    g = VoxelGrid(nx=68, ny=68, nz=50, ox=-34, oy=-34, oz=-2)
    cfg = RenderConfig(width=128, height=96, projection="iso")

    # Plinth and flat apron: z=-2..0 is ground, z=0 is stone, tiers start at 1.
    g.box((-31, -31, -2), (31, 31, 0), "ground")
    g.slab([(-26, -26), (26, -26), (28, 22), (-24, 26)], 0, 1, "stone")

    top_z = g.terrace(-22, -22, 20, 18, 1, steps=3, step_inset=6,
                      floor_h=6, wall="brick", trim="trim", roof="stone",
                      window="window", seed=7)

    # Upper-tier accent: sandstone core under a trim/stone roof cap.
    g.box((-16, -16, 7), (14, 12, 12), "sand")
    g.box((-16, -16, 12), (14, 12, 13), "trim")
    g.box((-15, -15, 12), (13, 11, 13), "stone")

    # Greenhouse tubes on tier-1 and tier-2 ledges.
    for a, b in (((-19, 14.5, 7), (16, 14.5, 7)),
                 ((16.5, -19, 7), (16.5, 12, 7)),
                 ((-13, 8.5, 13), (10, 8.5, 13))):
        g.tube(a, b, 2.3, 2.3, "leaf")
        g.tube((a[0], a[1], a[2] + 2.3), (b[0], b[1], b[2] + 2.3),
               0.9, 0.9, "glass")

    # Rooftop water tank and comms dish.
    g.tube((-6, -6, top_z), (-6, -6, top_z + 7), 3.0, 3.0, "water")
    g.tube((-6, -6, top_z + 3), (-6, -6, top_z + 4), 3.6, 3.6, "trim")
    g.tube((-6, -6, top_z + 7), (-6, -6, top_z + 8), 3.4, 3.4, "steel")
    g.tube((2, -6, top_z), (2, -6, top_z + 5), 0.8, 0.8, "steel")
    g.ball((2, -6, top_z + 6.5), 2.5, "trim")

    # Side workshop bay with a brick canopy and a broad window.
    g.box((-22, 18, 1), (-4, 26, 7), "steel")
    g.slab([(-20, 26), (-6, 26), (-6, 30), (-20, 30)], 5, 7, "brick")
    g.box((-16, 26, 2), (-10, 27, 5), "window")

    return g, cfg


def build_dungeon_keep() -> tuple[VoxelGrid, RenderConfig]:
    """Moated keep with four copper-domed towers and a central beacon spire."""
    g = VoxelGrid(nx=60, ny=60, nz=44, ox=-30, oy=-30, oz=-2)
    cfg = RenderConfig(width=128, height=96, projection="iso")

    # Moat & island.
    g.box((-27, -27, -2), (27, 27, 0), "ground")
    g.box((-23, -23, -1), (23, 23, 0), "water")
    g.box((-17, -17, -1), (17, 17, 1), "stone")

    # Keep body & battlements.
    g.box((-11, -11, 1), (11, 11, 19), "stone")
    g.box((-11, -11, 18), (11, 11, 20), "trim")
    g.box((-10, -10, 19), (10, 10, 20), "wood")
    for c in range(-11, 11, 4):
        g.box((c, -11, 20), (c + 2, -10, 22), "trim")
        g.box((c, 10, 20), (c + 2, 11, 22), "trim")
        g.box((-11, c, 20), (-10, c + 2, 22), "trim")
        g.box((10, c, 20), (11, c + 2, 22), "trim")

    # South archway, gate, torch sconces & banner.
    g.carve_box((-3, 6, 1), (3, 12, 8))
    g.box((-2, 8, 1), (2, 10, 7), "wood")
    g.box((-5, 11, 5), (-4, 12, 7), "window")
    g.box((4, 11, 5), (5, 12, 7), "window")
    g.box((11, -3, 7), (12, 3, 15), "brick")

    # Four corner towers with copper domes.
    for tx, ty in ((-12, -12), (12, -12), (-12, 12), (12, 12)):
        g.tube((tx, ty, 1), (tx, ty, 24), 4.2, 4.0, "stone")
        g.tube((tx, ty, 23), (tx, ty, 25), 4.6, 4.6, "trim")
        g.dome((tx, ty, 25.0), 4.6, "copper", shell_only=True)

    # Central spire & torch beacon.
    g.box((-4, -4, 20), (4, 4, 28), "stone")
    g.box((-5, -5, 27), (5, 5, 29), "trim")
    g.tube((0, 0, 29), (0, 0, 35), 2.5, 0.5, "copper")
    g.ball((0, 0, 36), 1.4, "window")

    return g, cfg
