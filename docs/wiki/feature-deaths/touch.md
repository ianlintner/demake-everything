# How Touch Dies

Touch input assumes a dense, absolute pointing surface: a finger lands at a coordinate, the OS resolves it to a widget, and the widget reacts. A D-pad offers four discrete directions and a handful of buttons. The demake therefore cannot translate touch events one-for-one; it must re-express *intent* as a sequence of discrete selections. The feature dies as a gesture and survives, if it survives, as a cursor, a cycle, or a menu.

## Mapped source-spec capability

`pointer` is the exact capability from `schemas/source-spec.schema.json`. It is declared by features that require mouse look, drag-and-drop, raycast picking, or any free positional selection. Related capabilities such as `keyboard_full` and `high_res_text` often appear on the same features — a 3×3 crafting grid needs both a pointer and enough text to label the slots — but each is judged independently. With `pointer: none`, `keep` is illegal for pointer-dependent features; the plan must name a concrete D-pad or button substitute, or drop the feature.

## Era Substitutes

- **8-bit / handheld:** replace continuous aiming with a visible discrete reticle. D-pad directions move an OAM sprite across adjacent targets; a single button confirms. A 1-tile aim cursor makes mining and building instant because the player can always see what will be affected. For grid crafting, collapse drag-and-drop into a recipe list and let LEFT/RIGHT cycle entries — the player chooses *what* to make rather than *where* to drag.
- **16-bit / PC:** spend the extra sprite and palette budget on a richer reticle: six vertical aim positions, facing mirroring, or an animated highlight. A SNES pad still has no absolute coordinates, so the interaction remains a cycle rather than a drag; the advantage is that more states can be displayed at once without flicker.
- **Text / teleprinter:** make selection a numbered menu. Instead of tapping a widget, the reader enters a line number or moves a highlighted prompt and presses Enter. The printed transcript records each choice, which turns pointing into an audit trail: the visible line is the target.

## Shipped Examples

- `blockcraft-gb` (`gameboy`) substitutes `fp_mouse_look` with a D-Pad directional targeting reticle selecting the adjacent tile ahead, above, or below the miner, and compresses `pocket_crafting` into a three-recipe overlay instead of mouse drag-and-drop.
- `blockcraft-gbc` (`gbc`) uses its own colour-separated reticle and the same three-recipe substitution.
- `blockcraft-snes` (`snes`) substitutes `fp_mouse_look` with a six-position D-pad aim reticle mirrored by facing direction; `crafting_stations` is substituted with a proximity-gated recipe list because there is no pointer for a 3×3 grid.
- `agent-chat-gb` (`gameboy`) substitutes `prompt_composer` with a curated four-prompt D-Pad selector and LEFT/RIGHT tier override, explicitly citing the lack of a full keyboard and pointer-style editor.

No current showcase ships a real touchscreen port; these dispositions are the evidence for how touch dies.
