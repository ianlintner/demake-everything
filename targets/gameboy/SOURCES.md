# Sources for gameboy

One line per hardware figure in `platform.yaml`. The figures are the public DMG-01 specification;
the reference for all of them is the community Pan Docs (https://gbdev.io/pandocs/).

- `hardware.cpu`: Sharp LR35902 at 4.19 MHz, Pan Docs "CPU Specs".
- `hardware.ram_kb` and `hardware.vram_kb`: 8 KB work RAM and 8 KB video RAM, Pan Docs "Memory Map".
- `hardware.audio_channels`: 4 sound channels, Pan Docs "Audio".
- `display`: 160x144 pixels, 20x18 tiles, 4 shades, Pan Docs "Specifications".
- `timing.frame_rate_hz`: 59.73 Hz, Pan Docs "Specifications".

## Toolchain pin

- `toolchain.version`, `toolchain.source`, `toolchain.probe`: read from the upstream
  release page https://github.com/gbdk-2020/gbdk-2020/releases/tag/4.6.0 (tag 4.6.0,
  asset `gbdk-linux64.tar.gz`, 7,856,169 bytes). The SHA-256 in `platform.yaml` was
  computed locally from that downloaded file and matches the digest published on the
  release page. `ChangeLog` in the archive begins with `gbdk-4.6.0`, which is what the
  doctor probe reads; it is pinned as `probe.file` so an empty `$GBDK_HOME` reports
  `missing` rather than reading `/usr/bin/cat` from PATH. `probe.requires` pins
  `bin/lcc`, so a version file without the actual compiler also reports `missing`.
- `toolchain.source.licence_spdx`: the archive's `gbdk/licenses/` holds SDCC
  GPL-2.0-or-later, the LCC front end MIT-like notice, and zlib/public-domain tools;
  the toolchain is never bundled into `web/` or `site/`.
