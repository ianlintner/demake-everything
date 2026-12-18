# Demake Cut Sheet — BlockCraft '98 (2D Game Boy Color Demake)

- **Modern Source:** `3D Voxel Sandbox Survival (Minecraft-style 1P)` (`3D single-player voxel sandbox survival (Minecraft canonical loop)`)
- **Retro Target:** Nintendo Game Boy Color (CGB-001) (1998 Handheld 8-bit)
- **Hardware Envelope:** Sharp SM83-class CPU @ 4.19 MHz, 8.39 MHz in double-speed mode, 32 KB RAM, 160x144 (56 colors), max 32 KB ROM
- **Feature Triage:** 3 kept · 4 compressed · 4 substituted · 2 dropped

## Controls

- `LEFT/RIGHT`: Walk left/right and scroll the 2D tile world
- `UP/DOWN`: Aim block reticle (above, ahead, or below feet) / move crafting cursor
- `A`: Jump (or Craft selected recipe in Crafting menu)
- `B`: Use hotbar item: mine block with Pickaxe or place selected block
- `SELECT`: Cycle hotbar slot (PICK / DIRT / WOOD / STNE / PLNK / TRCH)
- `START`: Start game from Title or toggle 2x2 Pocket Crafting overlay

## Screens

- **BlockCraft '98 Title** (`title`): Full-colour diorama banner (blue sky, green trees, brown dirt, grey stone, gold title text) introducing the 3D->2D CGB sandbox and controls.
- **2D Scrolling Voxel World + HUD** (`world`): Playable 64x16 side-view terrain painted with five world palettes, a three-colour miner, a reticle and a slime on their own sprite palettes, and a Window HUD.
- **Pocket Crafting Menu** (`craft`): Convert harvested wood/ore/stone into planks, torches, and upgraded stone pickaxe on a blue-and-white UI palette.

## Kept (Direct Port) (3)

- **Procedural Terrain, Trees & Ores** (`procedural_terrain`, priority `core`, requires: `none`)
  - **Why:** Deterministic LCG heightmap + trees + stone + ore + bedrock fits in 1 KB of WRAM; CGB WRAM is not needed.
  - **Evidence:** `Seeded heightmap + tree/ore placement loop.`
- **Block Mining & Resource Drops** (`block_mining`, priority `core`, requires: `none`)
  - **Why:** Pressing B with Pickaxe breaks targeted solid blocks (except bedrock) and increments inventory and mined counters.
  - **Evidence:** `Primary sandbox harvesting mechanic.`
- **Block Placement & Building** (`block_placement`, priority `core`, requires: `none`)
  - **Why:** Pressing B with a block slot selected places that block into any adjacent empty non-overlapping tile and recolours the tile through its palette attribute.
  - **Evidence:** `Primary sandbox construction mechanic.`

## Compressed (Era-Scaled) (4)

- **Hotbar & Resource Inventory** (`hotbar_inventory`, priority `core`, requires: `none`)
  - **Retro form:** Non-scrolling 2-row Window HUD on a dedicated HUD palette showing active slot, count, red hearts, and day/night badge.
  - **Why:** Compressed from 9+27 inventory slots into 6 core hotbar slots fitting 20 tile columns.
  - **Evidence:** `Bottom HUD bar for tool/block selection.`
- **2x2 Pocket Crafting** (`pocket_crafting`, priority `core`, requires: `none`)
  - **Retro form:** 3-recipe Pocket Crafting overlay (1 WOOD -> 4 PLNK, 1 WOOD+1 ORE -> 4 TRCH, 3 STNE -> STONE PICK).
  - **Why:** Menu recipes preserve progression without requiring mouse drag-and-drop onto a 3x3 grid.
  - **Evidence:** `Core progression loop from wood -> planks -> tools/torches.`
- **Day/Night Cycle** (`day_night_cycle`, priority `enhance`, requires: `none`)
  - **Retro form:** True RGB555 day/dusk/night cycle: the five world palettes are re-scaled and tinted (warm orange dusk, deep blue night) and cross-faded over 16 frames each time the phase changes, with a HUD badge.
  - **Why:** CGB palette RAM makes a smooth colour fade free of extra VRAM, which the DMG four-grey BGP swap could not show.
  - **Evidence:** `Time-of-day sky/lighting progression.`
- **Patrolling Hostile Mob** (`hostile_mob`, priority `enhance`, requires: `none`)
  - **Retro form:** Single hopping Slime sprite (green sprite palette) patrolling the surface meadow that drops ore when bonked with Pickaxe.
  - **Why:** Fits comfortably within the OAM sprite budget while preserving survival action.
  - **Evidence:** `Basic survival tension (slime/creeper archetype).`

## Substituted (Era-Authentic Replacement) (4)

- **3D Voxel World Rendering** (`voxel_world_3d`, priority `core`, requires: `gpu_3d`)
  - **Retro form:** 2D side-scrolling 64x16 tilemap world (8x8 custom 2bpp tiles) with hardware SCX scrolling, each tile class assigned a CGB background palette through the VRAM bank 1 attribute map.
  - **Why:** Game Boy Color has no 3D GPU (gpu_3d: none); a 2D side-view slice preserves vertical digging, surface trees, and sky building, and CGB colour restores the grass/dirt/stone/ore read that the 3D original gets from lighting and textures.
  - **Evidence:** `Core 3D first-person voxel engine (OpenGL/DirectX/WebGL cube chunks).`
- **First-Person 3D Camera & Mouse Look** (`fp_mouse_look`, priority `core`, requires: `gpu_3d, pointer`)
  - **Retro form:** D-Pad directional targeting reticle (OAM sprite on its own sprite palette) selecting the adjacent tile ahead, above, or below the miner.
  - **Why:** The handheld has no 3D camera or mouse pointer; a visible 1-tile aim cursor makes mining and building instant with D-Pad.
  - **Evidence:** `Standard mouse-look + WASD 3D raycast interaction model.`
- **Infinite Streaming Worlds & Region Save Files** (`infinite_chunk_saves`, priority `enhance`, requires: `filesystem`)
  - **Retro form:** Fixed 64x16 (1024-tile) seeded world in WRAM with instant reset.
  - **Why:** A 32 KB ROM-only cartridge avoids large disk region files while keeping exploration snappy.
  - **Evidence:** `Anvil region files on disk.`
- **3D Positional Audio & Orchestral Soundtrack** (`spatial_3d_audio`, priority `flavor`, requires: `audio_voice`)
  - **Retro form:** APU Channel 1 (pulse) and Channel 4 (noise) chiptune SFX for jump, mine crunch, place thud, and craft chime.
  - **Why:** Game Boy hardware lacks PCM/3D audio streams; hardware synth SFX gives authentic handheld feedback.
  - **Evidence:** `OpenAL stereo/positional audio engine.`

## Dropped (Out-of-Era / Unsupported) (2)

- **Online Multiplayer / Realms** (`multiplayer_realms`, priority `flavor`, requires: `network, auth`)
  - **Why:** Requires network and auth (unsupported on the handheld); 1-player portable cartridge focus.
  - **Evidence:** `Client-server multiplayer protocol.`
- **Slash Commands & Text Chat** (`chat_commands`, priority `flavor`, requires: `keyboard_full, network`)
  - **Why:** Requires full keyboard and network; unnecessary for single-player Game Boy Color controls.
  - **Evidence:** `In-game chat overlay.`
