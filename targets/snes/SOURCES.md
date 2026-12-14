# Sources for snes

One line per hardware figure in `platform.yaml`. The figures are the public Super Famicom / SNES
specification; the reference for all of them is the SNESdev wiki (https://snes.nesdev.org/wiki/).

- `hardware.cpu`: Ricoh 5A22 (65C816 core) at 3.58 MHz peak, SNESdev wiki "CPU".
- `hardware.ram_kb`: 128 KB work RAM, SNESdev wiki "Memory map".
- `hardware.vram_kb`: 64 KB video RAM, SNESdev wiki "PPU registers".
- `hardware.audio_channels` and `hardware.audio_cpu`: S-SMP (SPC700) and S-DSP, 8 voices, 64 KB ARAM, SNESdev wiki "S-DSP".
- `display`: 256x224 pixels, four background layers, 128 sprites, SNESdev wiki "PPU registers".
- `timing.frame_rate_hz`: 60.10 Hz (NTSC), SNESdev wiki "Timing".
