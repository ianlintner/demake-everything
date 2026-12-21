"""Pinned deterministic example scenes for the ART-FORGE compiler (ticket 3).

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
