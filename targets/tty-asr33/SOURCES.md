# tty-asr33 target pack: sources

A Teletype Model 33 ASR style teleprinter. The device itself has no processor: programs are data for a
small host (`vm.mjs`) that runs under Node.js and prints through the shared device core in `web/tty/`.
This is not hardware emulation, a pseudoterminal or a SIMH guest, and a QA run measures that software
device, not a real machine.

## Citations

- Teletype Model 33, hardware figures ("article" below; a secondary source, re-read 2026-12-26):
  https://en.wikipedia.org/wiki/Teletype_Model_33
- Node.js 26.13.1 release archive and checksums: https://nodejs.org/dist/v26.13.1/
- The device core's own choices and sources: `web/tty/SOURCES.md` in this repository.

## Use

```bash
python3 -m dmk build targets/tty-asr33/conformance
python3 -m dmk qa targets/tty-asr33/conformance    # about 50 s of real printing
python3 -m dmk conformance tty-asr33
```

## Hardware figures (`platform.yaml`)

| Field | Value | Source |
| --- | --- | --- |
| Year | 1963 | article: introduced as a commercial product in 1963 |
| Bell | present, code 07 (BEL) | article, "Technical information" |
| Columns | 72 | article: 74-character lines supported, 72 commonly stated; SPEC-V2 8.3 fixes 72 |
| Character set | upper case subset of 7-bit ASCII | article, "Keyboard" |
| Rate | 10 characters per second | article, "Printing": geared for a maximum of ten per second |
| Serial line | 110 baud, parity bit and two stop bits (11 bits per character) | article, "Keyboard" |
| Paper | roll | article: 8.5-inch paper on rolls, friction fed |
| Storage | paper tape, eight-hole reader and punch (ASR version) | article, "Naming conventions" and "Paper tape options" |

Not hardware figures: `cpu` and `ram_kb: 4` are taken from the SPEC-V2 8.3 worked example and describe
no part of the machine. `boot_seconds: 10` is this pack's own limit for the first output. The tape
reader is not timed (only printed characters are).

## Toolchain

Node.js 26.13.1, Linux x64, pinned in `platform.yaml`. It is the program host on the machine that runs
the build and QA; nothing of it, and no operating system, is committed or published.

| | |
| --- | --- |
| Archive | https://nodejs.org/dist/v26.13.1/node-v26.13.1-linux-x64.tar.xz |
| SHA-256 | `5c063e46bab0fbc1c17cc445d7ff129cbdcd0471be6ed83b6ab864f8143bc864` |
| Checksum list | https://nodejs.org/dist/v26.13.1/SHASUMS256.txt (matched 2026-12-26) |
| Licence | MIT for Node.js itself; bundled third-party notices are in the archive's `LICENSE` file |

Install and check:

```bash
python3 -m dmk doctor --target tty-asr33 --download   # status "missing" until DMK_NODE_HOME is set
curl -fLO https://nodejs.org/dist/v26.13.1/node-v26.13.1-linux-x64.tar.xz
echo '5c063e46bab0fbc1c17cc445d7ff129cbdcd0471be6ed83b6ab864f8143bc864  node-v26.13.1-linux-x64.tar.xz' | sha256sum -c -
tar -xJf node-v26.13.1-linux-x64.tar.xz -C "$HOME/.local/share"
export DMK_NODE_HOME="$HOME/.local/share/node-v26.13.1-linux-x64"
python3 -m dmk doctor --target tty-asr33 --download   # status "ok"; verifies the archive checksum
```

`build.sh` and QA run `$DMK_NODE_HOME/bin/node` and nothing else: no `node` from `PATH`, no other
version, and no `NODE_*` variable or `OPENSSL_CONF` is passed on (the version check included).

## Programs

`src/program.tty` holds one instruction per line (`;` comments, `:LABEL` jump targets), at most 64
instructions and 4 KB; text is upper-case device characters, at most 200 per instruction.

| Instruction | Effect |
| --- | --- |
| `PRINT text` | print, Return, Line Feed |
| `STRIKE text` | print, Return only: the next line overstrikes this row |
| `INPUT` | read one typed line (40 keys) into the register; keys are echoed |
| `PRINTREV text` | print the text and the register backwards |
| `BELL` | ring |
| `PUNCH` | punch the register and a Return (DC2 ... DC4) |
| `TAPE text` | start the reader (DC1), take the last record punched into the register, print text and register |
| `IFTAPE LABEL` | jump forward when the reader holds tape |
| `HALT` | stop |

`src/input.json` is `{"sessions": [[line, ...], ...]}`: the keys of each power-on. Only the tape
survives from one to the next. Program, input and tape files are size-limited regular files, not links.
Reading the last record is a choice of this host: a real reader reads wherever the tape is loaded.

## QA evidence

`dmk qa` and `dmk conformance` run the plan through the `terminal` adapter (`dmk/adapters/terminal.py`),
which timestamps each printed character itself and fails a run faster than 10.5 characters per second
over any ten in a row (at least one such window must exist). An `input` or `save` probe needs two
different expected values, `save` after two resets and before anything is typed in that power-on.
A passing run is then challenged: the script runs again on a blank tape with every typed letter and
digit moved on by one, and each `input` and `save` text must be gone, so printed literals fail. Expected output and tape are hand-written in `conformance/expected/`. A result
records the SHA-256 of every file it depends on, including `web/tty` (`device.js`, `pacing.js`,
`charset.js`, `package.json`) and the adapter that judged it: after changing any of them, rebuild and run `python3 -m dmk conformance tty-asr33`.
The check is about timing on a loaded computer: a stall long enough to make the pacer catch up fails
the run rather than passing it.
