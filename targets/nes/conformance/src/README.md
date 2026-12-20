# NES conformance skeleton

`main.c` is the smallest program that satisfies the runtime probes (SPEC-V2 section 5) and
also exercises the four primitives a larger NES port needs: a scrolling background, hardware
sprites, a still HUD strip held in place by a sprite-0 split, and APU register writes. The
GBDK `mos6502:nes` cartridge has no battery RAM, so the `save` probe is declared not applicable.
Build with `python3 -m dmk build targets/nes/conformance`; run `python3 -m dmk conformance nes`.
