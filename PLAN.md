# Demake Everything — Architecture & Phased Plan

## Goal

Build a clean, agent-agnostic framework for taking any modern app or game and demaking it onto a retro computing platform (Game Boy, NES, MS-DOS, Windows 3.1, Amiga, etc.) with:

1. **Evidence-backed extraction** of modern features and capability requirements (`source-spec.yaml`).
2. **Declarative era rules** per target platform (`platform-spec.yaml`).
3. **Deterministic pre-build triage** (`demake-plan.yaml` + `dmk check`) so impossible features (e.g., live HTTP/WebSockets on Game Boy or Atari) are explicitly `substitute`d or `drop`ped in a reviewable Cut Sheet instead of failing mid-build.
4. **Real compiled binaries/ROMs** checked against hard hardware budgets.
5. **Real headless emulator verification** with scripted controller/keyboard traces and authentic framebuffer captures.

## Phased Roadmap

### Phase 0 — Spine & Deterministic Gate (Implemented)
- Draft 2020-12 JSON Schemas for `source-spec`, `platform-spec`, and `demake-plan`.
- `dmk check`: schema validation + capability legality gate + full feature coverage + control-button validation.
- `dmk cutsheet`: auto-generated `CUTSHEET.md` summarizing Kept / Compressed / Substituted / Dropped features.
- `SKILL.md`: portable agent workflow.

### Phase 1 — Portable Console Vertical Slice: Game Boy DMG-01 (Implemented)
- Target Pack `targets/gameboy/` using GBDK-2020 (`lcc`, C -> `.gb` ROM), 32 KB default ROM ceiling, DMG header verification, and reusable starter skeleton.
- `dmk qa` adapter targeting `emu-qa` (Mesen2 headless server) for scripted button traces, non-blank/motion assertions, and real DMG framebuffer contact sheets.
- Showcase #1: `showcases/agent-chat-gb` — demake of `Example-React-AI-Chat-App` (2026 React/SSE/Inngest/Postgres agent app -> 1989 DMG cartridge).

### Phase 2 — Retro PC Vertical Slice: MS-DOS & Windows 3.1
- Prove the 3-file IR generalizes beyond cartridge consoles.
- `targets/dos/`: OpenWatcom / DJGPP toolchain + headless DOSBox-X runner (keyboard + mouse + local filesystem + text/Mode 13h VGA).
- `targets/win31/`: OpenWatcom Win16 `.exe` + booted Win 3.1 disk snapshot in DOSBox-X/QEMU for demaking modern SaaS/Electron UIs into 16-bit MDI dialogs.

### Phase 3 — Packaging, REA Bridge & Playable Web Showcases
- Optional MCP server wrapper around `dmk` + `skills.sh` packaging.
- Stage 1 adapter to ingest `morluto/rea` evidence snapshots for closed-source modern binaries/apps.
- Static showcase bundle generator with in-browser emulators (`jsnes`, Game Boy WASM, `js-dos`, `v86`) alongside the Cut Sheet.

### Phase 4 — Community Target Packs
- NES (`cc65` / `create-nes-game` + `emu-qa` / `rgqa`).
- Amiga (`vbcc` + `FS-UAE`), Atari 2600 (`dasm` + `Stella`), C64 (`cc65` + `VICE`), Palm OS.

## Platform and feature roadmap

The full proposed platform catalogue, feature list and epic order is in [docs/ROADMAP.md](docs/ROADMAP.md).
