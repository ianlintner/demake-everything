# Game Boy Color conformance skeleton

`main.c` is the smallest program that satisfies the six probes (SPEC-V2 section 5) and also shows
seven palette bars, so a capture has more than the four shades of a DMG. `lcc.flags` selects an
MBC1+RAM+battery cartridge so the SRAM save survives a reset; the pack's `build.sh` adds the
Color-only header flag. Build with `python3 -m dmk build targets/gbc/conformance`; run
`python3 -m dmk conformance gbc`.
