# Sources

All geometry and textures in this viewer are generated in-repo by
`dmk.mesh` (`dmk/mesh/bake.py`, `dmk/mesh/presets.py`, `dmk/mesh/io.py`).
The demo bundle (`demos/`) is baked at site-build time by
`build_mesh_demo_bundle` / `write_mesh_demo_bundle`; no third-party model,
texture, font, or script is fetched. The viewer uses only the WebGL and
Canvas 2D APIs plus ES modules, so it works fully offline.

Retro behaviours reproduced here, from the MESH-FORGE bake contract:

- PS1: vertex jitter snapped to a 160x120 grid, affine (screen-space) UV
  interpolation, Gouraud vertex colours, RGB555 output.
- N64: perspective-correct UVs, 3-point (RDP-style) bilinear filtering,
  4096-byte TMEM budget, RGB555 output.
- DKC: 8-angle sprite sheet rendered by `render_dkc_spritesheet` and packed
  for SNES 4bpp; the sheet is shown as a pixelated image.

No external URLs are used. If a fact above is ever changed, update the
`MESH-FORGE.md` decision log first.
