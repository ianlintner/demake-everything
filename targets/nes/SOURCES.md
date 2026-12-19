# nes target pack: sources

Pack for the NTSC Nintendo Entertainment System / Famicom, built with GBDK-2020 4.6.0's
`mos6502:nes` port. Hardware figures below were read from the NESdev wiki (primary community
reference) while writing the pack.

## Hardware and display figures (`platform.yaml`)

| Field | Value | Source |
| --- | --- | --- |
| CPU | Ricoh RP2A03, 6502 core without decimal mode, ~1.79 MHz NTSC (1.789773 MHz) | https://www.nesdev.org/wiki/CPU ; https://www.nesdev.org/wiki/APU |
| CPU RAM | 2 KiB at $0000-$07FF | https://www.nesdev.org/wiki/CPU_memory_map |
| VRAM | 2 KiB CIRAM (two nametables) | https://www.nesdev.org/wiki/PPU_nametables |
| Audio | five channels: two pulse, triangle, noise, DMC; status/enable at $4015 | https://www.nesdev.org/wiki/APU |
| Resolution / tiles | 256x240 px; one 32x30 nametable of 8x8 tiles | https://www.nesdev.org/wiki/PPU_nametables |
| Colours on screen | 25: shared backdrop (palette 0 entry 0) + 4 background palettes x 3 + 4 sprite palettes x 3 | https://www.nesdev.org/wiki/PPU_palettes ("Palette RAM") |
| Frame rate | 60.0988 Hz NTSC, 240 visible scanlines (`60.10` in the pack) | https://www.nesdev.org/wiki/PPU_frame_timing |
| Buttons | 8: A, B, Select, Start, Up, Down, Left, Right | https://www.nesdev.org/wiki/Standard_controller |
| Sprite-0 hit | PPUSTATUS ($2002) bit 6 | https://www.nesdev.org/wiki/PPU_registers |

## Toolchain

GBDK-2020 4.6.0, the same install and pin as `targets/gameboy` (copied unchanged; the tests
compare them). `build.sh` runs `lcc -mmos6502:nes -Wa-l -Wl-m -Wl-j -Wm-yS`, which produces a
`.nes` (16-byte iNES header + 32 KB PRG, CHR-RAM, no battery bit; 32,784 bytes) and a `.sym`
in the same `BB:AAAA _name` format as Game Boy, so `load_symbols`/`resolve_symbols` in
`dmk/adapters/emu_qa.py` work unchanged (B1: tests plus committed `.sym`, no new parser).
Licences were audited by MESEN-WAVE:1 (`docs/LICENCES.md`); GBDK source or tools are not copied
anywhere in this repository.

`max_kb: 64` covers the header plus the 32 KB layout with room for a CHR bank.

## Cartridge layout and save

`lcc` forwards no battery flag to `makenes` (`-Wm-b` prints the makebin usage and builds
nothing), and a 0x6000 read-back on emu-qa returned an unrelated value rather than a written
one. With no battery-backed PRG-RAM in this layout the `save` probe is declared not applicable
(`filesystem: none`, quoted in the plan's `not_applicable`).

## GBDK nes feasibility gate (BlockCraft NES primitives)

Verified on emu-qa (Mesen2) with scratch probes and the committed skeleton:

- **Scrolling background**: `move_bkg(x, 0)` / writing $2005 moves the playfield; the `scroll_x`
  counter advanced and consecutive captures differed.
- **Hardware sprites**: `set_sprite_data`, `set_sprite_tile`, `move_sprite` draw sprites. A sprite at
  `move_sprite(0, 8, 8)` or lower overlaps the HUD strip; at y=16 sprite 0 never raised the hit
  flag on emu-qa.
- **HUD without a window layer**: GBDK's nes port has none. Use fixed HUD rows plus a sprite-0 split:
  poll `PPUSTATUS & 0x40` (wait for clear, then for set; bound both loops, 6000 iterations here)
  and write $2005 afterwards, so the strip stays still while the playfield scrolls. `sprite0_hits`
  counted 16 hits in 16 frames.
- **APU sound**: direct writes to $4015/$4000-$4003 work; reading $4015 after the write returned
  0x41 (pulse 1 length counter running, plus the frame-interrupt flag) and the plan asserts it.

Measured pitfalls, kept so the next port does not rediscover them:

- Palette updates go through a transfer buffer that `vsync()` flushes: queueing many in one frame
  loses them, and `set_bkg_palette()` with a `const` table showed no effect on emu-qa. The skeleton
  writes one palette per frame with `set_bkg_palette_entry()`. Even so only part of the four-palette
  test pattern showed colour (magenta bars); the capture reports `unique_colors: 2`, so the `draws`
  probe checks a non-blank frame, not colour fidelity. A later card should pin the palette path down
  before BlockCraft NES relies on more than one palette.
- The sound probe is `weak` (measured register writes plus APU status, no audio capture).
