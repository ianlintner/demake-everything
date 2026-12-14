# Sources for snes

One line per hardware figure in `platform.yaml`. The figures are the public Super Famicom / SNES
specification; the reference for all of them is the SNESdev wiki (https://snes.nesdev.org/wiki/).

- `hardware.cpu`: Ricoh 5A22 (65C816 core) at 3.58 MHz peak, SNESdev wiki "CPU".
- `hardware.ram_kb`: 128 KB work RAM, SNESdev wiki "Memory map".
- `hardware.vram_kb`: 64 KB video RAM, SNESdev wiki "PPU registers".
- `hardware.audio_channels` and `hardware.audio_cpu`: S-SMP (SPC700) and S-DSP, 8 voices, 64 KB ARAM, SNESdev wiki "S-DSP".
- `display`: 256x224 pixels, four background layers, 128 sprites, SNESdev wiki "PPU registers".
- `timing.frame_rate_hz`: 60.10 Hz (NTSC), SNESdev wiki "Timing".

## Toolchain pin

- `toolchain.version`, `toolchain.source`, `toolchain.probe`: read from the upstream
  release page https://github.com/alekmaul/pvsneslib/releases/tag/4.8.0 (tag 4.8.0,
  asset `pvsneslib_480_64b_linux_release.zip`, 14,745,226 bytes). The SHA-256 in
  `platform.yaml` was computed locally from that downloaded file and matches the
  digest published on the release page. The archive's
  `pvsneslib/pvsneslib_version.txt` contains `4.8.0`, which is what the doctor probe
  reads; it is pinned as `probe.file` so an empty `$PVSNESLIB_HOME` reports
  `missing` rather than reading `/usr/bin/cat` from PATH. `probe.requires` pins
  `devkitsnes/bin/816-tcc`, so a version file without the compiler reports `missing`.
- `toolchain.source.licence_spdx`: the archive's `pvsneslib/pvsneslib_license.txt`
  is the zlib-style permissive PVSnesLib license.
