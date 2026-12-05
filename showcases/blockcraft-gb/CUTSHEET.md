# Demake Cut Sheet — BlockCraft '89 (2D Game Boy Demake)

- **Modern Source:** `3D Voxel Sandbox Survival (Minecraft-style 1P)` (`3D single-player voxel sandbox survival (Minecraft canonical loop)`)
- **Retro Target:** Nintendo Game Boy (DMG-01) (1989 Handheld 8-bit)
- **Hardware Envelope:** Sharp LR35902 @ 4.19 MHz, 8 KB RAM, 160x144 (4 colors), max 32 KB ROM
- **Feature Triage:** 3 kept · 4 compressed · 4 substituted · 2 dropped

## Controls

- `LEFT/RIGHT`: Walk left/right and scroll the 2D tile world
- `UP/DOWN`: Aim block reticle (above, ahead, or below feet) / move crafting cursor
- `A`: Jump (or Craft selected recipe in Crafting menu)
- `B`: Use hotbar item: mine block with Pickaxe or place selected block
- `SELECT`: Cycle hotbar slot (PICK / DIRT / WOOD / STNE / PLNK / TRCH)
- `START`: Start game from Title or toggle 2x2 Pocket Crafting overlay

## Screens

- **BlockCraft '89 Title** (`title`): Pixel-art block banner introducing the 3D->2D DMG sandbox and controls.
- **2D Scrolling Voxel World + HUD** (`world`): Playable 64x16 side-view terrain with sprite miner, target reticle, mob, and Window HUD.
- **Pocket Crafting Menu** (`craft`): Convert harvested wood/ore/stone into planks, torches, and upgraded stone pickaxe.

## Kept (Direct Port) (3)

- **Procedural Terrain, Trees & Ores** (`procedural_terrain`, priority `core`, requires: `none`)
  - **Why:** Deterministic LCG heightmap + trees + stone + ore + bedrock fits in 1 KB of WRAM.
  - **Evidence:** `Seeded heightmap + tree/ore placement loop.`
- **Block Mining & Resource Drops** (`block_mining`, priority `core`, requires: `none`)
  - **Why:** Pressing B with Pickaxe breaks targeted solid blocks (except bedrock) and increments inventory counters.
  - **Evidence:** `Primary sandbox harvesting mechanic.`
- **Block Placement & Building** (`block_placement`, priority `core`, requires: `none`)
  - **Why:** Pressing B with a block slot selected places that block into any adjacent empty non-overlapping tile.
  - **Evidence:** `Primary sandbox construction mechanic.`

## Compressed (Era-Scaled) (4)

- **Hotbar & Resource Inventory** (`hotbar_inventory`, priority `core`, requires: `none`)
  - **Retro form:** Non-scrolling 2-row DMG Window HUD showing active slot, count, hearts, and day/night badge.
  - **Why:** Compressed from 9+27 inventory slots into 6 core hotbar slots fitting 20 tile columns.
  - **Evidence:** `Bottom HUD bar for tool/block selection.`
- **2x2 Pocket Crafting** (`pocket_crafting`, priority `core`, requires: `none`)
  - **Retro form:** 3-recipe Pocket Crafting overlay (1 WOOD -> 4 PLNK, 1 WOOD+1 ORE -> 4 TRCH, 3 STNE -> STONE PICK).
  - **Why:** Menu recipes preserve progression without requiring mouse drag-and-drop onto a 3x3 grid.
  - **Evidence:** `Core progression loop from wood -> planks -> tools/torches.`
- **Day/Night Cycle** (`day_night_cycle`, priority `enhance`, requires: `none`)
  - **Retro form:** Periodic DMG BGP_REG palette shift across Day (0xE4), Dusk (0xD2), and Night (0x93) with HUD indicator.
  - **Why:** Authentic 4-shade palette cycling conveys day/night atmosphere with zero extra VRAM cost.
  - **Evidence:** `Time-of-day sky/lighting progression.`
- **Patrolling Hostile Mob** (`hostile_mob`, priority `enhance`, requires: `none`)
  - **Retro form:** Single hopping Slime sprite patrolling the surface meadow that drops ore when bonked with Pickaxe.
  - **Why:** Fits comfortably within DMG OAM sprite budget while preserving survival action.
  - **Evidence:** `Basic survival tension (slime/creeper archetype).`

## Substituted (Era-Authentic Replacement) (4)

- **3D Voxel World Rendering** (`voxel_world_3d`, priority `core`, requires: `gpu_3d`)
  - **Retro form:** 2D side-scrolling 64x16 tilemap world (8x8 custom 2bpp DMG tiles) with hardware SCX scrolling.
  - **Why:** Game Boy DMG-01 has no 3D GPU (gpu_3d: none); 2D side-view slice preserves vertical digging, surface trees, and sky building cleanly.
  - **Evidence:** `Core 3D first-person voxel engine (OpenGL/DirectX/WebGL cube chunks).`
- **First-Person 3D Camera & Mouse Look** (`fp_mouse_look`, priority `core`, requires: `gpu_3d, pointer`)
  - **Retro form:** D-Pad directional targeting reticle (OAM sprite) selecting the adjacent tile ahead, above, or below the miner.
  - **Why:** DMG has no 3D camera or mouse pointer; a visible 1-tile aim cursor makes mining and building instant with D-Pad.
  - **Evidence:** `Standard mouse-look + WASD 3D raycast interaction model.`
- **Infinite Streaming Worlds & Region Save Files** (`infinite_chunk_saves`, priority `enhance`, requires: `filesystem`)
  - **Retro form:** Fixed 64x16 (1024-tile) seeded world in WRAM with instant reset.
  - **Why:** 32 KB ROM-only DMG build avoids large disk region files while keeping exploration snappy.
  - **Evidence:** `Anvil region files on disk.`
- **3D Positional Audio & Orchestral Soundtrack** (`spatial_3d_audio`, priority `flavor`, requires: `audio_voice`)
  - **Retro form:** DMG APU Channel 1 (pulse) and Channel 4 (noise) chiptune SFX for jump, mine crunch, place thud, and craft chime.
  - **Why:** Game Boy lacks PCM/3D audio streams; hardware synth SFX gives authentic handheld feedback.
  - **Evidence:** `OpenAL stereo/positional audio engine.`

## Dropped (Out-of-Era / Unsupported) (2)

- **Online Multiplayer / Realms** (`multiplayer_realms`, priority `flavor`, requires: `network, auth`)
  - **Why:** Requires network and auth (unsupported on DMG-01); 1-player portable cartridge focus.
  - **Evidence:** `Client-server multiplayer protocol.`
- **Slash Commands & Text Chat** (`chat_commands`, priority `flavor`, requires: `keyboard_full, network`)
  - **Why:** Requires full keyboard and network; unnecessary for single-player Game Boy controls.
  - **Evidence:** `In-game chat overlay.`
