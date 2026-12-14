# Sources for gameboy

One line per hardware figure in `platform.yaml`. The figures are the public DMG-01 specification;
the reference for all of them is the community Pan Docs (https://gbdev.io/pandocs/).

- `hardware.cpu`: Sharp LR35902 at 4.19 MHz, Pan Docs "CPU Specs".
- `hardware.ram_kb` and `hardware.vram_kb`: 8 KB work RAM and 8 KB video RAM, Pan Docs "Memory Map".
- `hardware.audio_channels`: 4 sound channels, Pan Docs "Audio".
- `display`: 160x144 pixels, 20x18 tiles, 4 shades, Pan Docs "Specifications".
- `timing.frame_rate_hz`: 59.73 Hz, Pan Docs "Specifications".
