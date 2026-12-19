# How GPU Dies

A modern 3D feature is a contract with a rasteriser: transform vertices, shade fragments, depth-test, and present a framebuffer. Stock retro silicon has no such contract. The demake problem is therefore not "draw fewer triangles" but "preserve the player's spatial understanding with an entirely different set of primitives". The result is a ladder of substitutions, ordered from cheapest to most faithful, plus a hard legality boundary about what hardware may be assumed.

## Mapped source-spec capability

`gpu_3d` is the exact capability from `schemas/source-spec.schema.json`. It is declared by features such as `voxel_world_3d` and `fp_mouse_look`, which require perspective projection, camera rotation, and depth-tested geometry. When a pack declares `gpu_3d: none`, `keep` is illegal and `compress` is illegal as well in the validator's hard-missing set; the only legal dispositions are `substitute` (a spatial illusion built from the pack's real display) or `drop`. The capability describes the stock platform, not a hypothetical accelerator.

## Era Substitutes

The nine rungs below are ordered from the cheapest local illusion to the most faithful one. 8-bit/handheld packs generally live at rungs 1–3 (and occasionally 6), 16-bit/PC packs can afford rungs 4–7, and a text / teleprinter view corresponds to rungs 8–9, where the spatial scene is replaced by wireframe, ASCII, or menu text.

1. **2D side-view / top-down projection.** Flatten the world to a scrolling tilemap. Vertical digging, surface trees, and sky building remain readable, and hardware SCX/SCY scrolling supplies motion for free.
2. **2.5D oblique / axonometric / isometric tile grid.** Rotate the map instead of the camera: diamonds or offset bricks imply depth through layout and palette, with no perspective maths.
3. **Stepped corridor cards (*Phantasy Star* / *Wizardry* discrete transitions).** Replace continuous movement with a sequence of authored views and discrete transitions; the player navigates a graph of frames rather than a free camera.
4. **Scanline / HBlank raster road & horizon splits.** Change the background scroll register per scanline: a flat ground plane scrolls faster than the sky, producing a road-and-horizon illusion on hardware with no affine transform.
5. **SNES Mode 7 affine floor + HDMA horizon split.** Use the one affine background map for a rotated/scaled ground plane, with HDMA driving the horizon register per line. This is still stock silicon, not a GPU.
6. **Low-res quadrant/sub-tile raycaster (`quad_tile`, DMG 40×32) & dynamic CHR wall-slice streaming.** Cast a few coarse rays and write wall slices into a small CHR window each frame; the apparent resolution is far below the tile grid but the first-person feel survives.
7. **PC planar/linear EGA / Mode X / Mode 13h raycasters and BSP.** Planar video modes allow fast pixel writes and page flipping; BSP traversal orders static geometry for a painter's-algorithm renderer. This is CPU 3D on a stock PC display, not a 3D accelerator.
8. **Wireframe/vector & 3D-to-ASCII TTY/CGA block-mode views.** Plot edges as line segments or map depth/brightness to ASCII and block glyphs. The teleprinter's print head makes the ASCII form especially natural: each printed frame is a perspective snapshot rendered as characters.
9. **Text/menu strategy substitute.** When space itself is not the point, abandon the view: express the feature as navigable locations, ranges, and choices in a menu, and let the text carry the spatial meaning.

### Legality boundary

- **Stock-silicon 3D** means what the pack's display and capabilities actually provide: Mode 7 affine backgrounds, HDMA, scanline scroll changes, tilemap layers, and CPU rasterisation. These are legal for a `gpu_3d: none` pack because they are the pack's real hardware, and they remain substitutes rather than `keep`.
- **Period cartridge coprocessors** such as Super FX 2, SA-1, and MMC5 are a different category. They are historically real, but they are not part of a stock pack unless its `platform.yaml` explicitly declares them. A shipment that quietly assumes one of them has changed the platform; the plan must say so and the capability declaration must match.
- **Disqualified external-MCU display-streaming cheats** — driving the console's video input from a modern microcontroller that renders frames off-console — are not demakes. They bypass the display pipeline the pack describes, so any spatial effect produced that way is out of scope regardless of whether it looks period-correct. If a port needs one, it is not a port of this pack.

## Shipped Examples

- `blockcraft-gb` (`gameboy`) substitutes `voxel_world_3d` with a 2D side-scrolling 64×16 tilemap of 8×8 DMG tiles using hardware SCX scrolling (rung 1), and substitutes `fp_mouse_look` with a D-Pad reticle.
- `blockcraft-gbc` (`gbc`) uses the same side-view slice with CGB background palettes per tile class and colour-faded day/dusk/night.
- `blockcraft-snes` (`snes`) substitutes `voxel_world_3d` with a 64×32 16×16-block BG1 map plus half-speed BG2 parallax mountains (layer-based depth, still stock Mode 1 silicon), and substitutes `dynamic_lighting` with global night palette dimming while torch palette entries stay warm.
- No shipped showcase in `showcases/*/demake-plan.yaml` uses a raycaster, Mode 7 floor, cartridge coprocessor, or external display-streaming device; rungs 4–8 are documented era options, not claims about shipped targets.
