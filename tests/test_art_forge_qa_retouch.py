"""Unit tests for Oklab palette quantization, ramp discovery, sprite QA gates, and sparse retouch diffs."""
from __future__ import annotations

from pathlib import Path
import tempfile
from typing import Any, cast
import unittest

from dmk.art import (
    DEFAULT_MATERIALS,
    SNES_COMPOUND_16,
    RenderBuffers,
    RetouchPatch,
    SpriteStyleSpec,
    apply_retouch,
    apply_retouch_to_buffers,
    check_components,
    check_sprite_style,
    check_steady,
    diff_frames,
    encode_png_rgb,
    load_retouch,
    oklab_distance_sq,
    pack_render,
    propose_material_ramps,
    quantize_rgb_to_palette,
    render_conflict_sheet,
    rgb_to_oklab,
    save_retouch,
)


def _blank_rgba(w: int, h: int, fill=(0, 0, 0, 0)):
    return [[fill for _ in range(w)] for _ in range(h)]


class OklabPaletteTests(unittest.TestCase):
    def test_oklab_endpoints_and_monotonic_lightness(self) -> None:
        l_black, a_black, b_black = rgb_to_oklab((0, 0, 0))
        l_mid, _, _ = rgb_to_oklab((128, 128, 128))
        l_white, a_white, b_white = rgb_to_oklab((255, 255, 255))
        self.assertAlmostEqual(l_black, 0.0, places=5)
        self.assertAlmostEqual(l_white, 1.0, places=5)
        self.assertLess(l_black, l_mid)
        self.assertLess(l_mid, l_white)
        self.assertAlmostEqual(a_black, 0.0, places=5)
        self.assertAlmostEqual(b_black, 0.0, places=5)
        self.assertAlmostEqual(a_white, 0.0, places=4)
        self.assertAlmostEqual(b_white, 0.0, places=4)

    def test_oklab_preserves_perceptual_match_better_than_raw_rgb(self) -> None:
        # Dark blue vs dark green vs bright cyan: Oklab weights lightness perceptually.
        palette = [(20, 40, 200), (140, 140, 140), (20, 160, 40)]
        # A muted dark teal-blue is perceptually closer to blue than bright gray.
        idx = quantize_rgb_to_palette((30, 50, 160), palette)
        self.assertEqual(idx, 0)
        # Legacy Euclidean RGB remains selectable explicitly.
        self.assertEqual(quantize_rgb_to_palette((30, 50, 160), palette, metric="rgb"), 0)
        self.assertGreater(oklab_distance_sq((0, 0, 0), (255, 255, 255)), 0.9)
        with self.assertRaises(ValueError):
            quantize_rgb_to_palette((0, 0, 0), palette, metric=cast(Any, "bogus"))

    def test_propose_material_ramps_groups_adjacent_shades(self) -> None:
        brick = DEFAULT_MATERIALS["brick"].colors[:4]
        leaf = DEFAULT_MATERIALS["leaf"].colors[:4]
        # Two adjacent 4-shade vertical bands separated by transparency.
        grid = _blank_rgba(10, 4)
        for y in range(4):
            for x in range(4):
                r, g, b = brick[x]
                grid[y][x] = (r, g, b, 255)
            for x in range(4):
                r, g, b = leaf[x]
                grid[y][6 + x] = (r, g, b, 255)
        ramps = propose_material_ramps(grid)
        self.assertEqual(len(ramps), 2)
        ramp_sets = [r.colors for r in ramps]
        self.assertIn(brick, ramp_sets)
        self.assertIn(leaf, ramp_sets)


class SpriteQATests(unittest.TestCase):
    def test_style_passes_valid_sprite_and_catches_each_defect(self) -> None:
        ink = (92, 50, 56, 255)
        grid = _blank_rgba(8, 8)
        for y in range(2, 8):
            for x in range(2, 6):
                grid[y][x] = ink

        spec = SpriteStyleSpec(
            size=(8, 8),
            pixel_scale=2,
            alpha="binary",
            palette=SNES_COMPOUND_16,
            bounds={"left": (1, 3), "right": (4, 6)},
            ground=(7, 7),
        )
        self.assertEqual(check_sprite_style(grid, spec), [])

        # Mixed pixel inside a 2x2 scale block.
        bad_grid = [list(r) for r in grid]
        bad_grid[2][2] = (234, 164, 114, 255)
        rules = {i.rule for i in check_sprite_style(bad_grid, spec)}
        self.assertIn("grid", rules)

        # Semi-transparent pixel violates binary alpha.
        bad_alpha = [list(r) for r in grid]
        bad_alpha[2][2] = (92, 50, 56, 128)
        rules = {i.rule for i in check_sprite_style(bad_alpha, spec)}
        self.assertIn("alpha", rules)

        # Off-palette RGB.
        bad_pal = [list(r) for r in grid]
        for y in (2, 3):
            for x in (2, 3):
                bad_pal[y][x] = (1, 2, 3, 255)
        rules = {i.rule for i in check_sprite_style(bad_pal, spec)}
        self.assertIn("palette", rules)

        # Wrong ground row.
        floating = _blank_rgba(8, 8)
        for y in range(2, 6):
            for x in range(2, 6):
                floating[y][x] = ink
        rules = {i.rule for i in check_sprite_style(floating, spec)}
        self.assertIn("ground", rules)

    def test_components_finds_stray_islands_and_enclosed_pinholes(self) -> None:
        grid = _blank_rgba(10, 10)
        ink = (200, 100, 50, 255)
        # Main 6x6 block with a 1px enclosed pinhole at (4, 4).
        for y in range(2, 8):
            for x in range(2, 8):
                grid[y][x] = ink
        grid[4][4] = (0, 0, 0, 0)
        # Stray 1px island at (9, 9).
        grid[9][9] = ink

        rep = check_components(grid, largest=2)
        self.assertEqual(rep.islands, 2)
        self.assertEqual(rep.holes, 1)
        kinds_and_pos = {(c.kind, c.at, c.size) for c in rep.small}
        self.assertEqual(kinds_and_pos, {("hole", (4, 4), 1), ("island", (9, 9), 1)})

    def test_steady_subtracts_pivot_translation_and_catches_boiling(self) -> None:
        ink = (200, 180, 120, 255)
        alt = (120, 80, 60, 255)
        f0 = _blank_rgba(12, 12)
        f1 = _blank_rgba(12, 12)
        f2 = _blank_rgba(12, 12)
        for y in range(2, 6):
            for x in range(2, 6):
                f0[y][x] = ink
                # Frame 1 shifts +2 right with identical local paint -> 0 delta when pinned.
                f1[y][x + 2] = ink
                # Frame 2 shifts +2 right AND recolors 2 pixels + drops 1 pixel.
                f2[y][x + 2] = ink
        f2[2][4] = alt
        f2[2][5] = alt
        f2[5][7] = (0, 0, 0, 0)

        pivots = [(2, 2), (4, 2), (4, 2)]
        rep = check_steady([f0, f1, f2], region=(0, 0, 4, 4), pivots=pivots, budget=1)
        self.assertFalse(rep.ok)
        self.assertEqual(rep.comparisons[0].changed, 0)
        self.assertEqual(rep.comparisons[1].lost, 1)
        self.assertEqual(rep.comparisons[1].recolored, 2)
        self.assertEqual(rep.comparisons[1].changed, 3)
        self.assertEqual(rep.failed_frames, (2,))

        # Shape-only ignores recolors, leaving only the 1 lost pixel -> passes budget=1.
        shape_rep = check_steady(
            [f0, f1, f2], region=(0, 0, 4, 4), pivots=pivots, budget=1, shape_only=True
        )
        self.assertTrue(shape_rep.ok)
        self.assertEqual(shape_rep.peak, 1)


