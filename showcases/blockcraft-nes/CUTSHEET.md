# Demake Cut Sheet — BlockCraft '85 (2D NES Demake)

- **Modern Source:** `3D Voxel Sandbox Survival (Minecraft-style 1P)` (`3D single-player voxel sandbox survival (Minecraft canonical loop)`)
- **Retro Target:** Nintendo Entertainment System (NES / Famicom, NTSC) (1983-1994 Home Console 8-bit)
- **Hardware Envelope:** Ricoh RP2A03 (6502 core, no decimal mode) @ 1.79 MHz, 2 KB RAM, 256x240 (25 colors), max 64 KB ROM
- **Feature Triage:** 3 kept · 4 compressed · 4 substituted · 2 dropped

## Controls

- `LEFT/RIGHT`: Walk left/right; the camera snaps one 16x16 block at a time and streams a new column
- `UP/DOWN`: Aim block reticle (above, ahead, or below feet) / move crafting cursor
- `A`: Jump (or Craft selected recipe in Crafting menu)
- `B`: Use hotbar item: mine block with Pickaxe or place selected block
- `SELECT`: Cycle hotbar slot (PICK / DIRT / WOOD / STNE / PLNK / TRCH)
- `START`: Start game from Title or toggle Pocket Crafting screen

## Screens

- **BlockCraft '85 Title** (`title`): Full-colour 256x240 diorama banner (sky, trees, grass, dirt, ore) above a dark text panel introducing the 3D->2D NES sandbox and controls.
- **2D Scrolling Voxel World + HUD** (`world`): Playable 48x13 block side-view terrain of 16x16 metatiles coloured by four attribute-table palettes, a miner, reticle and slime on sprite palettes, and a fixed four-row HUD held still by a sprite-0 split.
- **Pocket Crafting Menu** (`craft`): Convert harvested wood/ore/stone into planks, torches, and an upgraded stone pickaxe on a dark text panel.

## Kept (Direct Port) (3)

- **Procedural Terrain, Trees & Ores** (`procedural_terrain`, priority `core`, requires: `none`)
  - **Why:** Deterministic LCG heightmap + trees + stone + ore + bedrock fits in under 1 KB of the 2 KB CPU RAM.
  - **Evidence:** `Seeded heightmap + tree/ore placement loop.`
- **Block Mining & Resource Drops** (`block_mining`, priority `core`, requires: `none`)
  - **Why:** Pressing B with the Pickaxe breaks the targeted solid block (except bedrock), redraws that 16x16 area and increments the inventory and mined counters.
  - **Evidence:** `Primary sandbox harvesting mechanic.`
- **Block Placement & Building** (`block_placement`, priority `core`, requires: `none`)
  - **Why:** Pressing B with a block slot selected places that block into the targeted empty cell and recolours it through its attribute palette.
  - **Evidence:** `Primary sandbox construction mechanic.`

## Compressed (Era-Scaled) (4)

- **Hotbar & Resource Inventory** (`hotbar_inventory`, priority `core`, requires: `none`)
  - **Retro form:** Fixed four-row HUD strip (no window layer on the NES): active slot, count, hearts as sprites, day/night badge and resource counts, held still by a sprite-0 split while the playfield scrolls.
  - **Why:** Compressed from 9+27 inventory slots into 6 core hotbar slots; the PPU has no window, so the strip is made by splitting the scroll registers when the sprite-0 hit flag rises.
  - **Evidence:** `Bottom HUD bar for tool/block selection.`
- **2x2 Pocket Crafting** (`pocket_crafting`, priority `core`, requires: `none`)
  - **Retro form:** 3-recipe Pocket Crafting screen (1 WOOD -> 4 PLNK, 1 WOOD+1 ORE -> 4 TRCH, 3 STNE -> STONE PICK).
  - **Why:** Menu recipes preserve progression without requiring mouse drag-and-drop onto a 3x3 grid.
  - **Evidence:** `Core progression loop from wood -> planks -> tools/torches.`
- **Day/Night Cycle** (`day_night_cycle`, priority `enhance`, requires: `none`)
  - **Retro form:** Three-phase day/dusk/night cycle: at each phase change the sky backdrop and all four background palettes are queued as one whole update (orange dusk, deep blue night) with a HUD badge.
  - **Why:** Palette swaps cost no extra VRAM; GBDK's bulk palette setter fills the library's palette shadow, which the library uploads to palette RAM during vblank.
  - **Evidence:** `Time-of-day sky/lighting progression.`
- **Patrolling Hostile Mob** (`hostile_mob`, priority `enhance`, requires: `none`)
  - **Retro form:** Single hopping Slime (two sprites on a green sprite palette) patrolling the surface meadow that drops ore when bonked with the Pickaxe.
  - **Why:** Fits comfortably within the 64-sprite OAM and the eight-sprites-per-scanline limit while preserving survival action.
  - **Evidence:** `Basic survival tension (slime/creeper archetype).`

## Substituted (Era-Authentic Replacement) (4)

- **3D Voxel World Rendering** (`voxel_world_3d`, priority `core`, requires: `gpu_3d`)
  - **Retro form:** 2D side-scrolling 48x13 world of 16x16 blocks, each block four 8x8 2bpp background tiles on the 32x30 nametable; every block takes one of four attribute-table palettes (sky, grass, dirt, stone/HUD) per 16x16 area, and the camera snaps one block at a time while one new column streams into a 16-column ring.
  - **Why:** The NES has no 3D GPU (gpu_3d: none) and attributes colour 16x16 areas, so 16x16 blocks fit the colour grid exactly; a 2D side-view slice keeps vertical digging, surface trees and sky building.
  - **Evidence:** `Core 3D first-person voxel engine (OpenGL/DirectX/WebGL cube chunks).`
- **First-Person 3D Camera & Mouse Look** (`fp_mouse_look`, priority `core`, requires: `gpu_3d, pointer`)
  - **Retro form:** D-Pad directional targeting reticle (four corner sprites on their own sprite palette) selecting the block ahead, above, or below the miner.
  - **Why:** The console has no 3D camera or mouse pointer; a visible one-block aim cursor makes mining and building instant with the D-Pad.
  - **Evidence:** `Standard mouse-look + WASD 3D raycast interaction model.`
- **Infinite Streaming Worlds & Region Save Files** (`infinite_chunk_saves`, priority `enhance`, requires: `filesystem`)
  - **Retro form:** Fixed 48x13 (624-block) seeded world in CPU RAM with instant reset.
  - **Why:** The GBDK nes cartridge has no battery RAM, so progress is kept in the 2 KB CPU RAM only.
  - **Evidence:** `Anvil region files on disk.`
- **3D Positional Audio & Orchestral Soundtrack** (`spatial_3d_audio`, priority `flavor`, requires: `audio_voice`)
  - **Retro form:** NES APU pulse 1 and noise SFX for jump, mine crunch, place thud, hurt and craft chime.
  - **Why:** The console has no PCM/3D audio streams; hardware synth SFX gives authentic feedback.
  - **Evidence:** `OpenAL stereo/positional audio engine.`

## Dropped (Out-of-Era / Unsupported) (2)

- **Online Multiplayer / Realms** (`multiplayer_realms`, priority `flavor`, requires: `network, auth`)
  - **Why:** Requires network and auth (unsupported on the console); 1-player cartridge focus.
  - **Evidence:** `Client-server multiplayer protocol.`
- **Slash Commands & Text Chat** (`chat_commands`, priority `flavor`, requires: `keyboard_full, network`)
  - **Why:** Requires full keyboard and network; unnecessary for single-player NES controls.
  - **Evidence:** `In-game chat overlay.`
