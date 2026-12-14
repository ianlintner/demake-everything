# Game Boy conformance skeleton

`main.c` is the smallest program that satisfies the six probes (SPEC-V2 section 5). `lcc.flags`
selects an MBC1+RAM+battery cartridge so the SRAM save survives a reset. Build with
`python3 -m dmk build targets/gameboy/conformance`; run `python3 -m dmk conformance gameboy`.
