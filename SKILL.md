---
name: demake-everything
description: "Use when demaking a modern app or game to a retro platform."
version: 0.1.0
---

# Demake Everything (`dmk`) Workflow

Use this workflow whenever translating a modern app or game onto a retro hardware target.

## Pipeline

1. **Inspect (`source-spec.yaml`)**:
   - Examine the modern target's source code, live UI, or REA evidence bundle.
   - Extract its core loop, screens/views, state model, inputs, visual/audio identity, and feature list.
   - Tag every feature with `priority` (`core`, `enhance`, `flavor`) and explicit `requires` capabilities (e.g., `network`, `auth`, `pointer`, `filesystem`, `gpu_3d`, `realtime_clock`, `high_res_text`, `audio_voice`).
   - Record concrete `evidence` paths or observations for every extracted feature.
2. **Load Target Rules (`targets/<platform>/platform.yaml`)**:
   - Read the target hardware envelope (CPU, RAM, ROM/disk ceiling, resolution, palette, audio, input buttons) and capability matrix (`none` vs supported).
3. **Triage & Plan (`demake-plan.yaml`)**:
   - Account for 100% of features in `source-spec.yaml` using one disposition:
     - `keep`: direct port that fits hardware & capabilities.
     - `compress`: downscaled/abstracted to fit screen, RAM, or input limits.
     - `substitute`: era-authentic local replacement for a missing modern capability (e.g., baked deterministic engine replacing cloud HTTP API; password/SRAM replacing cloud DB).
     - `drop`: impossible or non-essential on target; document rationale cleanly.
   - Map every modern control onto valid buttons declared in `platform.yaml`.
   - Define a deterministic `qa_script` (button steps + frame captures) to prove the core loop works.
4. **Validate (`python3 -m dmk check <dir>`)**:
   - Run the deterministic gate BEFORE writing target code. Fix any capability violations (e.g., `keep` on a `network: none` platform), missing features, or illegal button mappings.
   - Render the Cut Sheet with `python3 -m dmk cutsheet <dir>`.
5. **Build (`python3 -m dmk build <dir>`)**:
   - Start from `targets/<platform>/skeleton/` when creating a new showcase.
   - Create original clean-room pixel art, tiles, and audio; never copy copyrighted ROMs, BIOSes, or assets.
   - Generate multi-tile structures, backdrops, and props with `python3 -m dmk art <scene.py> --target <id> --out <dir> --preview` (or `builtin:martian_compound`) and inspect `preview.png` before packing ROMs.
   - Bake or validate low-poly 3D assets with `python3 -m dmk mesh bake <input.obj|input.glb|builtin:retro_totem> --preset ps1|n64|dkc --out <dir> --preview --json` (six-panel `preview.png`, `model.glb`, `mesh_report.json`) and `python3 -m dmk mesh check <model.glb> --preset ps1|n64 --json`.
   - Compile via the Target Pack build script and verify binary size and header/budget checks pass.
6. **Emulate & Verify (`python3 -m dmk qa <dir>`)**:
   - Boot the real compiled binary/ROM in the target headless emulator.
   - Run the scripted input trace, verify non-blank & motion checks, and visually inspect the real framebuffer contact sheet before calling the demake done.
