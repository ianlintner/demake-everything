# Redistribution audit (in progress)

This is an engineering audit, not legal advice. Absence from the inventory is not permission to ship.

## Pages and private QA

Review the actual bytes we distribute. A core's licence does not clear its boot firmware, character ROM, palettes, fonts, demo disks or bundled libraries. Keep required notices with the build. Recheck the source, build inputs and payload when a pin changes. A compiler used privately does not travel with its output, but its startup code, runtime and linked libraries might.

`bundle` applies only to the reviewed artifact and conditions. `qa_only` means private build/test use, not redistribution of the tool or server image. `link_out` means send users to an authorised upstream, not mirror it. `byo` means the user supplies a lawfully held copy locally; do not upload, cache or redistribute it. `blocked` means do not use until the stated gap is resolved. No proprietary images in the repo or on Pages, and no links to commercial ROM downloads.

## Findings so far

| Component | Verdict | Why |
|---|---|---|
| binjgb (`gameboy`, `gbc`) | blocked for redistribution of the current build | The MIT grant covers the emulator code. It is not evidence of permission for the CGB bootstrap-derived palette table in the shipped WASM. |

The three vendored files match upstream `docs/binjgb.js`, `docs/binjgb.wasm` and `LICENSE` byte for byte. [Reset code](https://github.com/binji/binjgb/blob/666cb0c8cd52b9a34fcea8f4b3ff00f26dcba447/src/emulator.c#L4831-L4850) starts at cartridge address `0x0100`; [header validation](https://github.com/binji/binjgb/blob/666cb0c8cd52b9a34fcea8f4b3ff00f26dcba447/src/emulator.c#L1133-L1146) computes a checksum instead of storing the logo. No whole Game Boy boot ROM was found. That is a different question from whether the build contains *data from* a boot ROM: [the palette source](https://github.com/binji/binjgb/blob/666cb0c8cd52b9a34fcea8f4b3ff00f26dcba447/src/builtin-palettes.def#L1-L7) identifies the CGB bootstrap ROM as its source. The 12 little-endian 32-bit values of palette 1 occur together at byte offset 83475 of the vendored WASM. Selecting grayscale at runtime would leave them in the download. Recommend rebuilding without the derived table and inspecting the replacement binary; do not infer a legal conclusion about individual colour values.

## Owner decisions (open)

- **D1 — mGBA:** retain the permissive-only core rule or explicitly extend it to MPL-2.0 with source and notice handling. Recommend retaining the rule and offering the GBA download and clip meanwhile.
- **Guest disks and ROM replacements:** keep GPL guest artifacts private/BYO with authorised upstream links, or explicitly allow separately distributed guest images with an exact package manifest, redistribution grants, notices and corresponding source for that build. Recommend the first option. A permissive emulator and a separate disk URL do not clear the disk; FreeDOS distributions need package-level review, and EmuTOS remains a separate firmware artifact. No GPL guest in `web/` or `site/` under the current rule.
