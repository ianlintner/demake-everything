# Demake Everything: spec schema v2

Status: **design, awaiting owner approval.** This document decides; the four `SPEC-V2` implementation
tickets (section 9) build it. Once merged it wins over any card body that disagrees with it.

Scope: roadmap features A1 to A6 and A11, with the data A10 will need. Conventions used below:

- "Platform" means `targets/<id>/platform.yaml`; "plan" means `showcases/<id>/demake-plan.yaml`.
- "Effective platform" means the platform with the selected display profile applied (section 2).
- Every YAML block in this file must parse; `tests/test_spec_examples.py` enforces it.
- Values written `TO-PIN` or an all-zero digest are placeholders that a named ticket replaces. Hardware
  figures are planning numbers (roadmap, "How to read this"); each pack cites its sources in `SOURCES.md`.

## 1. Input model (A1)

**Decision.** `input` has three optional devices, and at least one must be present:

- `buttons`: unchanged from 1.0, a list of button names.
- `keyboard`: an object with a `layout` id, a `keys` list of physical key names, optional `aliases`,
  optional `case` and, for block-mode terminals, a `transmit_key`.
- `pointer`: an object with a `device` (`mouse`, `lightpen`, `touch`) and its `buttons`.

The 1.0 booleans `input.pointer` and `input.keyboard` are removed: absence of the object means "none".

**Key names.** Keys are physical keys, not characters. A name matches `^[A-Z0-9][A-Z0-9_]*$`: letters are
`A`..`Z`, digits `0`..`9`, everything else is a word (`RETURN`, `LINE_FEED`, `RUB_OUT`, `SLASH`, `KP_8`,
`F1`). `+` and `/` are reserved because the chord grammar uses them. A `keys` entry may be a range: `A..Z`,
`0..9`, or a prefixed numeric range such as `F1..F10` or `KP_0..KP_9`; the loader expands ranges before any
check. `aliases` maps a friendly name to a physical key (`UP: KP_8` on an 83-key PC keyboard, which has no
separate cursor keys). The layout lives inline in the platform; the `layout` id is a name for help cards
(G3) and the on-screen keyboard (C6).

**Plan controls.** Each control has exactly one of these fields, plus `action`:

| Field | Legal when | Checked how |
|---|---|---|
| `button` | platform has `buttons` | each part of the chord is in `buttons` (unchanged 1.0 rule) |
| `key` | platform has `keyboard` | each part, after alias lookup, is in the expanded `keys` |
| `pointer` | platform has `pointer` | value is `MOVE` or one of `pointer.buttons` |
| `text` | platform has `keyboard` | value is `char` or `line`: free typing, checked against `display.charset` in QA |

Chord grammar for `button` and `key`: `+` means pressed together, `/` means alternatives, and `+` binds
tighter, so `CTRL+C/CTRL+X` is `(CTRL+C)` or `(CTRL+X)`. There are no parentheses. `CTRL+C` and
`UP/DOWN` are both legal; every part must be valid. `MOVE` is reserved for pointer motion: it may not
appear in `pointer.buttons` (validator error), so a pointer control is never ambiguous. The error names
the control field, the bad part and the device, e.g. `controls[3].key: 'F11' is not a key on layout pc-83`.

Cross-checks with `capabilities` (errors in 2.0): a `keyboard` requires `keyboard_full` other than `none`;
a `pointer` requires `capabilities.pointer` other than `none`, and the reverse.

```yaml
input:
  keyboard:
    layout: pc-83
    keys: [ESC, "0..9", MINUS, EQUALS, BACKSPACE, TAB, "A..Z", ENTER, CTRL, ALT, LSHIFT, RSHIFT, SPACE,
           "F1..F10", "KP_0..KP_9", KP_MINUS, KP_PLUS, KP_PERIOD, COMMA, PERIOD, SLASH, SEMICOLON]
    aliases: {UP: KP_8, DOWN: KP_2, LEFT: KP_4, RIGHT: KP_6}
  pointer: {device: mouse, buttons: [LEFT, RIGHT]}
---
controls:
  - {key: "UP/DOWN", action: "Move between cards"}
  - {key: "CTRL+N", action: "New card"}
  - {pointer: LEFT, action: "Pick up a card"}
  - {text: line, action: "Type the card title"}
```

```json
{
  "input": {"type": "object", "additionalProperties": false, "minProperties": 1, "properties": {
    "buttons": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/name"}},
    "keyboard": {"type": "object", "required": ["layout", "keys"], "additionalProperties": false, "properties": {
      "layout": {"type": "string", "pattern": "^[a-z0-9-]+$"},
      "keys": {"type": "array", "minItems": 1,
               "items": {"type": "string", "pattern": "^[A-Z0-9][A-Z0-9_]*(\\.\\.[A-Z0-9][A-Z0-9_]*)?$"}},
      "aliases": {"type": "object", "additionalProperties": {"$ref": "#/$defs/name"}},
      "case": {"enum": ["upper_only", "mixed"]}, "transmit_key": {"$ref": "#/$defs/name"}}},
    "pointer": {"type": "object", "required": ["device", "buttons"], "additionalProperties": false, "properties": {
      "device": {"enum": ["mouse", "lightpen", "touch"]},
      "buttons": {"type": "array", "items": {"$ref": "#/$defs/name"}}}}}},
  "control": {"type": "object", "required": ["action"], "additionalProperties": false,
    "oneOf": [{"required": ["button"]}, {"required": ["key"]}, {"required": ["pointer"]}, {"required": ["text"]}],
    "properties": {"button": {"type": "string", "minLength": 1}, "key": {"type": "string", "minLength": 1},
      "pointer": {"type": "string", "minLength": 1}, "text": {"enum": ["char", "line"]},
      "action": {"type": "string", "minLength": 1}}},
  "$defs": {"name": {"type": "string", "pattern": "^[A-Z0-9][A-Z0-9_]*$"}}
}
```

**`ui_paradigm`.** 2.0 values and what each changes in validation. Required display fields are enforced
by `if`/`then` in the schema; the other rules are in the validator.

