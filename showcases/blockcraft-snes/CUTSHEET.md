# Demake Cut Sheet — BlockCraft '93 (2D Super Nintendo Demake)

- **Modern Source:** `3D Voxel Sandbox Survival (Minecraft-style 1P)` (`3D single-player voxel sandbox survival (Minecraft canonical loop)`)
- **Retro Target:** Super Nintendo Entertainment System (SNES / Super Famicom) (1990-1993 Home Console 16-bit)
- **Hardware Envelope:** Ricoh 5A22 (WDC 65C816) @ 3.58 MHz, 128 KB RAM, 256x224 (256 colors), max 256 KB ROM
- **Feature Triage:** 5 kept · 5 compressed · 6 substituted · 2 dropped

## Controls

- `LEFT/RIGHT`: Walk (camera follows across a 64x32 block world)
- `UP/DOWN`: Swing the aim reticle through 6 positions (above head to below feet) / move menu cursor
- `B`: Jump
- `Y`: Hold to mine the targeted block (crack overlay shows progress) / tap to attack a mob
- `A`: Place the selected block, eat an apple, or craft the highlighted recipe
- `L/R`: Cycle the 9-slot hotbar
- `X`: Open / close the crafting menu
- `START`: Start a new world from the title, pause with a controls card, respawn after death
- `START+SELECT`: From the pause card, SELECT rests until the next nightfall or sunrise
- `SELECT`: Save the world to battery SRAM (X on the title screen continues it)

## Screens

- **BlockCraft '93 Title** (`title`): Block-built logo over a live attract-mode pan of a generated world, with New World / Continue Save.
- **Layered 2D World + HUD** (`world`): Mode 1 playfield: BG1 16x16 blocks, BG2 half-speed parallax mountains, BG3 hearts/day HUD and 9-slot sprite hotbar.
- **Crafting Menu** (`craft`): 12 recipes across hand, crafting table, and furnace stations with live READY/NEED/TABLE status.
- **Pause + Controls Card** (`pause`): Full 12-button control reference, current pick tier, world seed, and rest-till-night/day.

## Kept (Direct Port) (5)

- **Procedural Terrain, Trees & Ores** (`procedural_terrain`, priority `core`, requires: `none`)
  - **Why:** Seeded rolling heightmap, trees, sand beach, cave worms, coal/iron/diamond ore depth bands, and bedrock fit in a 2 KB WRAM world.
  - **Evidence:** `Seeded heightmap + tree/ore placement loop.`
- **Block Mining & Resource Drops** (`block_mining`, priority `core`, requires: `none`)
  - **Why:** Hold Y to mine with per-block hardness, a 4-stage crack overlay sprite, and item drops (leaves can drop apples).
  - **Evidence:** `Primary sandbox harvesting mechanic.`
- **Block Placement & Building** (`block_placement`, priority `core`, requires: `none`)
  - **Why:** A places the selected block into any empty, non-overlapping aimed tile; torches, glass, tables and furnaces are placeable.
  - **Evidence:** `Primary sandbox construction mechanic.`
- **Tool Tiers & Mining Hardness** (`tool_tiers`, priority `core`, requires: `none`)
  - **Why:** Wood/stone/iron/diamond picks gate stone, iron ore, and diamond ore and scale mining speed; stone sword triples melee damage.
  - **Evidence:** `Tiered tool progression (wood -> stone -> iron -> diamond).`
- **Falling Sand & Gravity Blocks** (`gravity_blocks`, priority `flavor`, requires: `none`)
  - **Why:** Sand falls into empty space when placed or when the block under it is mined.
  - **Evidence:** `Block physics update.`

## Compressed (Era-Scaled) (5)

- **Hotbar & Resource Inventory** (`hotbar_inventory`, priority `core`, requires: `none`)
  - **Retro form:** 9-slot sprite hotbar with per-item counts (max 99) fed from a 20-item inventory; L/R cycles the slot.
  - **Why:** Keeps the 9-slot hotbar identity; the 27-slot backpack grid is folded into auto-filled hotbar slots.
  - **Evidence:** `Bottom HUD bar for tool/block selection.`
- **2x2 Pocket Crafting** (`pocket_crafting`, priority `core`, requires: `none`)
  - **Retro form:** Hand recipes (planks, sticks, crafting table, torches) in a D-pad recipe list instead of a 2x2 grid.
  - **Why:** Menu recipes keep the progression without drag-and-drop.
  - **Evidence:** `Core progression loop from wood -> planks -> tools/torches.`
