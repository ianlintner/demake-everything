# Add a target

This guide follows the conformance kit: a target pack is not listed until its
skeleton builds, boots, reads input, draws, makes sound and (where the
platform can) saves, and a headless QA run passes. Everything below uses the
real `dmk` commands; run them from the repository root.

## Prerequisites

- Read `docs/wiki/catalog.yaml` and `docs/ROADMAP.md` Part 1.
  Pick an id that matches `^[a-z0-9-]+$`; the id becomes the directory name in
  `targets/` and the pack's `platform.yaml` id.
- Read `docs/LICENCES.md` for tool, emulator-core and OS-image verdicts. A
  blocked tool or image is not approval: keep proprietary ROMs and BIOS images
  out of the repository.
- Keep the work clean room: original code, art, sound and text only, cited in
  `SOURCES.md`. State hardware numbers from a source rather than memory.
- The pinned toolchains are checked with `dmk doctor`. A tool that is not
  installed locally is a reason to stop, not to weaken the probe.
- For a display family such as IBM PC adapters, add **profiles** to one pack;
  do not create a `targets/pc-*` directory per adapter.

## 1. Scaffold with dmk new-target

```
dmk new-target <id> --paradigm <text_grid|tilemap|bitmap|window_gui|block_form|line_printer> \
    --artifact KIND:FORMAT --profiles profile-a,profile-b \
    --into targets --targets-dir targets
```

`--paradigm` selects the starting `ui_paradigm` (default `tilemap`);
`--artifact` takes `KIND:FORMAT` (default `rom:rom-image`, or
`transcript:tty-text` for `line_printer`); `--profiles` is a comma-separated
list of display profile ids; `--into` overrides the directory written to and
`--targets-dir` overrides the root used by later commands. The scaffold
refuses to overwrite an existing directory. It writes `platform.yaml`,
`SOURCES.md`, a conformance plan and a per-profile skeleton — the values are
placeholders, not a verified platform description. In particular the timing
rate and artifact limits are TODOs until you cite real device figures, and the
generated build script may only exercise the probe, not a real game.

## 2. Fill platform.yaml and SOURCES.md

Set the real `year`, hardware budgets, `ui_paradigm`, input, capabilities and
timing in `targets/<id>/platform.yaml`. Every kind the plan wants must exist
in `platform.artifacts` with a legal budget. If the pack has profiles, declare
them in `profiles:` and add one `profiles/<profile-id>.yaml` per id; profile
files narrow or replace the display and input fields and must agree with the
pack id. `SOURCES.md` needs at least one `- ` citation line per pack; cite
hardware limits, toolchain versions and any timing figures you use.

## 3. Implement conformance probes

Fill the skeleton's build, input, draw, sound and save probes so the plan's
artifacts are real files built by the pinned toolchain. For profiles, make
sure the artifact path expands with `{profile}` correctly and that each
profile stays inside its own mode, palette and column limits. Then record the
result:

```
dmk conformance <id> --targets-dir targets
```

A pack whose probes fail is not listed; `dmk targets --all` shows why. The
conformance result alone is not shipping evidence: a showcase also needs a
built ROM and a passing ROM-bound headless QA report whose `rom` field names
that exact artifact.

## 4. Verify toolchain and listing

Check toolchain pins without downloading anything:

```
dmk doctor --target <id> --targets-dir targets
```

`--target` narrows the report to one pack. `dmk doctor --download` fetches
release archives into the user cache and verifies SHA-256 sums;
`--containers` checks locally cached container images (it never pulls);
`--qa` probes `EMU_QA_URL` reachability; `--json` emits a machine-readable
report; `--targets-dir` selects the packs directory. These are explicit
opt-ins: do not run downloads, container checks or live QA probes as part of
documentation generation.

Finally validate a showcase against the pack, build its artifact, run QA and
regenerate the site:

```
dmk check showcases/<showcase>
dmk build showcases/<showcase>
dmk qa showcases/<showcase>
dmk web -o site
dmk wiki -o site --check
```

Only after those steps does the timeline page report a target as shipped.
Earlier waves appear as planned; a listed pack without a matching showcase
and ROM-bound QA report is shown as listed but not evidenced.
