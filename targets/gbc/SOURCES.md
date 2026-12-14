# Sources for gbc

One line per hardware figure in `platform.yaml`. The reference for all of them is the community
Pan Docs (https://gbdev.io/pandocs/, source https://github.com/gbdev/pandocs, `src/` as read on
2026-12-14; pages cited below as `<page>.html` under that site). Game Boy Color is its own pack, not a display profile of `gameboy`: it has a
different artifact (`.gbc`, header flag), verifier, palette model and memory size.

- `hardware.cpu`: "Specifications" (https://gbdev.io/pandocs/Specifications.html) table, row CPU "8-bit 8080-like Sharp CPU (speculated to be a SM83
  core)" and row Master Clock "Up to 8.388608 MHz" for CGB (4.194304 MHz for DMG, so 4.19 MHz in
  normal speed). The speed switch is the `SPD` register, https://gbdev.io/pandocs/CGB_Registers.html (the CGB is in Normal Speed Mode when first turned on).
- `hardware.ram_kb`: "Specifications" row Work RAM, CGB 32 KiB (4 + 7 x 4 KiB); "Memory Map"
  (https://gbdev.io/pandocs/Memory_Map.html) shows WRAM0 at C000 and WRAMX at D000 switchable bank 1-7 in CGB mode.
- `hardware.vram_kb`: "Specifications" row Video RAM, CGB 16 KiB (2 x 8 KiB); "Memory Map" (https://gbdev.io/pandocs/Memory_Map.html) shows
  the 8 KiB window at 8000 with a switchable bank 0/1 in CGB mode.
- `hardware.audio_channels`: 4. "Specifications" row Sound, CGB "4 channels with stereo output"; also
  https://gbdev.io/pandocs/Audio.html: "The Game Boy has four sound generation units".
- `display.width`, `display.height`, `display.tile_cols`, `display.tile_rows`: 160 x 144 pixels,
  "Specifications" row Resolution (CGB 160 × 144), so 20 x 18 tiles; tiles are 8×8 pixels per
  https://gbdev.io/pandocs/Tile_Data.html, and the 32×32 background maps in https://gbdev.io/pandocs/Tile_Maps.html are larger than the visible area.
- `display.max_colors`: 56. "Specifications" row Palettes (BG: 8 × 4, OBJ: 8 × 3) and Colors (32768
  colors, 15-bit RGB); https://gbdev.io/pandocs/Palettes.html: 8 BG and 8 OBJ palettes, RGB555, 64 bytes of colour RAM
  per bank, OBJ colour #0 always transparent. 8 x 4 + 8 x 3 = 56 palette entries on screen at once (the
  count is derived, not stated upstream). The
  roadmap table (`docs/ROADMAP.md`, 1.2 Handhelds) also gives 56.
- `timing.frame_rate_hz`: 59.73 Hz, "Specifications" row Vertical sync, 59.73 Hz for the CGB
  (https://gbdev.io/pandocs/Specifications.html).
- `input.buttons`: eight (D-pad, A, B, START, SELECT). https://gbdev.io/pandocs/Joypad_Input.html: "The eight Game Boy
  action/direction buttons are arranged as a 2×4 matrix" via `JOYP`; it does not mention a CGB change.
- `artifacts`: ROM, 32 KB default budget like `gameboy` (ROM-only, no mapper, or the MBC1 + RAM
  + battery cartridge the conformance skeleton uses for its SRAM save).

## Color-only or Color-compatible

Header byte 0x0143 is the CGB flag. Pan Docs https://gbdev.io/pandocs/The_Cartridge_Header.html, "0143 — CGB flag": `$80` means the game
supports CGB enhancements but is backwards compatible with monochrome Game Boys; `$C0` means it works
on CGB only, and "the hardware ignores bit 6, so this really functions the same as `$80`". The pack builds
Color-only, `-Wm-yC` (0xC0), and the `gb_cgb` verifier accepts either value.

Why Color-only: this pack exists for programs that use the Color palettes and the second VRAM
bank, so a plan for `gbc` should never be a DMG program with a colour coat. A 0xC0 ROM is the
honest declaration of that, and the QA run always exercises CGB mode, which a compatible ROM
would not guarantee (a monochrome fallback is a second code path with its own palette and
attribute handling to test). `gameboy` already covers the monochrome case.

## Toolchain pin

The `toolchain` block is copied exactly from `targets/gameboy/platform.yaml`; GBDK-2020 4.6.0 builds
both targets from one install, and `tests/test_gbc_pack.py` fails if the two blocks differ. See
`targets/gameboy/SOURCES.md` for how the version, URL, SHA-256 and probe were read. The flags
`-yc` ("GameBoy Color compatible") and `-yC` ("GameBoy Color only") are listed in the usage text of
the pinned `bin/makebin`; this pack uses only `-yC` (see `build.sh`). How the two flags interact was not tested.

Runtime licence: GBDK library and SDCC run-time libraries are GPLv2 + linking exception, so
a linked ROM is not itself covered by the GPL; see `docs/LICENCES.md` (GBDK-2020 4.6.0 runtime)
and `docs/licences.yaml`. No GBDK source or tool is copied into `web/` or `site/`.

## Conformance skeleton

`conformance/src/main.c` is original code: text through the GBDK console, seven palette bars built
from four generated solid tiles and arithmetic-derived RGB555 colours, one beep, one SRAM byte. No
ripped art, vendor logo, manual text or proprietary image. The Nintendo logo bytes in the header are
written by `makebin` (the hardware boot check requires them) and are not edited by this repo.