| Value | Required display fields | Validation it adds |
|---|---|---|
| `tilemap` | `width`, `height`, `max_colors` | unchanged from 1.0 |
| `bitmap` | `width`, `height`, `max_colors` | a profile `palette` is required before A10 can run |
| `window_gui` | as `bitmap` | `input.pointer` required |
| `text_grid` | `columns`, `rows`, `charset` | QA may use `assert_text`; `width`/`height` optional (pixels) |
| `block_form` | as `text_grid` | `input.keyboard.transmit_key` required; QA steps use `assert_field` |
| `line_printer` | `columns`, `charset` | `rows`, `height` and `max_colors` forbidden (paper has no bottom); `timing.chars_per_second` set or derivable from `baud` and `bits_per_char` (section 4, rule 1); plan must produce a `transcript`; QA steps are transcript steps only (section 4), no `capture` |
| `vector` | `width`, `height`, `persistence` (`refresh` or `storage`) | `max_colors` optional; `capture` allowed |
| `segment_lcd` | `segments` (list of segment names) | no `width`/`height`; a plan screen may list `segments`, each must exist |

1.0 values map on load: `tui` to `text_grid`, `vga` to `bitmap`, `win16` and `workbench` to `window_gui`;
`tilemap` and `vector` keep their names. The 2.0 schema rejects the old aliases.

```json
{
  "allOf": [
    {"if": {"properties": {"ui_paradigm": {"enum": ["tilemap", "bitmap", "window_gui"]}}},
     "then": {"required": ["width", "height", "max_colors"]}},
    {"if": {"properties": {"ui_paradigm": {"enum": ["text_grid", "block_form"]}}},
     "then": {"required": ["columns", "rows", "charset"]}},
    {"if": {"properties": {"ui_paradigm": {"const": "line_printer"}}},
     "then": {"required": ["columns", "charset"], "not": {"anyOf": [{"required": ["rows"]}, {"required": ["height"]}, {"required": ["max_colors"]}]}}},
    {"if": {"properties": {"ui_paradigm": {"const": "vector"}}}, "then": {"required": ["width", "height", "persistence"]}},
    {"if": {"properties": {"ui_paradigm": {"const": "segment_lcd"}}}, "then": {"required": ["segments"]}}
  ],
  "properties": {
    "charset": {"enum": ["ascii-upper", "ascii", "cp437", "petscii", "atascii", "zx81", "teletext"]}
  }
}
```

