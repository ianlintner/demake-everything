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

<p align="center">
  <a href="https://ianlintner.github.io/demake-everything/#blockcraft-snes">
    <img src="docs/media/blockcraft-snes.png" alt="BlockCraft '93 on the SNES: title screen, spawn with hearts HUD and hotbar, mining crack, and the night palette" width="560" />
  </a>
  <br />
  <sub><b>BlockCraft '93</b> — the same sandbox levelled up to a 16-bit SNES cartridge: parallax layers, 12-button controls, tool tiers, crafting table + furnace, zombies at night, SRAM saves. Frames captured by headless Mesen2 QA.</sub>
</p>

**Play the showcases live in your browser:** [ianlintner.github.io/demake-everything](https://ianlintner.github.io/demake-everything/)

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

# Upgrade a schema 1.0 file to 2.0 (prints to stdout; --write edits in place)
python3 -m dmk migrate tests/fixtures/v1/agent-chat-plan.yaml

# Generate human-readable Cut Sheet from the validated plan
python3 -m dmk cutsheet showcases/agent-chat-gb

# Compile the Game Boy ROM via GBDK-2020 and verify ROM header + size budget
python3 -m dmk build showcases/agent-chat-gb

# Run headless emulator QA via emu-qa (Mesen2) and capture real framebuffer frames
python3 -m dmk qa showcases/agent-chat-gb

# SNES target: install PVSnesLib 4.8.0 (or set PVSNESLIB_HOME), then
python3 -m dmk build showcases/blockcraft-snes   # LoROM header + checksum verified
python3 -m dmk qa showcases/blockcraft-snes      # RAM asserts resolve symbols from the .sym file

# Assemble the self-contained playable web showcase into site/
python3 -m dmk web -o site
python3 -m http.server --directory site 8080
```

## Teleprinter Room

`tty/` in the built site (linked from the hub as "Teleprinter Room") is a teleprinter that runs entirely in
the page: paper that feeds and scrolls back, a print head, 10 characters a second (or 3x, or instant), an
uneven ribbon, and tear-off of the printed paper as text, PNG and PDF made in the browser. With nothing
connected, typed keys print through the device core (local echo), a built-in demo tape prints and can be
stopped, and paper-out and paper jams can be switched on (both are off by default). It is plain ES
modules under `web/tty/`, with no build step, no third-party code and no request to another host, so it
works offline once the site is loaded.

Tests: `node --test tests/js/tty/*.test.mjs` (core, pacing, faults, station, export, goldens in
`tests/fixtures/tty/`), `python3 -m unittest tests.test_web_tty tests.test_web_tty_browser`, and the
headless-Chromium check `DMK_BROWSER_TESTS=1 python3 -m unittest tests.test_web_tty_browser` after
`python3 -m dmk web -o site` (it runs `tools/verify_web_tty.mjs`).

## Teleprinter target (`tty-asr33`)

The first line-printer pack. It builds a transcript and a paper tape instead of a ROM, needs Node.js
26.13.1 (Linux x64) in `DMK_NODE_HOME`, and is checked by the `terminal` QA adapter at 10 characters per
second. Install, instruction set and hardware sources: `targets/tty-asr33/SOURCES.md`.

```bash
python3 -m dmk build targets/tty-asr33/conformance
python3 -m dmk qa targets/tty-asr33/conformance    # about 15 s of real printing
python3 -m dmk conformance tty-asr33
```

## New target packs and conformance

```bash
python3 -m dmk new-target mybox --paradigm tilemap --artifact rom:mybox-rom   # refuses to overwrite
EMU_QA_URL=http://localhost:8095 python3 -m dmk conformance gameboy           # build, QA, write results/
python3 -m dmk targets          # conformant packs only
python3 -m dmk targets --all    # every pack, with status and reason
```

A pack is listed when every profile it declares has a committed `conformance/results/<profile or default>.json`
with `ok: true` whose `artifact_sha256` matches the committed skeleton in `conformance/build/` (SPEC-V2 section 5).
Results come from a real `dmk conformance` run; never write one by hand.

## Layout

- `SKILL.md` — Agent-agnostic workflow for Hermes, Claude Code, and Codex.
- `PLAN.md` — Phased roadmap (Game Boy -> MS-DOS/Win 3.1 -> Packaging/REA bridge -> Community Target Packs).
- `schemas/` — Draft 2020-12 JSON Schemas for the 3-file IR.
- `dmk/` — Python CLI (`targets`, `check`, `cutsheet`, `build`, `qa`, `web`) and emulator adapters.
- `targets/` — Pluggable Target Packs (`targets/gameboy/` via GBDK-2020, `targets/snes/` via PVSnesLib, `targets/tty-asr33/` via Node.js).
- `showcases/` — End-to-end verified demakes (`showcases/agent-chat-gb/`, `showcases/blockcraft-gb/`, `showcases/blockcraft-snes/`).
- `web/` — Playable web showcase shell: vendored MIT cores, `binjgb` for Game Boy (`web/vendor/LICENSE.binjgb`) and a reproducible LakeSnes WebAssembly build for SNES (`web/vendor/LICENSE.lakesnes`, `tools/lakesnes/`). Both play on a canvas in the page with no iframe and no third-party host; check with `node tools/verify_web_snes.mjs` (headless Chromium).

## Showcases

- **`showcases/agent-chat-gb` (Agent Chat '89):** Demake of a 2026 agentic React + SSE + Postgres + OTel chat app (`Example-React-AI-Chat-App`) into a 32 KB 1989 DMG Game Boy cartridge with typed routing, plan progress, interactive `[A] Approve / [B] Deny` tool gates, citations, DMG APU sound effects, and dark/light Instrument Panel palette switching.
- **`showcases/blockcraft-gb` (BlockCraft '89):** 3D -> 2D demake of single-player voxel sandbox survival (Minecraft loop) into a 32 KB DMG Game Boy cartridge with custom 2bpp pixel-art tiles, OAM player/reticle/slime sprites, hardware `SCX` scrolling, non-scrolling Window hotbar HUD, block mining, 2x2 Pocket Crafting, block placement, day/night palette cycling, and DMG APU SFX.
- **`showcases/blockcraft-snes` (BlockCraft '93):** The 16-bit sequel cut of the same source spec on a 256 KB LoROM SNES cartridge. Mode 1 layers (BG1 64x32 world of 16x16 blocks, BG2 half-speed parallax mountains, BG3 HUD), all 12 SNES buttons (B jump, Y mine/attack, A place/eat, X crafting, L/R hotbar, START pause, SELECT save), 20 block types, 9-slot sprite hotbar, wood/stone/iron/diamond pick tiers, 12 recipes gated by a placed crafting table or furnace, sand gravity, caves and depth-banded ores, 10-heart health with fall damage and apples, slimes by day and zombies by night, a six-step CGRAM day/night palette cycle, battery SRAM save/continue, and six synthesized SPC700 sample SFX. QA asserts game RAM (mine, place, craft, pause, night) by symbol name.
