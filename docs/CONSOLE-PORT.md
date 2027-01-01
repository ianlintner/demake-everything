# Console ports: read-only inventory

`dmk port inspect` inventories one showcase and reports, for each requested
destination pack, whether the pack is listed, missing, invalid, unlisted, or
ineligible for a ROM workflow. It is read-only: it never builds, runs an
emulator, installs an SDK, or writes files.

## Examples

```sh
python3 -B -m dmk port inspect showcases/blockcraft-nes --to gameboy,snes,nes --json
python3 -B -m dmk port inspect showcases/blockcraft-nes --to gameboy,snes,sms,genesis --json
python3 -B -m dmk port inspect showcases/blockcraft-nes --to nes,nes --json
python3 -B -m dmk port inspect showcases/blockcraft-nes --to tty-asr33 --json
```

With `--dossier`, `SRC` is a regular JSON file in the `port-source/0.1`
dossier format instead of a showcase directory. Its declared machine need
not be a target pack; destinations still follow the same rules.

```sh
python3 -B -m dmk port inspect tests/fixtures/port/counter.json --dossier --to gameboy,snes --json
```

Exit codes: `0` when every requested row is `listed`, `1` when any row is
missing, invalid, unlisted, or ineligible, and `2` for bad syntax or an
unreadable source. With `--json` the report is a single JSON object
(`port-report/1`) on stdout and nothing on stderr.