`ascii-upper` means ASCII codes 32 to 95 inclusive (space through `_`), plus CR and
LF; lower-case letters, `` ` ``, `{` and TAB are not in it.

Capability enums gain values the new targets need: `filesystem` adds `tape` and `paper_tape`; `pointer`
adds `lightpen` and `touch`. No enum value is removed.

**Rejected:** shared keyboard layout files referenced by id. Only one pack per layout exists yet, and a
registry is easy to add later by letting `layout` point at a file; inline keeps one file per pack valid on
its own.

## 2. Display profiles (A2)

**Decision.** A profile is one file, `targets/<pack>/profiles/<profile-id>.yaml`, validated by a new
`schemas/display-profile.schema.json`. The pack lists its profiles explicitly (a stray file is an error,
not a silent extra) and names a default:

```yaml
profiles: [pc-mda, pc-cga, pc-ega]
default_profile: pc-cga
```

Profile ids are unique across all packs (they are already globally named in roadmap table 1.5), so
`--profile pc-ega` never needs the pack name.

**What a profile may override, and how it merges.** Each top-level key a profile may set has one merge
rule. **Field merge** means the profile's fields replace the same fields in the base and every other base
field is kept (one level deep: these blocks hold only scalars). **Whole replace** means the profile's value
replaces the base value entirely. A key the profile does not set is inherited unchanged. A profile file
also carries **metadata**, which is required and never merged: `schema_version`, `id`, `pack` (must equal
the directory's pack), `name` and `year`. Any key that is neither metadata nor in the table below
(`hardware`, `artifacts`, `toolchain`, `guidelines`, ...) is not allowed in a profile.

| Key | Merge | Rule |
|---|---|---|
| `capabilities` | field merge | may only **narrow** (below) |
| `emulator`, `timing`, `build_env` | field merge | free; `build_env` merges per variable |
| `display` | whole replace | free; the result must be a complete `display` for its `ui_paradigm` |
| `input` | whole replace | may only **narrow**: subsets of `buttons`, `keyboard.keys`, `pointer.buttons`; may drop a device |
| `palette`, `text_attributes` | whole replace | profile-only data for A10 (below) |

So the §8.2 `pc-mda` profile keeps `emulator.adapter` and `core` from the pack and adds `machine`, and its
`capabilities: {pointer: none}` changes one field and keeps the other eleven. `display` and `input` are
replaced whole because a partial display (CGA columns with MDA rows) or a merged key list is never what a
profile means; the validator still checks that a replaced `input` is a subset of the base.

**Narrowing capabilities.** Five capabilities are ordinal, and their enum lists them weakest first:
`keyboard_full`, `high_res_text`, `gpu_3d`, `audio_voice`, `multitasking`. For these a profile may set any
value at or before the base value. Every other capability (`network`, `auth`, `pointer`, `filesystem`,
`database`, `realtime_clock`, `browser_dom`) is nominal: `mouse` is not more or less than `lightpen`, and
`tape` is not less than `floppy`. A profile may set a nominal capability only to the base value or to
`none`. The validator holds the ordinal list; a new capability is nominal unless it is added to it.

So the pack base is the most capable machine, and each profile takes away. A pack with profiles may omit
`display` from its base; every profile must then give a complete `display`. `build_env` is a map of
environment variables passed to `build.sh` together with `DMK_PROFILE=<id>`.

**How a plan selects profiles.** `profiles: [..]` in the plan. Absent means the pack's `default_profile`
only; a plan opts in to each extra profile, because it must stay legal on each. When a plan selects more
than one profile, every artifact `path` must contain `{profile}`, or the builds would overwrite each other.
A plan may give `qa_script_by_profile: {<id>: [...]}`; a profile without an entry uses `qa_script`.

**`dmk check`** validates the plan once per selected profile against that effective platform. Errors are
prefixed with the profile: `[pc-mda] controls[2].pointer: pc-mda has no pointer`. The pass line lists the
profiles. Packs without profiles behave exactly as in 1.0.

**`dmk build`** builds every selected profile; `dmk build --profile <id>` builds one and fails if the plan
does not select it. `dmk targets` prints each pack's profiles indented under it.

**Data for the palette check (A10).** A profile with `bitmap`, `tilemap`, `window_gui` or `vector`
carries a `palette`; a text profile carries `text_attributes`. A10 checks a captured frame like this:

1. Crop to `active_area` if given (borders are not the program's pixels).
2. Map each pixel to the nearest entry of `colors`; any pixel further than `tolerance` (max per-channel
   difference, 0 to 255) from every entry is illegal.
3. The number of distinct colours must be at most `max_on_screen`.
4. If `sets` is given, the on-screen colours must fit one set plus at most `free` colours from `colors`
   (CGA: a fixed three-colour palette plus a free background).

`colors` are the sRGB values the **QA emulator** emits for each hardware colour, not the monitor's look
(phosphor tint is a web-hub filter, C4). `source: nominal` means the values come from hardware
documentation and A10 must confirm them against a capture before it may fail a build; `source: measured`
means confirmed. `generate: {levels: [..]}` expands to every RGB combination of the levels (EGA's 64).

For text profiles, A10 reads character and attribute bytes from video memory (B3) instead of pixels;
`text_attributes.allowed` lists the attributes the adapter can show, and anything else fails.

```json
{
  "palette": {"type": "object", "required": ["source", "max_on_screen"], "additionalProperties": false,
    "oneOf": [{"required": ["colors"]}, {"required": ["generate"]}],
    "properties": {
      "source": {"enum": ["nominal", "measured"]},
      "colors": {"type": "array", "minItems": 2, "items": {"$ref": "#/$defs/rgb"}},
      "generate": {"type": "object", "required": ["levels"], "properties": {
        "levels": {"type": "array", "items": {"type": "string", "pattern": "^[0-9A-F]{2}$"}}}},
      "max_on_screen": {"type": "integer", "minimum": 2},
      "sets": {"type": "array", "items": {"type": "object", "required": ["name", "colors"], "properties": {
        "name": {"type": "string"}, "colors": {"type": "array", "items": {"$ref": "#/$defs/rgb"}}}}},
      "free": {"type": "integer", "minimum": 0, "default": 0},
      "tolerance": {"type": "integer", "minimum": 0, "maximum": 255, "default": 0},
      "active_area": {"type": "object", "required": ["x", "y", "w", "h"],
        "additionalProperties": {"type": "integer", "minimum": 0}}}},
  "text_attributes": {"type": "object", "required": ["allowed"], "properties": {"allowed": {"type": "array",
    "items": {"enum": ["normal", "bright", "underline", "reverse", "blink", "fg16", "bg8", "bg16"]}}}},
  "$defs": {"rgb": {"type": "string", "pattern": "^#[0-9A-F]{6}$"}}
}
```

Full profile examples are in section 8.2.

**Rejected:** one pack per adapter (`dos-cga`, `dos-ega`, ...). It duplicates the toolchain, keyboard and
artifact rules a dozen times and cannot express "one program, many legal displays", which is the point of F4.

## 3. Artifact kinds (A3)

**Decision.** The 1.0 `artifact` object becomes a list, `artifacts`, in both platform and plan.

The **platform** says what the pack can produce, with hard limits and the verifier that checks it. The
**plan** says what this demake produces, with its own budget. Matching is by `kind` and `format`; a plan
artifact with no matching platform entry is an error. For every key named `max_*` in the plan budget, the
value must be at most the platform limit of the same name; a missing plan budget inherits the limits. A
plan `max_*` key with no platform limit of that name is legal: it is a budget the demake sets itself (e.g.
`max_lines: 200` on a paper roll, which has no line limit). Every `max_*` key in force, whether set by the
plan or inherited from platform `limits`, must be in the selected verifier's `measures` set (below);
`dmk check` rejects any other with `artifacts[i].budget.max_files: verifier size_only cannot measure it`,
so no budget is ever declared that nothing enforces. A pack that wants `max_files` on a disk names a
verifier that reads the directory. `media` is a declaration, compared at check time only: it must equal
the platform's value when the platform sets one. `charset` must equal the display's and is measured by
the verifier that lists it.
`hardware.max_rom_kb` and `toolchain.artifact_ext` move into the platform `artifacts` entry.

| Kind | Example formats | Budget fields (all optional, `max_*` compared to platform) |
|---|---|---|
| `rom` | `gb-dmg`, `snes-lorom`, `nes-ines` | `max_kb` |
| `disk_image` | `img-360k`, `d64`, `adf`, `dsk` | `max_kb`, `max_files`, `media` (string, must equal platform's) |
| `tape_image` | `tap`, `tzx`, `cas`, `wav` | `max_kb`, `max_load_seconds` (section 4) |
| `executable` | `dos-com`, `dos-mz`, `cbm-prg`, `cpm-com` | `max_kb`, `max_ram_kb` |
| `source_deck` | `cards-80`, `basic-listing`, `c-source` | `max_cards`, `max_lines`, `max_columns` |
| `paper_tape` | `ascii-8level` | `max_bytes` |
| `transcript` | `tty-text`, `vt100-esc` | `max_lines`, `max_columns`, `max_seconds`, `charset` (must equal the display's) |

```yaml
artifacts:   # platform
  - {kind: rom, format: gb-dmg, ext: .gb, verifier: gb_dmg, limits: {max_kb: 32}}
---
artifacts:   # plan
  - {kind: rom, format: gb-dmg, path: build/agent-chat-89.gb, budget: {max_kb: 32}}
```

```json
{
  "platform_artifact": {"type": "object", "required": ["kind", "format", "ext", "verifier"], "additionalProperties": false,
    "properties": {"kind": {"$ref": "#/$defs/kind"}, "format": {"type": "string", "pattern": "^[a-z0-9-]+$"},
      "ext": {"type": "string", "pattern": "^\\.[a-z0-9]+$"}, "verifier": {"type": "string", "pattern": "^[a-z0-9_]+$"},
      "limits": {"$ref": "#/$defs/budget"}}},
  "plan_artifact": {"type": "object", "required": ["kind", "format", "path"], "additionalProperties": false,
    "properties": {"kind": {"$ref": "#/$defs/kind"}, "format": {"type": "string"},
      "path": {"type": "string", "minLength": 1}, "budget": {"$ref": "#/$defs/budget"}}},
  "kind": {"enum": ["rom", "disk_image", "tape_image", "executable", "source_deck", "paper_tape", "transcript"]},
  "budget": {"type": "object", "additionalProperties": false, "properties": {
    "max_kb": {"type": "number", "exclusiveMinimum": 0}, "max_ram_kb": {"type": "number", "exclusiveMinimum": 0},
    "max_files": {"type": "integer", "minimum": 1}, "media": {"type": "string"},
    "max_load_seconds": {"type": "number", "exclusiveMinimum": 0}, "max_cards": {"type": "integer", "minimum": 1},
    "max_lines": {"type": "integer", "minimum": 1}, "max_columns": {"type": "integer", "minimum": 1},
    "max_bytes": {"type": "integer", "minimum": 1}, "max_seconds": {"type": "number", "exclusiveMinimum": 0},
    "charset": {"type": "string"}}}
}
```

Which budget keys apply to which kind is a validator table, not schema `if`/`then`: a key that does not
apply to the artifact's kind is an error naming the key and kind.

**Verifier interface.** A new package `dmk/verifiers/` replaces the `if plan["target_id"] == ...` branch in
`cmd_build`. The platform names the verifier, so adding a pack never edits `cli.py`.

```python
@dataclass
class VerifyResult:
    errors: list[str]
    warnings: list[str]
    facts: dict[str, Any]   # e.g. {"size_kb": 32.0, "summary": "DMG header & checksums verified"}

class Verifier(Protocol):
    id: ClassVar[str]                  # matches platform artifacts[].verifier
    kinds: ClassVar[frozenset[str]]    # kinds it accepts; a mismatch is a check-time error
    measures: ClassVar[frozenset[str]] # budget keys it enforces; any other max_* in force fails dmk check
    def verify(self, path: Path, budget: Mapping[str, Any], platform: Mapping[str, Any]) -> VerifyResult: ...

REGISTRY: dict[str, Verifier]  # filled by @register; get_verifier(id) raises on unknown ids
```

`platform` is the effective platform, so a verifier can read `timing` or `display.columns`. `cmd_build`
runs the verifier for every plan artifact and prints `BUILD OK: <path> (<size>, <summary>)`, keeping
today's wording. `dmk check` fails a platform whose `verifier` id is not registered. The old silent
`BUILD OK` for unknown targets goes away. First implementations, with their `measures`:

- `gb_dmg` and `snes_lorom`: today's `verify_gb_rom` and `verify_snes_rom`, unchanged logic. `{max_kb}`.
- `size_only`: file exists, size within `max_kb`. For packs with no format check yet; `dmk targets --all`
  shows it. `{max_kb}`.
- `transcript_text`: lines within `max_lines`, every line within `max_columns`, every character in
  `charset`, and `max_seconds` against the printing time (section 4). `{max_lines, max_columns,
  max_seconds, charset}`.
- `paper_tape_bytes`: size within `max_bytes`. `{max_bytes}`.
- `dos_com` (with the `dos` pack, not in SPEC-V2): size at most 65,280 bytes and no `MZ` signature.
  `{max_kb}`.

No first verifier measures `max_files`, `max_ram_kb`, `max_load_seconds` or `max_cards`, so until one
exists those keys fail `dmk check` wherever they are set; the schema keeps them so adding the verifier
needs no schema change.

**Rejected:** one verifier per target id, looked up by `target_id`. A pack with two artifact kinds (a
`.COM` and a disk image) needs two verifiers, and formats are shared across packs (`dos-com` and
`cpm-com` differ, but `cbm-prg` serves several Commodore machines).

## 4. Timing budgets (A4)

**Decision.** The platform gets an optional `timing` block of positive numbers; the plan gets an optional
`timing_budget`. Wrong types fail the schema, and the error names the field
(`schema error at timing.chars_per_second: 'ten' is not of type 'number'`).

| Field (platform `timing`) | Unit | Use | Enforced? |
|---|---|---|---|
| `frame_rate_hz` | Hz | QA converts `wait` frames to seconds | informational until B8 |
| `cpu_hz` | Hz | budget report (A9) | informational |
| `baud` | bit/s | with `bits_per_char`, derives characters per second | check-time consistency |
| `bits_per_char` | bits | start + data + parity + stop | check-time consistency |
| `chars_per_second` | char/s | printing and painting speed | **enforced** (below) |
| `line_feed_ms`, `carriage_return_ms` | ms | simulator pacing (D2, D3) | informational |
| `seek_ms` | ms | disk demakes | informational |
| `tape_bytes_per_second` | byte/s | tape load time | **enforced** for `tape_image` |
| `boot_seconds` | s | longest legal time to first output | **enforced** by QA |

Plan `timing_budget` fields: `max_boot_seconds` (at most the platform's `boot_seconds`) and
`max_session_seconds` (a transcript's total printing time).

Enforcement rules:

1. `dmk check`: if `baud` and `bits_per_char` are both set and `chars_per_second` is set, then
   `chars_per_second <= baud / bits_per_char` (110 / 11 = 10 for the ASR-33). If `chars_per_second` is
   missing it is derived. A `line_printer` display without either is an error.
2. Build time, static: `transcript_text` computes `characters / chars_per_second` and fails if it exceeds
   the artifact's `max_seconds` or the plan's `max_session_seconds`. The first tape verifier (not in
   SPEC-V2) will list `max_load_seconds` in its `measures` and fail if `size / tape_bytes_per_second`
   exceeds it; until then section 3 makes `dmk check` reject that key.
3. QA time: the `terminal` adapter (B5) fails if output arrives faster than `chars_per_second` by more
   than 5 % over any 10-character window. Every adapter fails a run whose first assertion passes later
   than `max_boot_seconds`; an adapter that cannot measure it reports `boot_seconds: not_measured`, which
   is a warning, not a pass.

Transcript QA steps, reserved here so plans can be written now and B5 implements them:

```yaml
qa_script:
  - {type: "HELLO\r"}                                   # keys sent at the device's own speed
  - {expect: "HELLO", within_s: 5, probe: input}        # text that must appear on the paper
  - {expect_bell: true, probe: sound}
```

```json
{
  "timing": {"type": "object", "additionalProperties": false, "properties": {
    "frame_rate_hz": {"$ref": "#/$defs/pos"}, "cpu_hz": {"$ref": "#/$defs/pos"},
    "baud": {"type": "integer", "minimum": 1}, "bits_per_char": {"type": "integer", "minimum": 5, "maximum": 12},
    "chars_per_second": {"$ref": "#/$defs/pos"}, "line_feed_ms": {"$ref": "#/$defs/pos"},
    "carriage_return_ms": {"$ref": "#/$defs/pos"}, "seek_ms": {"$ref": "#/$defs/pos"},
    "tape_bytes_per_second": {"$ref": "#/$defs/pos"}, "boot_seconds": {"$ref": "#/$defs/pos"}}},
  "timing_budget": {"type": "object", "additionalProperties": false, "properties": {
    "max_boot_seconds": {"$ref": "#/$defs/pos"}, "max_session_seconds": {"$ref": "#/$defs/pos"}}},
  "$defs": {"pos": {"type": "number", "exclusiveMinimum": 0}}
}
```

**Rejected:** enforcing every timing field in QA now. Frame pacing, seek and line-feed times need
adapters that do not exist (B3, B5, B8); a field that claims enforcement but is not checked is worse than
one that says "informational".

## 5. Scaffolder and conformance kit (A5, A6)

**Decision.** `dmk new-target <id> [--paradigm P] [--artifact KIND:FORMAT] [--profiles a,b]` copies the
template in `dmk/templates/target/` into `targets/<id>/`, substituting `{{id}}`, `{{paradigm}}` and the
artifact. It refuses to overwrite an existing directory. `--into <dir>` writes elsewhere (tests use a
temporary directory). The output passes `dmk check` against the schema; its `build.sh` exits 1 with
`not implemented`, so the pack cannot pass conformance until someone writes it.

```text
targets/<id>/
  platform.yaml          schema-valid; TODO markers in name, era and guidelines
  build.sh               usage line, exits 1 "not implemented"
  SOURCES.md             one line per hardware figure, with its citation
  profiles/              only with --profiles; one schema-valid file per id
  conformance/
    source-spec.yaml     shared verbatim by every pack (id conformance-probe)
    demake-plan.yaml     the probes as a QA plan
    src/README.md        what the skeleton program must do
    build/               the built skeleton artifact, committed
    results/<profile or default>.json
```

**What a skeleton must prove.** Six probes. The shared source spec has one feature per runtime probe;
the conformance plan keeps each or drops it as not applicable.

| Probe | Evidence | May be N/A when |
|---|---|---|
| `builds` | `dmk build` exits 0 and every verifier passes, for every profile | never |
| `boots` | first assertion passes within `boot_seconds` | never |
| `input` | an assertion that changes value after an input step (`assert_ram`, `assert_text` or `expect`) | never |
| `draws` | a `capture` that is non-blank, or an `expect` on printed text; palette-legal once A10 lands | never |
| `sound` | `assert_audio: non_silent` (B7); until B7, `assert_ram` on a sound-register write, recorded as `weak` | `hardware.audio_channels` is 0 **and** `hardware.bell` is false |
| `save` | write, a `reset: true` step, then an assertion that reads the value back | `capabilities.filesystem` is `none` |

N/A is mechanical, so it cannot be used to skip a hard probe: the validator rejects an N/A claim when the
condition in the table is false. A teleprinter has a bell, so it must ring it; it has a tape punch
(`filesystem: paper_tape`), so it must punch and read back.

```yaml
# targets/gameboy/conformance/demake-plan.yaml (abridged)
schema_version: "2.0"
id: conformance-gameboy
title: "Game Boy conformance skeleton"
source_id: conformance-probe
target_id: gameboy
artifacts:
  - {kind: rom, format: gb-dmg, path: build/conformance.gb}
not_applicable: {}          # e.g. {save: "filesystem: none"}; the reason must quote the rule
qa_script:
  - {wait: 30, assert_ram: {addr: booted, op: "==", value: 1}, probe: boots}
  - {wait: 1, capture: "01_drawn", probe: draws}
  - {hold: ["a"], frames: 4}
  - {wait: 2, assert_ram: {addr: presses, op: "==", value: 1}, probe: input}
  - {wait: 2, assert_ram: {addr: sound_writes, op: ">=", value: 1}, probe: sound}
  - {hold: ["start"], frames: 4}                       # skeleton writes 42 to SRAM on START
  - {reset: true}
  - {wait: 30, assert_ram: {addr: saved_value, op: "==", value: 42}, probe: save}
```

Each probe needs at least one step tagged with it that carries an assertion (`capture` with non-blank
counts for `draws`). The six-probe requirement applies to conformance plans only; in other plans a
`probe:` tag is still a claim of evidence and the tagged step must carry the evidence this table
requires for that probe. `dmk conformance <id>` builds, runs QA once per profile, and writes
`conformance/results/<profile or default>.json`:

```json
{
  "schema_version": "2.0", "target": "gameboy", "profile": null, "ok": true,
  "artifact_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
  "qa_run_id": "TO-FILL", "adapter": "emu_qa",
  "probes": {"builds": "pass", "boots": "pass", "input": "pass", "draws": "pass", "sound": "weak", "save": "pass"}
}
```

**Listing rule.** A pack is listed when every profile it declares has a committed result with `ok: true`
whose `artifact_sha256` equals the committed `conformance/build/` artifact. `weak` counts as passing; a
`fail` or a missing result does not. `dmk targets` prints listed packs only; `dmk targets --all` prints
every pack with its status and reason. `dmk web` skips showcases on unlisted packs with a warning.
`dmk check` still works on unlisted packs, so they can be developed. The rule is static, so CI can check it
without a QA server: a unit test re-hashes each committed conformance artifact and compares.

The QA server is not reachable from CI, so results are recorded by whoever runs `dmk conformance` and are
committed with the pack. A result is evidence of a real run: never write one by hand.

**Rejected:** declaring conformance in `platform.yaml` (`conformant: true`). It records a claim, not a run,
and it would not go stale when the skeleton changes; the hash in the result file does.

## 6. Toolchain pins (A11)

**Decision.** `toolchain` gains pin fields. The schema keeps them optional so ticket 1 can migrate
without them; from ticket 4 the listing rule (section 5) also requires `version` and `source`.

```yaml
toolchain:
  name: "GBDK-2020 (lcc / SDCC)"
  build_script: build.sh
  version: "TO-PIN"                      # exact release tag
  home_env: GBDK_HOME                    # build.sh already reads this variable
  probe:
    command: ["bin/lcc", "-v"]           # run relative to $GBDK_HOME
    version_regex: "([0-9]+\\.[0-9]+\\.[0-9]+)"
  source:
    url: "https://github.com/gbdk-2020/gbdk-2020/releases/download/TO-PIN/gbdk-linux64.tar.gz"
    sha256: "0000000000000000000000000000000000000000000000000000000000000000"
    licence_spdx: "TO-PIN"
  container:                             # optional
    image: "ghcr.io/ianlintner/dmk-gbdk"
    digest: "sha256:0000000000000000000000000000000000000000000000000000000000000000"
```

```json
{
  "toolchain": {"type": "object", "required": ["name", "build_script"], "additionalProperties": false, "properties": {
    "name": {"type": "string"}, "build_script": {"type": "string"}, "version": {"type": "string", "minLength": 1},
    "home_env": {"type": "string", "pattern": "^[A-Z_][A-Z0-9_]*$"},
    "probe": {"type": "object", "required": ["command", "version_regex"], "properties": {
      "command": {"type": "array", "minItems": 1, "items": {"type": "string"}}, "version_regex": {"type": "string"}}},
    "source": {"type": "object", "required": ["url", "sha256"], "properties": {
      "url": {"type": "string", "pattern": "^https://"}, "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
      "licence_spdx": {"type": "string"}}},
    "container": {"type": "object", "required": ["image", "digest"], "properties": {
      "image": {"type": "string"}, "digest": {"type": "string", "pattern": "^sha256:[0-9a-f]{64}$"}}}}}
}
```

**`dmk doctor [--target id] [--download] [--containers] [--qa] [--json]`** checks, per pack:

1. **Pinned:** `version`, `source.url` and `source.sha256` are present. Else status `unpinned`.
2. **Installed:** `$<home_env>` is set and `probe.command[0]` exists and is executable. Else `missing`.
3. **Version:** runs the probe (10 s timeout); the first `version_regex` group must equal `version`.
   Else `mismatch`.
4. `--download`: fetches `source.url` into the user cache and compares SHA-256. Else `checksum-mismatch`.
   Off by default: it is network and can be hundreds of megabytes.
5. `--containers`: `docker` or `podman` `image inspect <image>@<digest>` succeeds locally. It never pulls.
6. `--qa`: opens a TCP connection to `EMU_QA_URL` (5 s timeout) and reports reachable or not.

Exit code, from the statuses of all selected packs: 1 if any pack is `mismatch` or `checksum-mismatch`,
whatever the others are; otherwise 2 if any pack is `missing` or `unpinned`; otherwise 0. "Wrong" beats
"not installed", so a CI machine without toolchains (exit 2) can tell the two apart, and one wrong pin is
never hidden by another pack being absent. `--json` reports each pack's status separately.
`dmk build` runs check 3 for the plan's pack first and refuses on `mismatch` unless
`--allow-toolchain-mismatch` is given, which it prints in the build output.

**Rejected:** containers as the only supported path. They need a registry, an image build per family and
pulls of hundreds of megabytes; the owner prefers lean setups, and today's builds use local installs.
The digest field makes containers reproducible when they arrive, without requiring them.

## 7. Versioning and migration

**Decision.** All three schemas move to `schema_version: "2.0"`. 1.0 files stay valid:

- The current schemas are frozen as `schemas/v1/*.schema.json`. The loader validates a `"1.0"` file
  against them, upgrades it in memory with `dmk/migrate.py`, then runs every 2.0 check, and prints one
  warning per file: `schema 1.0 is deprecated; run dmk migrate <file>`.
- `dmk migrate <file> [--write]` prints or writes the 2.0 form. The upgrade is a pure function, so the
  same input always gives the same output.
- 1.0 support is removed no earlier than the 0.3 line (A13).

**Exact edits to the two packs** (both, unless a value is given per pack):

| 1.0 | 2.0 |
|---|---|
| `schema_version: "1.0"` | `schema_version: "2.0"` |
| `hardware.max_rom_kb: 32` (gameboy), `512` (snes) | removed; becomes `artifacts[0].limits.max_kb` |
| `toolchain.artifact_ext: ".gb"` / `".sfc"` | removed; becomes `artifacts[0].ext` |
| (none) | `artifacts[0]`: `kind: rom`, `format: gb-dmg` / `snes-lorom`, `verifier: gb_dmg` / `snes_lorom` |
| `input.pointer: false`, `input.keyboard: false` | removed |
| (none) | `timing: {frame_rate_hz: 59.73}` (gameboy), `{frame_rate_hz: 60.10}` (snes) |

`display`, `capabilities`, `emulator`, `guidelines` and every other `hardware` key stay as they are.

**Exact edits to the three showcases:**

| File | 1.0 | 2.0 |
|---|---|---|
| `demake-plan.yaml` | `schema_version: "1.0"` | `"2.0"` |
| `demake-plan.yaml` | `artifact: {rom_path: P, max_rom_kb: N}` | `artifacts: [{kind: rom, format: F, path: P, budget: {max_kb: N}}]`, F = `gb-dmg` or `snes-lorom` |
| `source-spec.yaml` | `schema_version: "1.0"` | `"2.0"` (no other change) |

`controls`, `screens`, `dispositions` and `qa_script` are untouched. Every reader of `plan["artifact"]`
switches to `artifacts`: `dmk/cli.py` (the build path at lines 73-94, replaced by the verifier loop of
section 3, and the QA path at line 115, which takes the first artifact the QA adapter can run, today the
first `rom`), `dmk/validator.py:107` (replaced by the budget rule of section 3), and `dmk/cutsheet.py:33`
and `dmk/web.py:24,86` (the first `rom` entry). After ticket 1,
`grep -rnE "\[[\"']artifact[\"']\]" dmk` must exit 1 (no match, either quote style); exit 0 is a
leftover reader and exit 2 is a broken search, and both fail the ticket. Regenerated
`CUTSHEET.md` files must come out byte-identical, and a diff there is a bug in the migration.

**The committed ROMs stay byte-identical.** No SPEC-V2 ticket rebuilds a showcase. Ticket 1 adds
`tests/test_rom_fixity.py`, which pins these SHA-256 values (measured on `main` at `a09eb4a`) and runs each
ROM through its verifier via the new interface:

```yaml
showcases/agent-chat-gb/build/agent-chat-89.gb: 5dc0c6f2a4b7e706c3f3814a1976d1e65584f193670a5dc5608b6cde27bb8c9f
showcases/blockcraft-gb/build/blockcraft-89.gb: 76a7ac0c8cc996c94e149600a8eccaa2b0578a84952cd518bf3356e8b87d9945
showcases/blockcraft-snes/build/blockcraft-93.sfc: 458d708f0559373c2f9e54becde0b8fca965fb69f39321423306ff69b56c6474
```

A later card that rebuilds a ROM on purpose updates the pin in the same PR, so the change is visible in review.
Ticket 1 also keeps copies of today's five 1.0 files under `tests/fixtures/v1/` and tests that
`migrate.upgrade(v1)` equals the committed 2.0 file, so the hand edit and the tool cannot drift apart.

**Rejected:** a hard cut to 2.0 that rejects 1.0 files. It costs one small module to avoid breaking any
plan written outside this repository, and the migration test needs the 1.0 reader anyway.

## 8. Worked examples

Three platforms as unlike each other as the catalogue allows: a cartridge console, a PC with switchable
display adapters, and a teleprinter with no screen.

### 8.1 `gameboy`, as it is today, in 2.0 form

```yaml
schema_version: "2.0"
id: gameboy
name: "Nintendo Game Boy (DMG-01)"
era: "1989 Handheld 8-bit"
hardware: {cpu: "Sharp LR35902 @ 4.19 MHz", ram_kb: 8, vram_kb: 8, audio_channels: 4}
display: {width: 160, height: 144, tile_cols: 20, tile_rows: 18, max_colors: 4, ui_paradigm: tilemap}
input:
  buttons: [UP, DOWN, LEFT, RIGHT, A, B, START, SELECT]
capabilities: {network: none, auth: none, pointer: none, keyboard_full: none, filesystem: sram, database: none,
               realtime_clock: none, gpu_3d: none, high_res_text: none, audio_voice: none, multitasking: none,
               browser_dom: none}
timing: {frame_rate_hz: 59.73}
artifacts:
  - {kind: rom, format: gb-dmg, ext: .gb, verifier: gb_dmg, limits: {max_kb: 32}}
toolchain: {name: "GBDK-2020 (lcc / SDCC)", build_script: "build.sh"}
emulator: {adapter: "emu_qa", core: "Mesen2 (Game Boy DMG)"}
guidelines:
  - "Keep every screen within 20x18 8x8 tiles (160x144 pixels) and 4 DMG shades."
  - "Keep default cartridge builds at 32 KB (ROM-only, no mapper) unless a larger bank-switched target is explicitly justified."
```

(The other three 1.0 guidelines carry over unchanged; they are cut here for length. Pins arrive in ticket 4.)
The plan change is the `artifacts` block shown in section 3; nothing else in the three showcases moves.

### 8.2 `dos` with `pc-mda`, `pc-cga` and `pc-ega`

```yaml
# targets/dos/platform.yaml
schema_version: "2.0"
id: dos
name: "IBM PC compatible running DOS"
era: "1981-1990 PC"
hardware: {cpu: "Intel 8088 @ 4.77 MHz", ram_kb: 640, audio_channels: 1, bell: true}
profiles: [pc-mda, pc-cga, pc-ega]
default_profile: pc-cga
input:
  keyboard:
    layout: pc-83
    keys: [ESC, "0..9", MINUS, EQUALS, BACKSPACE, TAB, "A..Z", LBRACKET, RBRACKET, ENTER, CTRL, SEMICOLON,
           APOSTROPHE, BACKQUOTE, LSHIFT, BACKSLASH, COMMA, PERIOD, SLASH, RSHIFT, KP_ASTERISK, ALT, SPACE,
           CAPS_LOCK, "F1..F10", NUM_LOCK, SCROLL_LOCK, "KP_0..KP_9", KP_MINUS, KP_PLUS, KP_PERIOD]
    aliases: {UP: KP_8, DOWN: KP_2, LEFT: KP_4, RIGHT: KP_6, HOME: KP_7, END: KP_1}
    case: mixed
  pointer: {device: mouse, buttons: [LEFT, RIGHT]}
capabilities: {network: none, auth: none, pointer: mouse, keyboard_full: full, filesystem: floppy,
               database: flatfile, realtime_clock: none, gpu_3d: none, high_res_text: full, audio_voice: none,
               multitasking: none, browser_dom: none}
timing: {cpu_hz: 4772727, boot_seconds: 20}
artifacts:
  - {kind: executable, format: dos-com, ext: .com, verifier: dos_com, limits: {max_kb: 63.75}}
  - {kind: disk_image, format: img-360k, ext: .img, verifier: size_only, limits: {max_kb: 360, media: "5.25in 360K"}}
toolchain: {name: "OpenWatcom v2 (16-bit real mode)", build_script: build.sh}
emulator: {adapter: dosbox_x, core: "DOSBox-X"}
---
# targets/dos/profiles/pc-mda.yaml
schema_version: "2.0"
id: pc-mda
pack: dos
name: "Monochrome Display Adapter"
year: 1981
display: {ui_paradigm: text_grid, columns: 80, rows: 25, width: 720, height: 350, charset: cp437}
text_attributes: {allowed: [normal, bright, underline, reverse, blink]}
input:            # narrowed: same keyboard, no pointer
  keyboard:
    layout: pc-83
    keys: [ESC, "0..9", "A..Z", ENTER, CTRL, ALT, LSHIFT, RSHIFT, SPACE, TAB, BACKSPACE, "F1..F10", "KP_0..KP_9"]
    aliases: {UP: KP_8, DOWN: KP_2, LEFT: KP_4, RIGHT: KP_6}
capabilities: {pointer: none}
emulator: {machine: mda}
build_env: {DMK_VIDEO: mda}
---
# targets/dos/profiles/pc-cga.yaml
schema_version: "2.0"
id: pc-cga
pack: dos
name: "Color Graphics Adapter, 320x200 graphics"
year: 1981
display: {ui_paradigm: bitmap, width: 320, height: 200, max_colors: 4}
palette:
  source: nominal
  colors: ["#000000", "#0000AA", "#00AA00", "#00AAAA", "#AA0000", "#AA00AA", "#AA5500", "#AAAAAA",
           "#555555", "#5555FF", "#55FF55", "#55FFFF", "#FF5555", "#FF55FF", "#FFFF55", "#FFFFFF"]
  max_on_screen: 4
  free: 1                                   # the background may be any of the 16
  sets:
    - {name: p0-low,  colors: ["#00AA00", "#AA0000", "#AA5500"]}
    - {name: p0-high, colors: ["#55FF55", "#FF5555", "#FFFF55"]}
    - {name: p1-low,  colors: ["#00AAAA", "#AA00AA", "#AAAAAA"]}
    - {name: p1-high, colors: ["#55FFFF", "#FF55FF", "#FFFFFF"]}
    - {name: m5-low,  colors: ["#00AAAA", "#AA0000", "#AAAAAA"]}
    - {name: m5-high, colors: ["#55FFFF", "#FF5555", "#FFFFFF"]}
emulator: {machine: cga}
build_env: {DMK_VIDEO: cga}
---
# targets/dos/profiles/pc-ega.yaml
schema_version: "2.0"
id: pc-ega
pack: dos
name: "Enhanced Graphics Adapter, 640x350"
year: 1984
display: {ui_paradigm: bitmap, width: 640, height: 350, max_colors: 16}
palette: {source: nominal, generate: {levels: ["00", "55", "AA", "FF"]}, max_on_screen: 16}
emulator: {machine: ega}
build_env: {DMK_VIDEO: ega}
---
# showcases/taskboard-dos/demake-plan.yaml (abridged: screens, dispositions and qa_script omitted)
schema_version: "2.0"
id: taskboard-dos
title: "Task Board '84"
source_id: task-board-2026
target_id: dos
profiles: [pc-mda, pc-cga, pc-ega]
artifacts:
  - {kind: executable, format: dos-com, path: "build/taskbd-{profile}.com", budget: {max_kb: 48}}
controls:
  - {key: "UP/DOWN/LEFT/RIGHT", action: "Move between cards and columns"}
  - {key: ENTER, action: "Open the selected card"}
  - {text: line, action: "Type a card title"}
  - {key: F10, action: "Quit to DOS"}
timing_budget: {max_boot_seconds: 10}
```

`dmk check showcases/taskboard-dos` validates three times. `pc-mda` narrowed `input` and removed the
pointer, so adding `- {pointer: LEFT, ...}` fails with `[pc-mda] controls[4].pointer: pc-mda has no
pointer`, while `pc-cga` and `pc-ega` accept it. `dmk build --profile pc-ega` builds only
`build/taskbd-pc-ega.com`. The palettes are `nominal` (the standard RGBI and 2-bit-per-channel values);
A10 confirms them against DOSBox-X captures before failing a build on them. B3 confirms the DOSBox-X
machine names.

### 8.3 `tty-asr33`

```yaml
# targets/tty-asr33/platform.yaml
schema_version: "2.0"
id: tty-asr33
name: "Teletype Model 33 ASR style teleprinter"
era: "1963 Teleprinter"
hardware: {cpu: "none in the device; programs run in the dmk tty VM (TTY-ROOM decides)", ram_kb: 4,
           audio_channels: 0, bell: true}
display: {ui_paradigm: line_printer, columns: 72, charset: ascii-upper, paper: roll}
input:
  keyboard:
    layout: asr33
    keys: ["A..Z", "0..9", SPACE, COMMA, PERIOD, SLASH, SEMICOLON, COLON, MINUS, CTRL, SHIFT, REPT, HERE_IS,
           BREAK, LINE_FEED, RETURN, RUB_OUT]
    case: upper_only
capabilities: {network: serial, auth: none, pointer: none, keyboard_full: full, filesystem: paper_tape,
               database: none, realtime_clock: none, gpu_3d: none, high_res_text: limited, audio_voice: none,
               multitasking: none, browser_dom: none}
timing: {baud: 110, bits_per_char: 11, chars_per_second: 10}
artifacts:
  - {kind: transcript, format: tty-text, ext: .txt, verifier: transcript_text,
     limits: {max_columns: 72, charset: ascii-upper}}
  - {kind: paper_tape, format: ascii-8level, ext: .tape, verifier: paper_tape_bytes}
toolchain: {name: "dmk tty VM assembler (TTY-ROOM)", build_script: build.sh}
emulator: {adapter: terminal, core: "dmk tty core (D1)"}
---
# showcases/agent-chat-tty/demake-plan.yaml (abridged: dispositions omitted)
schema_version: "2.0"
id: agent-chat-tty
title: "Agent Chat '63"
source_id: agent-chat-2026
target_id: tty-asr33
artifacts:
  - {kind: transcript, format: tty-text, path: build/agent-chat-63.txt,
     budget: {max_columns: 72, max_lines: 200, max_seconds: 600, charset: ascii-upper}}
controls:
  - {text: line, action: "Type a question; RETURN sends it"}
  - {key: "CTRL+G", action: "Ring the bell to approve a tool call"}
  - {key: BREAK, action: "Interrupt a reply"}
screens:
  - {id: banner, title: "Printed banner", purpose: "Session header and the list of commands, printed once."}
timing_budget: {max_session_seconds: 600}
qa_script:
  - {expect: "READY", within_s: 30, probe: boots}
  - {type: "WHAT IS A DEMAKE\r"}
  - {expect: "A DEMAKE", within_s: 120, probe: input}
```

`line_printer` makes this the hardest test of the schema: no `rows`, no colours, no frames, no `capture`
steps, a keyboard and no buttons, `chars_per_second` cross-checked against 110 baud at 11 bits per
character, and a transcript whose printing time is a budget. A 7,000-character transcript fails
`max_seconds: 600` at build time (700 s at 10 characters per second) before any QA runs.

## 9. Implementation plan

The four follow-on tickets stand, in their current serial order. Amendments, each also listed in the PR:

1. **Schema v2 with migration** (sections 1, 3, 4, 7). Confirmed. Add: frozen `schemas/v1/`,
   `dmk/migrate.py` with `dmk migrate`, `tests/test_rom_fixity.py`, the v1-fixture upgrade test, the
   capability enum additions, and the `dmk/verifiers/` package. The palette and profile schemas are not
   in this ticket. Split `dmk/validator.py` into `dmk/rules/` modules (input, artifacts, timing) while
   touching it, because all four tickets edit that file.
2. **Display profiles** (section 2). Confirmed. Add: the `palette` and `text_attributes` schema, and an
   offline `frame_colours_legal(png_path, profile)` function tested on small synthetic PNGs decoded with
   the standard library (no Pillow dependency). Wiring it into QA belongs to B3/A10, not here.
3. **Scaffolder and conformance kit** (section 5). Confirmed, with two conditions. First, the save probe
   needs a `reset` step in the QA adapter; whether emu-qa supports one is unverified, so check its API
   first and block if it does not. Second, the listing rule takes effect in this ticket, so Game Boy and
   SNES results must land in the same PR, or `dmk targets` and the web hub lose both packs.
4. **Toolchain pins with `dmk doctor`** (section 6). Confirmed. Add: real pins for GBDK-2020 and
   PVSnesLib (checksums computed from the downloaded release, not copied), and the listing rule's pin
   requirement. Building container images is not in this ticket (heavy, and A11 lists it separately).

Collision note: tickets 1 to 4 all edit `schemas/platform-spec.schema.json`, `dmk/validator.py` and
`dmk/cli.py`. Keep them serial; do not run any two in parallel.
