# Redistribution audit

This is an engineering audit, not legal advice. Absence from the inventory is not permission to ship.

## Pages and private QA

Review the actual bytes we distribute. A core's licence does not clear its boot firmware, character ROM, palettes, fonts, demo disks or bundled libraries. Keep required notices with the build. Recheck the source, build inputs and payload when a pin changes. A compiler used privately does not travel with its output, but its startup code, runtime and linked libraries might.

`bundle` applies only to the reviewed artifact and conditions. `qa_only` means private build/test use, not redistribution of the tool or server image. `link_out` means send users to an authorised upstream, not mirror it. `byo` means the user supplies a lawfully held copy locally; do not upload, cache or redistribute it. `blocked` means do not use until the stated gap is resolved. No proprietary images in the repo or on Pages, and no links to commercial ROM downloads.

## Existing Game Boy distribution

| Component | Verdict | Why |
|---|---|---|
| binjgb (`gameboy`, `gbc`) | `bundle` for the patched build only; the stock upstream build stays blocked | The MIT grant covers the emulator code, not the CGB bootstrap-derived palette table in upstream's prebuilt WASM. We build from the pin without that table (`tools/binjgb/`). |

The files previously vendored matched upstream `docs/binjgb.js`, `docs/binjgb.wasm` and `LICENSE` byte for byte. [Reset code](https://github.com/binji/binjgb/blob/666cb0c8cd52b9a34fcea8f4b3ff00f26dcba447/src/emulator.c#L4831-L4850) starts at cartridge address `0x0100`; [header validation](https://github.com/binji/binjgb/blob/666cb0c8cd52b9a34fcea8f4b3ff00f26dcba447/src/emulator.c#L1133-L1146) computes a checksum instead of storing the logo. No whole Game Boy boot ROM was found. That is a different question from whether the build contains *data from* a boot ROM: [the palette source](https://github.com/binji/binjgb/blob/666cb0c8cd52b9a34fcea8f4b3ff00f26dcba447/src/builtin-palettes.def#L1-L7) identifies the CGB bootstrap ROM as its source, and the 84-entry table (4032 bytes) sat contiguously in the old WASM.

**binjgb, patched build.** [`tools/binjgb/build.sh`](../tools/binjgb/build.sh) clones the pin, deletes `src/builtin-palettes.def`, applies an original six-palette table (patch 0001, which only adds lines) and compiles the six sources upstream's CMake links for Emscripten, in `emscripten/emsdk:3.1.74`, twice, requiring identical bytes. The [manifest](../web/vendor/binjgb.build.json) records the pin, flags and output hashes. The [window tests](../tests/test_binjgb.py) store only the length and SHA-256 of the old table, of each old non-greyscale entry (48 bytes) and of each old non-greyscale four-colour group (16 bytes), and fail if any window of the new WASM or of any file under `tools/binjgb/` matches; the detector is also run against the previous build from git history. Other embedded data in the compiled sources, inspected: no boot ROM, no logo bitmap (checksum only), no font (the tom-thumb font is in `src/binjgb.c`, the SDL front end, which is not compiled); what remains is numeric emulation data (timer masks, noise divisors, and colour-correction curves that cite SameBoy and gambatte in comments). Keep `LICENSE.binjgb` with its modification note. Upstream's own prebuilt files remain blocked. Game Boy Color support is not wired up in the hub; this verdict covers the patched DMG build as shipped.

## Owner decisions (open)

- **D1 — mGBA:** retain the permissive-only core rule or explicitly extend it to MPL-2.0 with source and notice handling. Recommend retaining the rule and offering the GBA download and clip meanwhile.
- **Guest disks and ROM replacements:** keep GPL guest artifacts private/BYO with authorised upstream links, or explicitly allow separately distributed guest images with an exact package manifest, redistribution grants, notices and corresponding source for that build. Recommend the first option. A permissive emulator and a separate disk URL do not clear the disk; FreeDOS distributions need package-level review, and EmuTOS remains a separate firmware artifact. No GPL guest in `web/` or `site/` under the current rule.

## Release boundaries

Only reviewed permissive artifacts (MIT, BSD-2/3-Clause, Apache-2.0, Zlib or ISC) may enter Pages. Nothing GPL in `web/` or `site/`, including private QA tools copied by mistake. Do not publish a generated site just because it builds: the binjgb payload is cleared only as the patched build from `tools/binjgb/`; upstream's prebuilt files are not. Never host proprietary guest media. VMS is a design reference only; D2 uses our own shell, not a third-party guest. Stretch rows are not cleared.

**GBDK-2020 (4.6.0) runtime.** Read on 2026-12-14: upstream [`LICENSE`](https://github.com/gbdk-2020/gbdk-2020/blob/52397bce7da977cb2f8fee308dc8503a5655057e/LICENSE) and `licenses/LICENSE_GPLV2_LE` and `licenses/LICENSE_SDCC` at tag 4.6.0. The installed GBDK has no root `LICENSE` file (it is upstream-only); only `licenses/LICENSE_GPLV2_LE` and `licenses/LICENSE_SDCC` matched the installed copies. The GBDK library, crt0 and SDCC run-time libraries, for both the `sm83` and `mos6502` builds, are GPLv2 + linking exception (upstream: GPLv2+LE), so a ROM linked against them is not itself covered by the GPL, and upstream says distributing a compiled ROM needs no GBDK licence text or credit. Verdict: linked ROMs may be published on Pages and the hub (original code only); the toolchain stays `qa_only` and its tool binaries are not redistributed. Optional zx0 decompression from the library is BSD-3-Clause and needs credit if ever used; it is not used. SDCC's own text calls its MOS 6502 port work in progress; the `mos6502` library is under the same upstream grant. Nothing from GBDK source goes into `web/` or `site/`.

**LakeSnes.** The [manifest](../web/vendor/lakesnes.build.json) identifies the source subset and output hashes. Inspection of `snes/` source and headers found the 64-byte `bootRom` and its read path in `apu.c`. `strip_symbol.py` deletes the definition, patch 0001 removes the window and 0002 implements the upload protocol in native code. The [window test](../tests/test_lakesnes.py) rejects SHA-1 `97e352553e94242ae823547cd853eecda55c20f0` anywhere in the WASM. DMA offsets, video priorities and the 512 DSP Gaussian coefficients are numeric emulation parameters, not audio samples or executable firmware. No further BIOS, font, character ROM or sample bank identified in the reviewed core. Keep the MIT notice and modification note. No clearance for stock builds.

**SIMH.** Supnik, Pizzolato and contributors require retained notices and bar promotional name use without written permission. The additional terms override the broad opening grant: changes affecting disk access (including AUTOSIZE defaults, `sim_disk.c`, `scp.c` and callers) can lose rights to Pizzolato’s master changes after the licence was introduced. Do not port this pin under the assumption it is MIT. Use unmodified master privately; audit each device and ROM separately.

**Guest scope.** Caldera’s letter names 16-bit UNIX 1–7 and 32V, not System III, V or successors. For V6/V7 reproduce notices, conditions and disclaimer with binaries, acknowledge Caldera in advertising and avoid implied endorsement. It does not establish rights to complete mixed BSD tapes. The DRDOS letter names CP/M and derivatives without an edition limit; use it for the 2.2 source, not arbitrary packaged utilities. Neither grant clears a prebuilt disk. For PDP-8 and Altair start with our own program, not an archived interpreter.

## C15 watch list

- Test core-only jsnes, NesJs, jspce and 6502.ts builds against original C16 fixtures. Check demo exclusion, tables, dependencies and notices before changing link-only status.
- For chips, apple2js and trs80 require separate system and character ROM inventories. For PCjs and v86 require audited firmware, fonts and disks. For RunCPM separate the runner from applications and disk contents.
- Revisit WebMSX if the cited licence appears. Track permissive alternatives to jsSMS, Gearsystem, jgenesis and jsbeeb; GPLv3 is not a bundle path. Revisit SIMH with an allowlisted fork or separately licensed subset.

## Inventory

[Machine-readable records](licences.yaml) identify exact targets, restrictions and pins, not necessarily the installed tools. `none` means no single verified SPDX identifier, including mixed and custom terms; `proprietary` here denotes a bespoke owner grant, not absence of permission. GPL `-only` records the version reviewed, not a claim that no file offers later versions. Tree links are negative evidence only. Non-bundle binaries are not cleared by a source review.

| Component / evidence | Kind | Licence | Verdict |
|---|---|---|---|
| [binjgb](https://github.com/binji/binjgb/blob/666cb0c8cd52b9a34fcea8f4b3ff00f26dcba447/LICENSE) | web_core | MIT | bundle |
| [lakesnes](https://github.com/angelo-wf/LakeSnes/blob/9db90b86e46a377609305e298dd92d71cd1d4c8a/LICENSE.txt) | web_core | MIT | bundle |
| [jsnes](https://github.com/bfirsh/jsnes/blob/76366868000770add5354dc419c9b9bdab19c30f/LICENSE) | web_core | Apache-2.0 | link_out |
| [nesjs](https://github.com/takahirox/nes-js/blob/4b94d927f30a965dca55e60db5dd823a95b13700/LICENSE) | web_core | MIT | link_out |
| [jssms](https://github.com/gmarty/jsSMS/blob/5a85c08296ae404ef472158d43a5be5a421b95c0/LICENSE) | web_core | GPL-3.0-only | link_out |
| [gearsystem](https://github.com/drhelius/Gearsystem/blob/21141fc4090efe932a2dcd51c53f473c0bcb6e64/LICENSE) | web_core | GPL-3.0-only | link_out |
| [jgenesis](https://github.com/jsgroth/jgenesis/blob/f4558c40f1852fe497c90472011acc60acf64fc5/LICENSE) | web_core | GPL-3.0-only | link_out |
| [jspce](https://github.com/yhzmr442/jspce/blob/d4339bae5fb2253b8b3d110e256405d928a3afc4/LICENSE) | web_core | MIT | link_out |
| [6502.ts](https://github.com/6502ts/6502.ts/blob/9c59f7d01e316a290480dd432a41cbab4e0238a9/LICENSE.md) | web_core | MIT | link_out |
| [chips](https://github.com/floooh/chips/blob/7ef8776f637a6424ac615da64de6b968b06de791/LICENSE) | web_core | Zlib | link_out |
| [jsbeeb](https://github.com/mattgodbolt/jsbeeb/blob/ea0961346dfbdff78a914ac461002e6815a90891/LICENSE) | web_core | GPL-3.0-only | link_out |
| [trs80](https://github.com/lkesteloot/trs80/blob/ebfbde39ca27b821507d4243a726891b9d7fdd5a/LICENSE) | web_core | MIT | link_out |
| [runcpm](https://github.com/MockbaTheBorg/RunCPM/blob/12fc57a1784b8fc97dae30eb5dffedccf098bbd5/LICENSE) | web_core | MIT | link_out |
| [mgba](https://github.com/mgba-emu/mgba/blob/6a2c66e6afc999c069edd1a4dd2f22f29ff39d7b/LICENSE) | web_core | MPL-2.0 | link_out |
| [pcjs](https://github.com/jeffpar/pcjs/blob/a1ee125ebff9f57c1cb71832df2fb2e2a198991d/LICENSE.txt) | web_core | MIT | link_out |
| [v86](https://github.com/copy/v86/blob/3d290f2fcdde31e41a70374fc87fc6ba19bc6849/LICENSE) | web_core | BSD-2-Clause | link_out |
| [apple2js](https://github.com/whscullin/apple2js/blob/ee0aed25f73c69d0245e86a2a5fccb3324c3056c/LICENSE) | web_core | MIT | link_out |
| [webmsx](https://github.com/ppeccin/WebMSX/tree/4f4009e86d3e0bb9be7dcd7f0a582b0cd411d660) | web_core | none | blocked |
| [simh](https://github.com/simh/simh/blob/698dc8a1b2135ab03f1da0be9ee44b5f1beeadc6/LICENSE.txt) | web_core | none | qa_only |
| [pvsneslib](https://github.com/alekmaul/pvsneslib/blob/55a2ca825de361cbbc2c949c38329da7053fcba9/LICENSE) | toolchain | MIT | qa_only |
| [cc65](https://github.com/cc65/cc65/blob/02647328e9d19ca765c3b209f619b0320335f2f0/LICENSE) | toolchain | Zlib | qa_only |
| [sgdk](https://github.com/Stephane-D/SGDK/blob/d63c5bd24088bf4ef0cdb8ff371e0399ad6023fb/license.txt) | toolchain | MIT | qa_only |
| [dasm](https://github.com/dasm-assembler/dasm/blob/e629d260b92dd8d2b5c2ff11cbbc6265ebb46946/LICENSE) | toolchain | GPL-2.0-only | qa_only |
| [butano](https://github.com/GValiente/butano/blob/d09cd3552e54145194d6af3f4f6ef7293be5d0ce/LICENSE) | toolchain | Zlib | qa_only |
| [llvm-mos](https://github.com/llvm-mos/llvm-mos/blob/0152fc1a84cba2d4abd862b5a373f4ce252d23d6/LICENSE.TXT) | toolchain | Apache-2.0 | qa_only |
| [z88dk](https://github.com/z88dk/z88dk/blob/ea23e36d71b5b35eacff794c0add9525135f5e2b/LICENSE) | toolchain | ClArtistic | qa_only |
| [sdcc](https://github.com/svn2github/sdcc/blob/a59248f6c00b0cd21117ecdeb7deb7ee4dbeac0c/sdcc/COPYING) | toolchain | GPL-2.0-only | qa_only |
| [beebasm](https://github.com/stardot/beebasm/blob/121f588b8e7c1c9789b6e5fc2feb73c79aef36fd/COPYING.txt) | toolchain | GPL-3.0-only | qa_only |
| [bebbo-gcc](https://github.com/AmigaPorts/m68k-amigaos-gcc/blob/884c422fc30f852d2d57fe1238ca2cd4f5683c34/COPYING) | toolchain | GPL-2.0-only | qa_only |
| [mint-gcc](https://github.com/freemint/m68k-atari-mint-gcc/blob/5e5494e8fe4fc131c3ccc4e71cb3b8a1aefc926e/COPYING) | toolchain | GPL-2.0-only | qa_only |
| [openwatcom](https://github.com/open-watcom/open-watcom-v2/blob/8aa2fe306234448827fe73421f2f82823269e2c3/license.txt) | toolchain | Watcom-1.0 | qa_only |
| [djgpp](https://github.com/andrewwutw/build-djgpp/blob/0dc28365825f853c3cc6ad0d8f10f8570bed5828/LICENSE) | toolchain | GPL-3.0-only | blocked |
| [gbdk-2020](https://github.com/gbdk-2020/gbdk-2020/blob/52397bce7da977cb2f8fee308dc8503a5655057e/LICENSE) | toolchain | GPLv2 + linking exception (library); mixed per tool | qa_only |
| [huc](https://github.com/uli/huc/blob/52a556a0556abb67a12889ca7047366a8cb2f59e/LICENSE) | toolchain | none | blocked |
| [devkitarm](https://github.com/devkitPro/buildscripts/tree/5740da9beb433ff9f5b724fafc1127f3a5ddc944) | toolchain | none | blocked |
| [libtonc](https://github.com/devkitPro/libtonc/tree/ccc03fa321e56f51aed5e2ee1d6e3df3d1cbc803) | toolchain | none | blocked |
| [vbcc](https://github.com/Leffmann/vbcc/tree/dbc4a369692e2ef3739ab8da29fb1c264731b7e6) | toolchain | none | blocked |
| [mesen2](https://github.com/SourMesen/Mesen2/blob/b9fa69ddc6d0a331fb103fdb5eef6904305703c2/LICENSE) | qa_emulator | GPL-3.0-only | qa_only |
| [blastem](https://github.com/libretro/blastem/blob/b910633a2564a167939891c1c66b8b8de0c6f22f/COPYING) | qa_emulator | GPL-3.0-only | qa_only |
| [mame](https://github.com/mamedev/mame/blob/ee67114f48fff8123a9657ace58e8f9dadff76cf/COPYING) | qa_emulator | GPL-2.0-only | qa_only |
| [stella](https://github.com/stella-emu/stella/blob/f8fa2f1f10d4495a2fee99ca7a2eb2bf92c247af/License.txt) | qa_emulator | GPL-2.0-only | qa_only |
| [vice](https://github.com/VICE-Team/svn-mirror/blob/24875d3bab6a6d610ccc38d82214e2718cd29ede/vice/COPYING) | qa_emulator | GPL-2.0-only | qa_only |
| [fuse](https://github.com/fuse-emulator/fuse/blob/fcbf788c1fa805a015fa0212fe4db28748542f54/COPYING) | qa_emulator | GPL-2.0-only | qa_only |
| [atari800](https://github.com/atari800/atari800/blob/98cc2dc749867c9c7317a0271ba062a6c797f886/COPYING) | qa_emulator | GPL-2.0-only | qa_only |
| [openmsx](https://github.com/openMSX/openMSX/blob/ff35ad014a5b3b97840f44e4e5ac762ec8d9259b/doc/GPL.txt) | qa_emulator | GPL-2.0-only | qa_only |
| [fs-uae](https://github.com/FrodeSolheim/fs-uae/blob/14bd6c5b4dea49964c8a5ccb5983232c8c4995d0/COPYING) | qa_emulator | GPL-2.0-only | qa_only |
| [hatari](https://github.com/hatari/hatari/blob/e36c8390fa54a8dd79df5c468ed7932f9c4f90e3/readme.txt) | qa_emulator | GPL-2.0-or-later | qa_only |
| [dosbox-x](https://github.com/joncampbell123/dosbox-x/blob/05b0cfa68f9a95aacc0d462e96e3911cd597c98d/COPYING) | qa_emulator | GPL-2.0-only | qa_only |
| [open-roms](https://github.com/MEGA65/open-roms/blob/ad178dbe4d48cd6a317737a8e0e7e662f7e33d32/LICENSE) | firmware | LGPL-3.0-or-later | link_out |
| [open82](https://github.com/gasman/openzxrom/blob/ae7a59d12af82c62138c33be549327a952ddfe58/openzxrom/COPYING) | firmware | GPL-2.0-only | link_out |
| [apple2-rom](https://github.com/whscullin/apple2js/tree/ee0aed25f73c69d0245e86a2a5fccb3324c3056c) | firmware | none | blocked |
| [cbios](https://github.com/cbios/cbios/blob/980fd2c8b5c057d8d0a669d8d046e58aae6c65d6/src/main.asm) | firmware | BSD-2-Clause | link_out |
| [aros](https://github.com/AROS-development-team/AROS/blob/46131605b7f7486c4e1c0d9811fd2b01402404b6/LICENSE) | firmware | none | blocked |
| [emutos](https://github.com/emutos/emutos/blob/05285e510226c5ca4258376b8aed120cd02278a4/doc/license.txt) | firmware | GPL-2.0-or-later | link_out |
| [freedos](https://github.com/FDOS/kernel/blob/a122ed69f27f12c5340da00d1a42c174498b2507/kernel/main.c) | os_image | GPL-2.0-or-later | link_out |
| [unix-v6](https://github.com/dspinellis/unix-history-repo/blob/5beb5e90fa2d79c2b5608af7ab5829c182a564b6/Caldera-license.pdf) | os_image | BSD-4-Clause | link_out |
| [unix-v7](https://github.com/dspinellis/unix-history-repo/blob/5beb5e90fa2d79c2b5608af7ab5829c182a564b6/Caldera-license.pdf) | os_image | BSD-4-Clause | link_out |
| [bsd-211](https://github.com/RetroBSD/2.11BSD/tree/41cb29e6f8e3939a9a30122b9f635aa905e7b450) | os_image | none | blocked |
| [bsd-43](https://github.com/dspinellis/unix-history-repo/tree/515282d08337a5f1c65b9121691b41a7850ba8b2) | os_image | none | blocked |
| [cpm22](https://github.com/brouhaha/cpm22/blob/01018abbccce0bdf4874b0b2ed1a048c5fcc2987/LICENSE.txt) | os_image | proprietary | link_out |
| [os8](https://github.com/drovak/os8diskserver/tree/1970e23d0995e66b432c13becbcaf1f9914b73c6) | os_image | none | blocked |
| [tinybasic](https://github.com/ericscharff/tinybasic/tree/24990ff05a4199c45e1ca393410e371e23bc069a) | os_image | none | blocked |

## Part 1 change log

| Cell or shared paragraph | Before | After |
|---|---|---|
| snes player | LakeSnes (MIT, checked), swap in flight | LakeSnes MIT: bundle patched manifest build only; SPC boot ROM removed |
| nes toolchain | cc65 (zlib, checked) | cc65 |
| nes player | jsnes (Apache-2.0, checked) or NesJs (MIT, checked) | jsnes (Apache-2.0) or NesJs (MIT): link out only |
| sms player | none permissive found (jsSMS and Gearsystem are GPL-3.0, checked); own core later (C14) | jsSMS and Gearsystem (GPLv3): link out only; own core later (C14) |
| pcengine player | jspce (MIT, checked; quality unverified) | jspce (MIT): link out only; quality not assessed |
| genesis toolchain | SGDK (MIT, checked) | SGDK |
| genesis player | none permissive found (jgenesis is GPL-3.0, checked); own core later (C14) | jgenesis (GPLv3): link out only; own core later (C14) |
| atari2600 player | 6502.ts / Stellerator (MIT, checked) | 6502.ts / Stellerator (MIT): link out only |
| atari7800 player | none known | No player cleared (C12) |
| ps1 player | none | Not audited (stretch) |
| n64 player | none | Not audited (stretch) |
| saturn player | none | Not audited (stretch) |
| gameboy player | binjgb (MIT, checked) | binjgb patched build (original palettes): bundle |
| gbc player | binjgb (already vendored) | binjgb patched build: bundle; GBC not wired up |
| gamegear player | none permissive found; shares the `sms` core later (C14) | No bundle; shares future SMS core (C14) |
| gba player | mGBA (MPL-2.0, checked; owner call D1) | mGBA (MPL-2.0): link out only; D1 open |
| lynx player | none known | Not audited (stretch) |
| wonderswan player | none known | Not audited (stretch) |
| ngpc player | none known | Not audited (stretch) |
| virtualboy player | none known | Not audited (stretch) |
| c64 player | floooh/chips (zlib, checked); needs an open ROM path | floooh/chips and Open ROMs: link out only |
| zxspectrum player | floooh/chips; needs an open ROM path | floooh/chips and Open82: link out only |
| apple2 player | apple2js (MIT, checked); needs an open ROM path | apple2js: link out only; ROM blocked |
| vic20 player | floooh/chips | floooh/chips: link out only; no firmware cleared |
| pet player | none known | No player cleared (C12) |
| atari8 player | none known | No player cleared (C12) |
| zx81 player | none known | No player cleared (C12) |
| cpc player | floooh/chips | floooh/chips: link out only; no firmware cleared |
| msx player | WebMSX has no licence file (checked): not usable as-is | WebMSX blocked: missing grant; C-BIOS link only |
| bbc player | jsbeeb is GPL-3.0 (checked): link out only | jsbeeb (GPLv3): link out only |
| trs80 player | lkesteloot/trs80 (MIT, checked) | lkesteloot/trs80 (MIT): link out only |
| coco player | none known | Not audited (stretch) |
| ti99 player | none known | Not audited (stretch) |
| oric player | none known | Not audited (stretch) |
| amiga player | none permissive found | No core cleared; AROS ROM blocked |
| atarist player | none permissive found | No core cleared; EmuTOS link only |
| mac-classic toolchain | Retro68 (GPL-3.0, checked) | Retro68 (not audited) |
| x68000 player | none | Not audited (stretch) |
| pc98 player | none | Not audited (stretch) |
| archimedes player | none | Not audited (stretch) |
| unix-v6 image | released under the 2002 ancient-Unix licence: to verify | Caldera 2002: link only; no disk cleared |
| unix-v7 image | same: to verify | Caldera 2002: link only; no disk cleared |
| bsd-211 image | BSD: to verify | Blocked: no whole-image grant established |
| bsd-43 image | BSD: to verify | Blocked: no whole-image grant established |
| cpm image | to verify; RunCPM (MIT, checked) as the runner | DRDOS grant includes CP/M 2.2; link only, including RunCPM (MIT); no disk cleared |
| pdp8 image | to verify | OS/8 and FOCAL blocked; original code only |
| altair image | Tiny BASIC variants: to verify | Tiny BASIC Extended blocked; boot original code via switches |
| rt11 image | to verify | Not audited (stretch) |
| tops20 image | to verify | Not audited (stretch) |
| mvs image | public-domain MVS 3.8j: to verify | Not audited (stretch) |
| DOS | legal for that adapter. Toolchain: OpenWatcom v2 (16-bit real mode) with DJGPP as an option for VGA. Runs on FreeDOS or as a bare `.COM`. QA: headless DOSBox-X with the matching `machine=` type. Web player: PCjs (MIT, checked) for MDA/CGA/EGA machines, v86 (BSD-2-Clause, checked) for VGA. | legal for that adapter. OpenWatcom v2 (16-bit real mode) and DOSBox-X are private QA tools; DJGPP blocked. FreeDOS kernel: link only; no disk cleared. Keep the bare `.COM` path and matching `machine=` type. PCjs (MIT) for MDA/CGA/EGA and v86 (BSD-2-Clause) for VGA: link only; no BIOS or fonts cleared. |
| SIMH | All run under SIMH (MIT-style licence text, checked) both on the QA server and, compiled to WebAssembly, in the browser. Only redistributable OS images ship. | SIMH: unmodified private QA only (custom terms); browser build not cleared. Guest software needs separate permission. No complete guest image cleared. |
