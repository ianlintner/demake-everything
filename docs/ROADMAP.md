# Demake Everything: platform and feature roadmap

Status: **proposal, awaiting owner approval.** Nothing here is cut into tickets yet.
Approving this document locks the scope for the first kanban cut (see [Proposed epics](#proposed-epics)).

## How to read this

- **Shipped** means a target pack, a showcase, a verified build and a headless QA run exist on `main`.
- **Wave 1 to 3** is the proposed order. **Stretch** is listed so it is not forgotten; it is not planned.
- Hardware figures are planning numbers written from memory. Each target pack must cite a source for its
  `platform.yaml` when it is written.
- See [the audit](LICENCES.md) for binding verdicts, including blocked tools. Named candidates are not approvals.
  Stretch targets are outside this audit. Shipped describes implementation, not clearance.

## Ground rules (unchanged)

1. Clean room. Original code, art, sound and text only. No ripped assets, no vendor logos, no copied manuals.
2. Playable first, not 1:1. Every cut is recorded in a Cut Sheet.
3. Real artifacts. Every target produces a real ROM, disk image, executable or transcript, checked against
   the platform's hard budgets.
4. Real verification. Every showcase passes a scripted headless run with assertions, not only screenshots.
5. Nothing unredistributable in the repo or on Pages: no proprietary BIOS, Kickstart, KERNAL, Windows or VMS images.
6. The web hub bundles only permissively licensed emulator cores (MIT, BSD, Apache, zlib). GPL cores are
   fine on the QA server, which is not distributed.
7. Browser first. The aim is that every planned target ends up playable in the page, through WebAssembly
   builds of permissive cores or our own TypeScript cores. A target may ship first with a download and a
   captured clip, but that is a stopgap, not the end state (owner decision, 2026-12-10).

---

## Part 1: Platform catalogue

Columns: target id, machine, year, what makes it distinctive for a demake, toolchain, headless QA emulator,
in-browser player, wave.

### 1.1 Home consoles

| id | Machine | Year | Defining limits | Toolchain | QA | Web player | Wave |
|---|---|---|---|---|---|---|---|
| `snes` | Super Nintendo | 1990 | 256x224, 256 colours, 4 layers, 12 buttons, SRAM | PVSnesLib 4.8.0 | Mesen2 | LakeSnes MIT: bundle patched manifest build only; SPC boot ROM removed; web player: shipped | **Shipped** |
| `nes` | Nintendo Entertainment System | 1983 | 256x240, 25 colours on screen, 8 sprites per line, 2 KB RAM | GBDK-2020 (`nes` port; cc65 fallback not implemented) | Mesen2 | ROM download + QA clip; jsnes (Apache-2.0) or NesJs (MIT): link out only, pending `WEB-CORES` | **Shipped** |
| `sms` | Sega Master System | 1985 | 256x192, 32 of 64 colours, 2 buttons | GBDK-2020 `sms` port | Mesen2 | jsSMS and Gearsystem (GPLv3): link out only; own core later (C14) | 1 |
| `pcengine` | PC Engine / TurboGrafx-16 | 1987 | 8-bit CPU with 16-bit video, 482 colours, 2 buttons | HuC or cc65 `pce` | Mesen2 | jspce (MIT): link out only; quality not assessed | 2 |
| `genesis` | Sega Mega Drive / Genesis | 1988 | 320x224, 61 of 512 colours, FM synth, 3 or 6 buttons | SGDK | BlastEm or MAME | jgenesis (GPLv3): link out only; own core later (C14) | 2 |
| `atari2600` | Atari 2600 (VCS) | 1977 | 128 bytes of RAM, no framebuffer, 2 sprites, 1 button | cc65 `atari2600` or dasm | Stella or MAME | 6502.ts / Stellerator (MIT): link out only | 2 |
| `atari7800` | Atari 7800 | 1986 | display-list sprites, 2 buttons | cc65 `atari7800` | MAME | No player cleared (C12) | 3 |
| `colecovision` | ColecoVision | 1982 | 256x192, 16 colours, keypad controller | SDCC or z88dk | MAME | blocked: needs a BIOS ROM | Stretch |
| `intellivision` | Intellivision | 1979 | 16-way disc, 12-key keypad with overlays | IntyBASIC | MAME | blocked: needs an EXEC ROM | Stretch |
| `vectrex` | Vectrex | 1982 | vector display, no pixels | CMOC | MAME | own vector renderer (shared with `crt-tek4010`) | Stretch |
| `neogeo` | Neo Geo | 1990 | huge sprites, no tile background | ngdevkit | MAME | blocked: needs a BIOS ROM | Stretch |
| `ps1` | PlayStation | 1994 | first 3D target: affine textures, no z-buffer | PSn00bSDK | DuckStation or MAME | Not audited (stretch) | Stretch (owner call D5) |
| `n64` | Nintendo 64 | 1996 | 3D with a tiny texture cache | libdragon | ares or MAME | Not audited (stretch) | Stretch (owner call D5) |
| `saturn` | Sega Saturn | 1994 | quads, two video chips | libyaul | Mednafen or MAME | Not audited (stretch) | Stretch (owner call D5) |

### 1.2 Handhelds

| id | Machine | Year | Defining limits | Toolchain | QA | Web player | Wave |
|---|---|---|---|---|---|---|---|
| `gameboy` | Game Boy (DMG) | 1989 | 160x144, 4 shades, 8 buttons | GBDK-2020 | Mesen2 | binjgb patched build (original palettes) | **Shipped** |
| `gbc` | Game Boy Color | 1998 | 160x144, 56 colours, double-speed CPU | GBDK-2020 | Mesen2 | binjgb patched build (original palettes) | **Shipped** |
| `gamegear` | Sega Game Gear | 1990 | 160x144, 32 of 4096 colours | GBDK-2020 `gg` port | Mesen2 | No bundle; shares future SMS core (C14) | 1 |
| `gba` | Game Boy Advance | 2001 | 240x160, 15-bit colour, affine layers, 10 buttons | devkitARM + libtonc, or Butano | Mesen2 | mGBA (MPL-2.0): link out only; D1 open | 2 |
| `lynx` | Atari Lynx | 1989 | 160x102, hardware sprite scaling | cc65 `lynx` | MAME | Not audited (stretch) | Stretch |
| `wonderswan` | WonderSwan | 1999 | 224x144, plays upright or sideways | Wonderful toolchain | Mesen2 | Not audited (stretch) | Stretch |
| `ngpc` | Neo Geo Pocket Color | 1999 | 160x152, clicky stick | ngpcraft or asm | MAME | Not audited (stretch) | Stretch |
| `virtualboy` | Virtual Boy | 1995 | red on black, stereo 3D | VUEngine | Mednafen | Not audited (stretch) | Stretch |
| `lcd-handheld` | Generic segment-LCD handheld | 1980 | fixed segments that are on or off, 2 to 4 buttons, beeper | own tiny VM | own simulator | own simulator (clean room) | 3 |

### 1.3 8-bit home computers

| id | Machine | Year | Defining limits | Toolchain | QA | Web player | Wave |
|---|---|---|---|---|---|---|---|
| `c64` | Commodore 64 | 1982 | 320x200, 16 fixed colours, 8 sprites, SID sound | cc65 or llvm-mos | VICE | floooh/chips and Open ROMs: link out only | 2 |
| `zxspectrum` | ZX Spectrum 48K | 1982 | 256x192, attribute clash (2 colours per 8x8 cell), rubber keys | z88dk | Fuse or MAME | floooh/chips and Open82: link out only | 2 |
| `apple2` | Apple II / IIe | 1977 | 40x24 text, 6-colour hi-res with artifact colour | cc65 | MAME | apple2js: link out only; ROM blocked | 2 |
| `vic20` | Commodore VIC-20 | 1980 | 22x23 characters, 5 KB RAM | cc65 | VICE | floooh/chips: link out only; no firmware cleared | 3 |
| `pet` | Commodore PET | 1977 | 40x25 green text, character graphics only | cc65 | VICE | No player cleared (C12) | 3 |
| `atari8` | Atari 400/800 | 1979 | display lists, player/missile graphics | cc65 `atari` | Atari800 or MAME | No player cleared (C12) | 3 |
| `zx81` | Sinclair ZX81 | 1981 | 32x24 black on white, 1 KB RAM | z88dk | MAME | No player cleared (C12) | 3 |
| `cpc` | Amstrad CPC 464 | 1984 | 160x200 at 16 colours of 27 | z88dk or SDCC | MAME | floooh/chips: link out only; no firmware cleared | 3 |
| `msx` | MSX1 | 1983 | 256x192, 16 colours, 4 sprites per line | z88dk, or GBDK-2020 `msxdos` | openMSX (C-BIOS) | WebMSX blocked: missing grant; C-BIOS link only | 3 |
| `bbc` | BBC Micro | 1981 | 8 screen modes, Teletext mode 7 | cc65 or beebasm | MAME | jsbeeb (GPLv3): link out only | 3 |
| `trs80` | TRS-80 Model I/III | 1977 | 64x16 white text, 128x48 block graphics | z88dk | MAME | lkesteloot/trs80 (MIT): link out only | 3 |
| `coco` | TRS-80 Color Computer | 1980 | 6809 CPU, 4-colour graphics | CMOC | MAME | Not audited (stretch) | Stretch |
| `ti99` | TI-99/4A | 1981 | 16-bit CPU, 256 bytes of fast RAM | gcc-tms9900 | MAME | Not audited (stretch) | Stretch |
| `oric` | Oric-1 / Atmos | 1983 | serial colour attributes | cc65 `atmos` | MAME | Not audited (stretch) | Stretch |

### 1.4 16-bit and 32-bit computers

| id | Machine | Year | Defining limits | Toolchain | QA | Web player | Wave |
|---|---|---|---|---|---|---|---|
| `amiga` | Commodore Amiga 500 | 1987 | 32 of 4096 colours, blitter, copper, mouse | vbcc or bebbo gcc | FS-UAE with AROS ROM | No core cleared; AROS ROM blocked | 3 |
| `atarist` | Atari ST | 1985 | 16 of 512 colours, or 640x400 mono | vbcc or MiNT gcc | Hatari with EmuTOS | No core cleared; EmuTOS link only | 3 |
| `mac-classic` | Macintosh 128K / Plus | 1984 | 512x342, 1-bit black and white, one-button mouse | Retro68 (not audited) | Mini vMac or MAME | blocked: needs a ROM | Stretch |
| `x68000` | Sharp X68000 | 1987 | arcade-class sprites | elf2x68k gcc | MAME | Not audited (stretch) | Stretch |
| `pc98` | NEC PC-9801 | 1982 | 640x400, 16 colours | OpenWatcom | MAME or NP2 | Not audited (stretch) | Stretch |
| `archimedes` | Acorn Archimedes | 1987 | early ARM, RISC OS | gcc | MAME | Not audited (stretch) | Stretch |

### 1.5 IBM PC display eras

One `dos` target pack, many **display profiles**. The same program is built once per profile and must stay
legal for that adapter. OpenWatcom v2 (16-bit real mode) and DOSBox-X are private QA tools; DJGPP blocked.
FreeDOS kernel: link only; no disk cleared. Keep the bare `.COM` path and matching `machine=` type.
PCjs (MIT) for MDA/CGA/EGA and v86 (BSD-2-Clause) for VGA: link only; no BIOS or fonts cleared.

| id | Adapter | Year | Mode | Colours | Wave |
|---|---|---|---|---|---|
| `pc-mda` | Monochrome Display Adapter | 1981 | 80x25 text only, 9x14 cells | 1, plus bright, underline, reverse | 1 |
| `pc-mda-green` / `-amber` / `-white` | MDA phosphor variants | 1981 | same as `pc-mda` | green, amber or paper-white phosphor | 1 |
| `pc-hercules` | Hercules Graphics Card | 1982 | 720x348 graphics | 1 (on any phosphor) | 2 |
| `pc-cga-text` | CGA text | 1981 | 40x25 and 80x25, code page 437 | 16 foreground, 8 background | 1 |
| `pc-cga` | CGA graphics | 1981 | 320x200 | 4, from fixed palettes (cyan/magenta/white, green/red/brown, cyan/red/white) | 1 |
| `pc-cga-bw` | CGA black and white | 1981 | 640x200, or text with colour burst off | 2, or grey ramp | 1 |
| `pc-cga-composite` | CGA on a composite TV | 1981 | 160x200 artifact colour | 16 | 2 |
| `pc-tandy` | Tandy 1000 / PCjr | 1984 | 160x200 and 320x200, 3-voice sound | 16 | 2 |
| `pc-ega` | Enhanced Graphics Adapter | 1984 | 320x200 and 640x350 | 16 of 64 | 1 |
| `pc-vga13h` | MCGA / VGA mode 13h | 1987 | 320x200 | 256 of 262,144 | 2 |
| `pc-vga12h` | VGA hi-res | 1987 | 640x480 | 16 | 2 |
| `pc-gui16` | 16-bit windowed desktop | 1990 | 640x480 window manager, mouse, dialogs | 16 | 3 (owner call D3) |

Sound profiles for the same pack: PC speaker (1-bit beeper), Tandy 3-voice, AdLib FM, Sound Blaster PCM.

### 1.6 Teleprinters, terminals and printers

These are our own clean-room simulators, written for the web hub, plus a `terminal` QA adapter that asserts
on transcripts. No third-party core is needed.

| id | Device | Year | Defining limits | Wave |
|---|---|---|---|---|
| `tty-asr33` | Teletype Model 33 ASR style teleprinter | 1963 | 72 columns, upper case only, 10 characters per second, paper roll, paper tape, bell | 1 |
| `tty-la36` | DECwriter II style dot-matrix terminal | 1974 | 132 columns, 30 characters per second, fanfold green-bar paper | 2 |
| `tty-typeball` | Typeball terminal (Selectric mechanism) | 1965 | about 15 characters per second, upper and lower case, tilt-and-rotate head | 3 |
| `tty-baudot` | 5-bit Baudot teleprinter | 1950s | 60 words per minute, letters and figures shift | Stretch |
| `lineprinter` | 132-column chain printer with a card reader | 1960s | batch only: submit a deck, wait, read the printout | 3 |
| `crt-adm3a` | Dumb glass terminal | 1976 | 80x24, no editing beyond cursor addressing | 2 |
| `crt-vt52` | VT52 class terminal | 1975 | 80x24, upper and lower case, simple escapes | 2 |
| `crt-vt100` | VT100 class terminal | 1978 | 80x24 or 132x24, ANSI escapes, smooth scroll, double-width lines | 1 |
| `crt-vt220` | VT220 class terminal | 1983 | amber, green or white phosphor, soft fonts | 3 |
| `crt-3270` | Block-mode mainframe terminal | 1971 | green forms: fill fields, press ENTER, whole screen is sent | 3 |
| `crt-tek4010` | Storage-tube vector terminal | 1972 | vectors that stay lit until a full-screen erase flash | 3 |
| `videotex` | Teletext / Minitel page | 1976 | 40x24, 8 colours, 2x3 mosaic blocks | 3 |

### 1.7 Minicomputers, mainframes and early micros behind the terminals

SIMH: unmodified private QA only (custom terms); browser build not cleared.
Guest software needs separate permission. No complete guest image cleared.

| id | System | Year | What a demake looks like | OS image status | Wave |
|---|---|---|---|---|---|
| `unix-v6` | Research Unix 6th Edition, PDP-11/40 | 1975 | K&R C compiled inside the guest, edited with `ed`, on a teleprinter | Caldera 2002: link only; no disk cleared | 2 |
| `unix-v7` | Research Unix 7th Edition, PDP-11/45 | 1979 | Bourne shell, `make`, pipes | Caldera 2002: link only; no disk cleared | 2 |
| `bsd-211` | 2.11BSD, PDP-11 | 1991 | `vi` and curses on a VT100 | Blocked: no whole-image grant established | 3 |
| `bsd-43` | 4.3BSD, VAX-11/780 | 1986 | sockets exist but stay local; job control; curses | Blocked: no whole-image grant established | 3 |
| `vms` | VAX/VMS style system | 1977 | DCL command procedures, `$` prompt, versioned files | not redistributable: clean-room DCL-style shell (decided, D2) | 3 |
| `cpm` | CP/M 2.2, Z80 | 1979 | `.COM` programs on an 80x24 terminal, 64 KB | DRDOS grant includes CP/M 2.2; link only, including RunCPM (MIT); no disk cleared | 2 |
| `pdp8` | PDP-8 with a teleprinter | 1965 | 12-bit words, 4K of core, FOCAL or assembler | OS/8 and FOCAL blocked; original code only | 3 |
| `altair` | Altair 8800 class front panel | 1975 | toggle switches and LEDs, then a teleprinter | Tiny BASIC Extended blocked; boot original code via switches | 3 |
| `rt11` / `rsx11` | DEC PDP-11 operating systems | 1970s | single-user or real-time monitor | Not audited (stretch) | Stretch |
| `tops20` | PDP-10 timesharing | 1976 | 36-bit, command completion with ESC | Not audited (stretch) | Stretch |
| `apple1` | Apple I class TV typewriter | 1976 | 40x24, monitor ROM, no cursor keys | ROM blocked | Stretch |
| `mvs` | IBM mainframe batch + 3270 | 1974 | JCL decks, block-mode forms | Not audited (stretch) | Stretch |

---

## Part 2: Feature list

Features are numbered so tickets can cite them.

### A. Framework core

- **A1** Spec schema v2: `input.keyboard` layouts, `input.pointer`, and new `ui_paradigm` values: `text_grid`,
  `line_printer`, `vector`, `bitmap`, `window_gui`, `segment_lcd`, `block_form`.
- **A2** Display profiles: one target pack, several legal displays (the PC eras). `dmk build --profile pc-ega`.
- **A3** Artifact kinds beyond ROMs: disk image, tape image, `.COM`/`.EXE`, source deck, paper-tape image, transcript.
- **A4** Timing budgets in the platform spec: baud rate, characters per second, frame rate, seek time.
- **A5** `dmk new-target`: scaffolds a target pack from a template.
- **A6** Target conformance kit: every pack ships a skeleton that must build, read input, draw, beep and save
  where the platform can, and pass QA. A pack that fails it is not listed.
- **A7** `dmk port`: take one source spec and stub a demake plan for N targets.
- **A8** Feature-by-platform matrix: one page showing keep / compress / substitute / drop for a source app on every target.
- **A9** Budget report per build: ROM, RAM, VRAM, sprites per line, colours used, with bars against the limit.
- **A10** Palette legality check: fail QA if a captured frame contains a colour the adapter cannot produce.
- **A11** Pinned toolchains with checksums, one container image per toolchain family, built on skavenblight.
- **A12** MCP server and packaged skill around `dmk` (already in `PLAN.md` phase 3).
- **A13** Semantic versioning and a changelog; this roadmap is the 0.2 line.

### B. Verification

- **B1** Symbol-resolved RAM asserts for every toolchain that emits symbols (done for SNES; add GBDK `.noi`, cc65 `.dbg`, SGDK, z88dk maps).
- **B2** Generic MAME adapter (Lua, headless) so the long tail needs no new adapter each time.
- **B3** DOSBox-X adapter with per-profile machine types and text-screen asserts read from video memory.
- **B4** SIMH adapter: scripted sessions, transcript asserts, boot-to-prompt time limits.
- **B5** `terminal` adapter: golden transcripts with timing (a 10 cps device must not print faster).
- **B6** Browser adapter: headless Chromium checks for every web simulator (boots, no console errors, input reaches the guest).
- **B7** Audio checks: not silent when a sound is expected, silent when muted.
- **B8** Frame-pacing check: no multi-frame stalls during scripted play.
- **B9** Visual regression: per-showcase reference frames with a tolerance.
- **B10** Vision review stays a second opinion only; RAM and transcript asserts are the gate.

### C. Web hub

- **C1** Platform gallery with filters for family, era, colour depth and input type.
- **C2** One permissive player per family behind a common interface (load, reset, input, save, screenshot).
- **C3** Shared CRT shader: scanlines, shadow mask, curvature, bloom, phosphor persistence, composite artifacts. Off by default on low-power devices.
- **C4** Phosphor picker for every monochrome target: green, amber, white, and long-persistence variants.
- **C5** Era switcher: run the same showcase on another machine in one click.
- **C6** Input: keyboard remapping, Gamepad API, touch controls, on-screen period keyboard for keyboard machines.
- **C7** Saves: battery RAM, disk writes and paper tapes persist in the browser and can be exported.
- **C8** Per-showcase panel: Cut Sheet, budget bars, QA contact sheet, download of the real artifact.
- **C9** Original, generic shell art per machine. No logos or trademarks.
- **C10** Deep links, offline support, a page-weight budget enforced in CI.
- **C11** Reduced-motion and mute defaults honoured everywhere.
- **C12** Stopgap for platforms with no permissive core yet: download, contact sheet and a captured clip.
- **C13** WebAssembly builds of permissive C cores behind the C2 interface: LakeSnes, SIMH, floooh/chips, and others the licence audit clears.
- **C14** Our own TypeScript or WebAssembly cores where no permissive one exists, starting with the Sega 8-bit
  machines (`sms` and `gamegear` share one CPU, video chip and sound chip), then `genesis`. Each core is
  checked against the QA server's emulator: same ROM, same inputs, matching frames.
- **C15** Adopt instead of build when a permissive core appears or an in-progress one matures. The licence audit keeps a watch list.
- **C16** A core test kit: our own test ROMs per platform (CPU, video timing, sound, input) so C13 to C15 cores are verified the same way.

### D. Teleprinter Room (the `tty-asr33` simulator)

Mechanism and paper:
- **D1** Deterministic device core, separate from the view: columns, carriage position, shift state, bell, tape. Unit tested.
- **D2** Real pacing at 10 characters per second, with 1x / 3x / instant speed switch.
- **D3** Animated print head: carriage travels across, strikes, returns with a visible sweep on carriage return.
- **D4** Authentic quirks: upper case only, overstrike when a line is returned without a feed, pile-up at column 72.
- **D5** Ink model: uneven impression, slight vertical jitter, ribbon that fades and can be replaced.
- **D6** Paper roll that feeds per line, with a tear bar.
- **D7** Scrollback by dragging or wheeling the paper; snaps back to the print line when new output arrives.
- **D8** Tear off the printout: export as text, PNG or PDF.
- **D9** Paper-out and jam events as optional comedy, off by default.

Keyboard:
- **D10** Animated period keyboard: each key travels down and up for physical and on-screen presses.
- **D11** On-screen keys are clickable and tappable, so it works on a phone.
- **D12** Mechanical behaviour: one key at a time, CTRL and SHIFT, REPT, HERE IS, BREAK, LINE FEED, RETURN, RUB OUT.
- **D13** LINE / OFF / LOCAL switch: LOCAL types straight to paper, LINE talks to the connected system.

Sound (all synthesized or recorded by us):
- **D14** Motor hum loop, key clack, print strike, carriage-return thunk, line-feed ratchet, bell, tape-punch chatter.
- **D15** Separate toggles for clicky keys and printer sounds, plus a master volume. Starts muted until the first interaction.
- **D16** Sound stays in sync with the animation at every speed setting.

Paper tape:
- **D17** Punch: output is also punched to an on-screen 8-channel tape that can be saved.
- **D18** Reader: load a tape and watch it feed in as if typed.

What it connects to:
- **D19** Local echo and a built-in demo tape.
- **D20** Demake showcases compiled for the `tty` target.
- **D21** A SIMH guest (`unix-v6`, `pdp8`, `altair`, `cpm`) running in the page.

Help and docs in the room:
- **D22** Slide-out help cards per device and per connected system: control keys, the line editor, common commands. Original text in a period pocket-card layout.
- **D23** Key legend overlay that maps the modern keyboard to the period one.
- **D24** A manual binder that opens the wiki page for the current machine.

Access:
- **D25** Screen-reader live region carrying the printed text; full keyboard operation; captions for sound events.

### E. Video terminals

- **E1** Terminal core for VT52 and a VT100 subset, tested against golden escape-sequence transcripts.
- **E2** Baud-limited painting (300 to 9600) so screens fill at period speed, with a speed switch.
- **E3** Smooth scroll, double-width and double-height lines, 132-column mode, blinking block or underline cursor.
- **E4** Keyboard with the terminal's own keys (SET-UP, NO SCROLL, keypad), animated like the teleprinter's, with optional key click and bell.
- **E5** Block-mode forms (`crt-3270`): protected fields, tab between fields, send on ENTER.
- **E6** Storage-tube vectors (`crt-tek4010`): bright write-through, slow fade, full-screen erase flash.
- **E7** Videotex pages: mosaic graphics, double height, reveal and flash, page numbers.
- **E8** Line printer and card deck: punch cards on screen, submit, watch the fanfold printout arrive.

### F. PC display eras

- **F1** `dos` target pack with FreeDOS and bare `.COM` paths.
- **F2** Display profiles from table 1.5, each with a legality check (mode, palette, resolution).
- **F3** Code page 437 text UI kit, clean room: windows, menus, box drawing, shadows, mouse optional.
- **F4** One showcase running across MDA, CGA, EGA and VGA side by side.
- **F5** Monitor models: mono phosphors, RGBI digital, composite TV with artifact colour, VGA analogue.
- **F6** Sound profiles: beeper, Tandy 3-voice, FM, PCM.
- **F7** Keyboard help card per program, plus an 83-key layout overlay.

### G. Wiki, help cards and docs

- **G1** One wiki page per platform, generated from `platform.yaml` plus hand-written notes: limits, what usually gets cut, how to build, how QA runs.
- **G2** "How a modern feature dies" pages: networking, auth, touch, GPU, notifications, each with its usual substitute per era.
- **G3** Help-card system shared by every showcase: controls, key legend, quick commands, printable.
- **G4** "Add a target" guide driven by the conformance kit.
- **G5** Glossary of era terms, in our own words.
- **G6** Timeline page: every supported machine on one line, linked to its showcase.
- **G7** Wiki search and deep links from the hub.

### H. Showcases

- **H1** BlockCraft on every wave 1 and 2 target, including a text-mode cut for `pc-mda` and a teleprinter cut that prints the world as characters.
- **H2** Agent Chat on `tty-asr33`, `crt-vt100` and `unix-v7`: a chat assistant as a line-mode program with scripted local replies.
- **H3** Task board to `pc-cga-text`: a kanban app as a text-mode DOS program.
- **H4** Spreadsheet to `apple2` and `cpm`: a small grid calculator.
- **H5** Weather dashboard to `videotex`: one page of mosaic graphics.
- **H6** Team chat to `unix-v7`: two terminals writing to each other.
- **H7** Music player to `c64` and `genesis`: an original chiptune jukebox.
- **H8** Photo viewer to `pc-cga`, `pc-ega` and `zxspectrum`: dithering under each palette rule.
- **H9** Maps app to `crt-tek4010` and `vectrex`: vector drawing of original map data.
- **H10** A batch job to `lineprinter`: a report generator submitted as a card deck.

---

## Proposed epics

Order is the recommended cut order. Sizes are rough: S about a day of agent work, M a few days, L a week or more
and to be split when cut.

| # | Epic | Scope | Size | After |
|---|---|---|---|---|
| 1 | `LICENCE` | Audit every emulator core, toolchain and OS image above; write the redistribution policy; resolve "to verify" rows | S | none |
| 2 | `WEB-SNES` | Finish the LakeSnes swap so the hub has no GPL player | S | none |
| 3 | `SPEC-V2` | A1 to A6, A11: schema, display profiles, artifact kinds, scaffolder, conformance kit | M | none |
| 4 | `TTY-ROOM` | D1 to D25: the teleprinter simulator, sound, scrollback, help cards | L | 3 |
| 5 | `MESEN-WAVE` | `nes`, `gbc`, `sms`, `gamegear` packs with BlockCraft ports; B1 | L | 3 |
| 6 | `DOS-ERAS` | F1 to F7, B3: the `dos` pack, wave 1 profiles, text UI kit, side-by-side showcase | L | 1, 3 |
| 7 | `CRT-TERMS` | E1 to E4, C3, C4: VT100 and VT52 with the phosphor shader | M | 4 |
| 8 | `SIMH-GUESTS` | B4, D21: `unix-v6`, `unix-v7`, `cpm` behind the terminals | M | 1, 4 |
| 9 | `WIKI-CARDS` | G1 to G7, A8: generated wiki, help cards, matrix | M | 3 |
| 10 | `MAME-QA` | B2: the generic adapter | M | 3 |
| 11 | `WAVE-2` | `genesis`, `gba`, `pcengine`, `atari2600`, `c64`, `zxspectrum`, `apple2`, remaining PC profiles | L | 1, 10 |
| 12 | `HUB` | C1, C2, C5 to C12: gallery, era switcher, input, saves | M | 5 |
| 13 | `WAVE-3` | Long tail from the tables, cut one platform at a time | L | 11 |
| 14 | `SHOWCASES-2` | H2 to H10 | L | 7, 8 |
| 15 | `WEB-CORES` | C13 to C16: browser players for targets with no permissive core, Sega 8-bit first, then `genesis`; later work | L | 1, 5, 12 |

Recommended first cut: epics 1 to 4. They need no new QA hosts and no spending.

## Owner decisions needed

- **D1 Web players without a permissive core. Decided 2026-12-10.** Ship those targets first with a download
  and a captured clip. Browser players for them are later work (epic `WEB-CORES`): build our own, build on
  permissive work, or adopt one that is in progress. Still open under D1: whether MPL-2.0 is acceptable, which
  would let `gba` use mGBA. Recommend keeping the permissive rule and using C12 meanwhile.
- **D2 VMS. Decided 2026-12-10.** A clean-room DCL-flavoured shell that runs our own programs. If the licence
  audit finds an openly redistributable alternative, it may be used instead.
- **D3 16-bit windowed desktop.** Windows 3.x cannot be shipped. Options: (a) target a free GEM-style desktop on FreeDOS, recommended; (b) build Win16 executables and verify them only on a private image; (c) drop it.
- **D4 First cut.** Epics 1 to 4 as recommended, or a different starting set.
- **D5 3D-era consoles.** `ps1`, `n64` and `saturn` are stretch. In or out of this program?
- **D6 Program tracking.** Run this as a program under `~/lab/programs/demake-everything` with its own board, like the other long-running projects?
- **Guest images (open).** Keep GPL guests off Pages (recommended), or allow separate compliant images under an explicit policy change. See [options](LICENCES.md).

## Decision log

- 2026-12-10, owner approval of PR #2: D3 is option (a), a free GEM-style desktop on FreeDOS; D4, the first cut, is epics 1 to 4. D6: tracked as a program with its own board.

- 2026-12-10, owner: VMS uses the recommended clean-room shell, or an open option if one exists (D2).
- 2026-12-10, owner: a web emulator for the Sega machines can be built by us or on existing or in-progress
  work, as later work (D1, epic `WEB-CORES`).
- 2026-12-10, owner: as many targets as possible should run in the browser, using WebAssembly or
  TypeScript cores as needed (ground rule 7).

## Not planned

- Shipping or linking to commercial ROMs, BIOS images or operating systems.
- Cycle-exact emulation of our own simulators' mechanics; they aim to feel right and be testable.
- Network play, accounts or any server-side state for the hub.