- **Day/Night Cycle** (`day_night_cycle`, priority `enhance`, requires: `none`)
  - **Retro form:** Six-step full CGRAM palette swap (day, dusk x2, night, dawn x2) over a 2-minute day; torches keep warm colours at night.
  - **Why:** 512-byte CGRAM DMA in vblank recolours every layer at zero CPU cost per pixel.
  - **Evidence:** `Time-of-day sky/lighting progression.`
- **Patrolling Hostile Mob** (`hostile_mob`, priority `enhance`, requires: `none`)
  - **Retro form:** Up to 3 mobs: daytime hopping slimes and night zombies that walk, jump ledges, knock back, and burn at sunrise.
  - **Why:** Small OBJ budget per mob (two 16x16 cells) keeps scanline sprite limits safe.
  - **Evidence:** `Basic survival tension (slime/creeper archetype).`
- **Health, Fall Damage & Food** (`health_hunger`, priority `enhance`, requires: `none`)
  - **Retro form:** 10 hearts on the BG3 HUD, fall damage after 4 blocks, mob damage with i-frames, slow regeneration, apples heal 3.
  - **Why:** Hunger bar dropped to keep the HUD to one strip; apples keep food meaningful.
  - **Evidence:** `Survival-mode health bar and hunger.`

## Substituted (Era-Authentic Replacement) (6)

- **3D Voxel World Rendering** (`voxel_world_3d`, priority `core`, requires: `gpu_3d`)
  - **Retro form:** Side-view 64x32 world of 16x16 blocks on BG1 (64x32-tile map, 4bpp, 4 palettes) with a half-speed BG2 parallax mountain range.
  - **Why:** SNES has no 3D GPU (gpu_3d: none); Mode 1 layering gives depth cues the Game Boy cut could not.
  - **Evidence:** `Core 3D first-person voxel engine (OpenGL/DirectX/WebGL cube chunks).`
- **First-Person 3D Camera & Mouse Look** (`fp_mouse_look`, priority `core`, requires: `gpu_3d, pointer`)
  - **Retro form:** Six-position D-pad aim reticle sprite (above head, head, chest, feet, below-front, straight down) mirrored by facing direction.
  - **Why:** No pointer on the SNES pad; discrete aim keeps mining and building precise.
  - **Evidence:** `Standard mouse-look + WASD 3D raycast interaction model.`
- **Crafting Table & Furnace Smelting** (`crafting_stations`, priority `core`, requires: `pointer`)
  - **Retro form:** Station-gated recipe list: tools/furnace need a placed Crafting Table within 3 blocks; iron ingots and glass need a placed Furnace.
  - **Why:** No pointer for the 3x3 grid; proximity gating preserves why you build a table and furnace.
  - **Evidence:** `Drag-and-drop 3x3 grid crafting UI plus furnace fuel/input slots.`
- **Dynamic Block Lighting & Smooth Sky** (`dynamic_lighting`, priority `enhance`, requires: `gpu_3d`)
  - **Retro form:** Night palette dims terrain globally while torch-warm palette entries stay bright.
  - **Why:** No per-pixel lighting hardware; palette-level lighting is the classic 16-bit answer.
  - **Evidence:** `Voxel light engine + shaders.`
- **Infinite Streaming Worlds & Region Save Files** (`infinite_chunk_saves`, priority `enhance`, requires: `filesystem`)
  - **Retro form:** Fixed 64x32 world saved (blocks, inventory, hotbar, position, clock) to 4 KB battery SRAM with SELECT; title screen offers Continue.
  - **Why:** Cartridge SRAM is the era-appropriate save medium; a bounded world fits in 2 KB.
  - **Evidence:** `Anvil region files on disk.`
- **3D Positional Audio & Orchestral Soundtrack** (`spatial_3d_audio`, priority `flavor`, requires: `audio_voice`)
  - **Retro form:** Six procedurally synthesised SFX (dig, break, place, jump, craft, hurt) loaded once as resident SPC700 BRR samples via snesmod.
  - **Why:** S-DSP sample playback gives crunchy tactile feedback; streaming orchestral audio does not fit the ARAM budget.
  - **Evidence:** `OpenAL stereo/positional audio engine.`

## Dropped (Out-of-Era / Unsupported) (2)

- **Online Multiplayer / Realms** (`multiplayer_realms`, priority `flavor`, requires: `network, auth`)
  - **Why:** No network on the SNES; 1-player couch cartridge focus.
  - **Evidence:** `Client-server multiplayer protocol.`
- **Slash Commands & Text Chat** (`chat_commands`, priority `flavor`, requires: `keyboard_full, network`)
  - **Why:** No keyboard or network; commands replaced by the pause/controls card.
  - **Evidence:** `In-game chat overlay.`
