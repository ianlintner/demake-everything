# Web architecture

How browser simulators ("rooms") are laid out and tested in the hub. The first one is the teleprinter in
`web/tty/`; later rooms follow this note. Sections for the emulator showcase player (`web/showcase.js`,
`dmk/web.py`) belong to the MESEN-WAVE epic and are not defined here.

## Layout

- The hub is static: no bundler, no npm dependency, no build step, no third-party code in a room.
  `dmk web` copies everything under `web/` into the site, so a new directory ships without a code change.
- One directory per room: `web/<room>/`. It holds plain ES modules (`.js`), a `package.json` containing only
  `{"type": "module"}` (so Node loads the modules as ESM), and a `SOURCES.md`.
- Split every room in two:
  - **Core**: DOM-free and clockless. Inputs go in, state and output come out; it never reads a clock, the
    DOM, storage or the network. Time is a separate module (pacing) that is handed a clock function, so
    tests drive it with a fake one.
  - **View**: the only code that touches the DOM. It reads core state and reacts to the core's events.
- In `web/tty/` the view is `room.js` and the page bootstrap is `main.js`; they are the only files allowed
  to name `document`, `window` or `performance` (the layout test skips exactly those two). `main.js` owns the
  clock (`performance.now`) and the frame loop and hands the clock to the pacer; the pacer, head plan and ink
  model (`pacing.js`, `head.js`, `ink.js`) stay clockless and DOM-free and are tested in Node.
- A page loads a room with `<script type="module">`. The existing classic scripts are not changed by this.

## Tests

- Node tests live in `tests/js/<room>/*.test.mjs` and use `node:test`. Fixtures live in
  `tests/fixtures/<room>/`.
- The Python suite runs them: `tests/test_web_<room>.py` shells out to `node --test tests/js/<room>/*.test.mjs` (explicit files: Node 24+ rejects a directory argument) and
  skips cleanly when `node` is not on PATH. CI installs no Node step, so there those tests may be skipped;
  the build runner has Node and runs them.
- Golden tests feed a fixture input to the core and compare the output byte for byte. Where an output is a
  project artifact, a Python test also runs it through the real verifier (for example `transcript_text`).
- Browser checks (a page in headless Chromium) are opt-in: they run only with `DMK_BROWSER_TESTS=1` and
  skip when Chromium or Node is missing. Keep them few; logic belongs in the core, where Node can test it.

## Showcase player dispatch

The hub (`web/showcase.js`) picks a browser player per showcase from the `player` field that `dmk web`
writes into each `manifest.json` entry (`TARGET_PLAYERS` in `dmk/web.py`; a target absent from the table
gets `"none"`):

| `player` | Targets | Stage |
|---|---|---|
| `binjgb` | `gameboy`, `gbc` | `#gb-canvas`. Game Boy Color ROMs hide the DMG palette button and never call `setPalette`. |
| `lakesnes` | `snes` | `#snes-canvas` |
| `none` | everything else (for example `nes`) | `#clip-stage`: ROM download, plus the recorded QA clip |

Other manifest fields the stage reads: `rom_ext` (ROM suffix, for the `Download <rom_ext>` button) and
`clip_url` (`qa/<slug>/qa-clip.mp4`, or `null`). `dmk/adapters/emu_qa.py` produces the clip: with
`record_mp4=True` it downloads the server's `mp4_url`, keeps it as `qa-clip.mp4` only when it is a real MP4
(an ISO BMFF `ftyp` box; `emu-qa` answers 1-capture runs with an invalid stub) and records
`local_clip` in `qa-report.json`; a bad clip leaves a `clip_warning` instead of a file.

On the `none` stage the hub stops any running emulator, hides both canvases and the emulator-only buttons
(sound, palette, pause, reset), shows `#clip-video` (or the contact sheet when no clip exists) and a note
pointing at `docs/LICENCES.md`, and reports `__dmkShowcase.state.backend === "none"`. Reset and the `R`
key do nothing there.

