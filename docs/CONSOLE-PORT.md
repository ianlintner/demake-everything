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

## Plan: decision table, directional comparison, prior diff

`dmk port plan` adds, for each listed destination row, a `work` list of
per-feature items (`id`, `relation`, `from`, `to`, `review`) and a
`comparison` record (`revision`, `controls`) when an explicit `--against`
showcase matches the requested destination. It is still read-only: nothing is
converted, built, or written.

`--against BUNDLE` is repeatable and names another validated showcase
directory carrying the same `source.id`. Each bundle is validated before
joining, including its own pack under the chosen targets root. A bundle for a
non-requested machine, a duplicate `(target, profile)`, or a mismatched source
id is a usage error (exit `2`). Dossiers always plan without a comparison and
reject `--against`.

`--diff PRIOR` reads a prior `port-report/1` `plan` report (from a file, not
stdout) and fills `changes` with `{id, profile, feature, kind}` records sorted
by `(id, profile, feature)`; a new or lost row emits one record with
`feature: null`.

```sh
python3 -B -m dmk port plan showcases/blockcraft-nes --to snes --against showcases/blockcraft-snes --json > "$OUT/prior.json"
python3 -B -m dmk port plan showcases/blockcraft-nes --to snes --against showcases/blockcraft-snes --diff "$OUT/prior.json" --json
python3 -B -m dmk port plan showcases/blockcraft-snes --to nes --against showcases/blockcraft-nes --json
python3 -B -m dmk port plan showcases/blockcraft-nes --to nes --against showcases/blockcraft-nes --json
python3 -B -m dmk port plan tests/fixtures/port/counter.json --dossier --to gameboy --json
```

Exit codes: `0` when every requested row is listed and no work item needs
review, `1` when any row is not listed or any work item has a nonempty
`review`, and `2` for bad syntax, an unreadable source, an invalid
`--against` bundle, or an invalid prior report.
