# Demake Everything (`dmk`)

[![CI](https://github.com/ianlintner/demake-everything/actions/workflows/ci.yml/badge.svg)](https://github.com/ianlintner/demake-everything/actions/workflows/ci.yml) [![Playable Showcase](https://github.com/ianlintner/demake-everything/actions/workflows/pages.yml/badge.svg)](https://ianlintner.github.io/demake-everything/)

Take any modern app or game, extract its essential mechanics and capabilities, triage them through a declarative retro hardware contract, build a real era-accurate binary/ROM, and verify it in a headless emulator.

<p align="center">
  <a href="https://ianlintner.github.io/demake-everything/#blockcraft-gb">
    <img src="docs/media/blockcraft-gameboy.png" alt="BlockCraft '89 — a 3D voxel sandbox demaked into a 32 KB Game Boy ROM, running in the browser showcase" width="380" />
  </a>
  <br />
  <sub><b>BlockCraft '89</b> — a Minecraft-style 3D voxel sandbox demaked to a real 32 KB DMG Game Boy ROM. Click to play it in your browser.</sub>
</p>

**Play the Game Boy showcases live in your browser:** [ianlintner.github.io/demake-everything](https://ianlintner.github.io/demake-everything/)

Inspired by the evidence-driven workflow of `morluto/rea` (Reverse Engineer Anything), applied in reverse across eras: **modern software -> retro hardware** (Game Boy, NES, MS-DOS, Windows 3.1, Amiga, and beyond).

## Core Pattern

Every demake flows through a 3-file intermediate representation (IR) that cleanly separates *what the modern thing is* from *what the target era allows*:

1. `source-spec.yaml` — Platform-agnostic essence of the modern app/game: core loop, screens, inputs, visual/audio identity, and explicit capability requirements (`network`, `auth`, `pointer`, `filesystem`, `gpu_3d`, etc.).
2. `platform-spec.yaml` — Declarative Target Pack rules for a retro machine: CPU/RAM/ROM envelope, display/tile/palette limits, input buttons, capability flags, build script, and emulator adapter.
3. `demake-plan.yaml` — Explicit translation contract mapping every source feature to `keep`, `compress`, `substitute`, or `drop` (producing a reviewable **Cut Sheet**) plus control remapping and scripted emulator QA traces.

## Quick Start

```bash
# Validate IR schemas, era capabilities, and hardware budgets (deterministic, no LLM)
python3 -m dmk check showcases/agent-chat-gb

# Generate human-readable Cut Sheet from the validated plan
python3 -m dmk cutsheet showcases/agent-chat-gb

# Compile the Game Boy ROM via GBDK-2020 and verify ROM header + size budget
python3 -m dmk build showcases/agent-chat-gb

# Run headless emulator QA via emu-qa (Mesen2) and capture real framebuffer frames
python3 -m dmk qa showcases/agent-chat-gb

# Assemble the self-contained playable Game Boy web showcase into site/
python3 -m dmk web -o site
python3 -m http.server --directory site 8080
```

## Layout

- `SKILL.md` — Agent-agnostic workflow for Hermes, Claude Code, and Codex.
- `PLAN.md` — Phased roadmap (Game Boy -> MS-DOS/Win 3.1 -> Packaging/REA bridge -> Community Target Packs).
- `schemas/` — Draft 2020-12 JSON Schemas for the 3-file IR.
- `dmk/` — Python CLI (`targets`, `check`, `cutsheet`, `build`, `qa`, `web`) and emulator adapters.
- `targets/` — Pluggable Target Packs (`targets/gameboy/` first).
- `showcases/` — End-to-end verified demakes (`showcases/agent-chat-gb/`, `showcases/blockcraft-gb/`).
- `web/` — Playable Game Boy DMG web showcase shell + vendored MIT `binjgb` WASM core (`web/vendor/LICENSE.binjgb`).

## Showcases

- **`showcases/agent-chat-gb` (Agent Chat '89):** Demake of a 2026 agentic React + SSE + Postgres + OTel chat app (`Example-React-AI-Chat-App`) into a 32 KB 1989 DMG Game Boy cartridge with typed routing, plan progress, interactive `[A] Approve / [B] Deny` tool gates, citations, DMG APU sound effects, and dark/light Instrument Panel palette switching.
- **`showcases/blockcraft-gb` (BlockCraft '89):** 3D -> 2D demake of single-player voxel sandbox survival (Minecraft loop) into a 32 KB DMG Game Boy cartridge with custom 2bpp pixel-art tiles, OAM player/reticle/slime sprites, hardware `SCX` scrolling, non-scrolling Window hotbar HUD, block mining, 2x2 Pocket Crafting, block placement, day/night palette cycling, and DMG APU SFX.