To register a new browser core: add the target to `TARGET_PLAYERS`, add a stage and a `bootX` path to the
hub, bundle the core under `web/vendor/` with its licence (permissive only, rule 6 below) and record it in
`docs/licences.yaml`, then extend `tools/verify_web_snes.mjs` with its check. Until then the target stays
on `"none"`.

## Licence rule

Roadmap ground rules 5 and 6 apply to everything under `web/` and to the built `site/`:

- Original code, art, sound and text only (rule 1). No vendor logos, ripped assets or copied manuals.
- Nothing unredistributable (rule 5): no proprietary BIOS, firmware, ROM or system images.
- Bundled third-party code is permissive only: MIT, BSD, Apache-2.0, zlib or ISC (rule 6). No GPL in `web/`.
  Record any such component in `docs/licences.yaml`.

## Hardware citations

Each room cites its hardware figures in `web/<room>/SOURCES.md`, one line per figure (columns, rates,
character set, key names), in the style of a target pack's `SOURCES.md`. Say where the figure was read; say
"not verified" for a figure that is the room's own choice, so a reader can tell the two apart.

## Teleprinter room: scrollback and tear-off (decisions of TTY-CORE:4)

- The roll keeps up to 400 lines in the page (`room.js`); scrollback reads back that far, and no further than
  the last tear. The scroll model (`scroll.js`) is in pixels, DOM-free; wheel up and dragging the paper down
  read back; any event from the core snaps the view to the print line.
- A tear takes the lines that are complete (ended by LF) since the last tear. The line the carriage is on
  stays on the roll and goes with the next tear, so the core's transcript needs no change and the torn parts
  concatenate to the whole transcript.
- Text: the core's transcript for those lines, byte for byte. PDF: Courier, one glyph per printed cell, one
  BT..ET per paper line, glyphs drawn pass by pass at 7.2 pt per cell (10 to the inch), 57 lines a page.
  PNG: the paper drawn from a canvas with the room's own seeded ink, encoded by `png.js` as 8-bit RGB with
  stored (uncompressed) deflate blocks, so a file is large (about 1 MB for 25 lines) but needs no compressor.
- Downloads are `Blob` object URLs offered as links in the page; nothing leaves the browser.

## Punch-Card room (`web/punch/`)

The hub links to this room with `#nav-punch` (`./punch/`), a plain link like `#nav-tty`; it is never
embedded in the showcase. `dmk web` ships the directory as-is, and `site/punch/index.html` is a direct
target of that link.

- The room models an IBM 029 keypunch (80-column, 12-row cards, upper-left corner cut) and a clean-room
  FORTRAN IV batch core: fixed-form cards, a documented language subset, a step debugger, ASA carriage
  controls and job framing. The card table in `hollerith.js` and the five original sample decks are
  clean-room; figures and their sources are in `web/punch/SOURCES.md`.
- The printout is a 132-column fanfold green-bar renderer (`fanfold.js`, `cardrender.js`), paced by a
  clock handed to the view as in the teleprinter room. Tear-off writes text, an RGB PNG and a landscape
  Courier PDF (`pdf.js`) entirely in the browser; no font, image or compiled code is bundled.
- The room reuses the teleprinter's `web/tty/{ink,png,scroll}.js` by import only; none of those files is
  modified here. All other modules are plain ES modules under `web/punch/` with `{"type": "module"}`
  in its `package.json`; there is no bundler, npm dependency, build step, CDN or foreign request.
- Test entrypoints: `tests/test_web_punch.py` drives `node --test tests/js/punch/*.test.mjs` (explicit
  files, DOM-free core, byte-exact golden printouts) and checks the built hub link; with
  `DMK_BROWSER_TESTS=1` it also runs `tools/verify_web_punch.mjs` in headless Chromium against the built
  site, including CDP console/foreign-request checks and browser interaction.