class RetouchTests(unittest.TestCase):
    def test_diff_roundtrip_reapply_and_conflict_sheet(self) -> None:
        base = _blank_rgba(8, 8, fill=(20, 24, 38, 255))
        edited = [list(r) for r in base]
        edited[1][2] = (234, 164, 114, 255)
        edited[3][4] = (0, 0, 0, 0)  # intentional erasure

        patch = diff_frames([base], [edited])
        self.assertEqual(len(patch.edits), 1)
        self.assertEqual(len(patch.edits[0].pixels), 2)

        with tempfile.TemporaryDirectory() as tmp:
            path = save_retouch(Path(tmp) / "sprite.retouch.json", patch)
            reloaded = load_retouch(path)
            self.assertEqual(reloaded, patch)
            self.assertIsInstance(RetouchPatch.from_dict(patch.to_dict()), RetouchPatch)

        # Clean reapply on identical base: zero conflicts.
        cand, conflicts = apply_retouch([base], patch)
        self.assertEqual(conflicts, [])
        self.assertEqual(cand[0], edited)

        # Re-bake changes pixel (1, 2) to a new color -> conflict reported, edit still stamped.
        rebaked = [list(r) for r in base]
        rebaked[1][2] = (68, 146, 76, 255)
        cand2, conflicts2 = apply_retouch([rebaked], patch)
        self.assertEqual(len(conflicts2), 1)
        self.assertEqual(conflicts2[0].at, (2, 1))
        self.assertEqual(cand2[0][1][2], (234, 164, 114, 255))

        sheet = render_conflict_sheet([rebaked], cand2, conflicts2, scale=2)
        png = encode_png_rgb(sheet)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_apply_retouch_to_render_buffers_packs_cleanly(self) -> None:
        w, h = 16, 16
        buffers = RenderBuffers(
            width=w,
            height=h,
            rgb=[[(92, 50, 56) if (x < 8 and y < 8) else (20, 24, 38) for x in range(w)] for y in range(h)],
            normals=[[None] * w for _ in range(h)],
            depth=[[None] * w for _ in range(h)],
            materials=[[("brick" if (x < 8 and y < 8) else None) for x in range(w)] for y in range(h)],
            steps=[[0] * w for _ in range(h)],
            grayscale=[[80] * w for _ in range(h)],
            foreground_count=64,
            dither_mode="none",
            bg_color=(20, 24, 38),
        )
        edited = _blank_rgba(w, h)
        for y in range(h):
            for x in range(w):
                if buffers.materials[y][x] is not None:
                    r, g, b = buffers.rgb[y][x]
                    edited[y][x] = (r, g, b, 255)
        # Hand-paint a highlight at (2, 2) and erase (0, 0).
        edited[2][2] = (234, 164, 114, 255)
        edited[0][0] = (0, 0, 0, 0)

        patch = diff_frames([buffers], [edited])
        patched, conflicts = apply_retouch_to_buffers(buffers, patch)
        self.assertEqual(conflicts, [])
        self.assertIsNone(patched.materials[0][0])
        self.assertEqual(patched.rgb[2][2], (234, 164, 114))
        self.assertEqual(patched.foreground_count, 63)

        # Still packs cleanly into SNES 4bpp CHR.
        pf = {
            "id": "snes",
            "profile": "snes",
            "display": {"width": 16, "height": 16, "max_colors": 16, "ui_paradigm": "tilemap"},
            "artifacts": [{"format": "snes-lorom"}],
        }
        artifact = pack_render(patched, pf)
        self.assertIn((234, 164, 114), artifact.used_colors)


if __name__ == "__main__":
    unittest.main()
