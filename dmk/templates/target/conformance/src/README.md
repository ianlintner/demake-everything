# Conformance skeleton for {{id}}

Write the smallest program for {{id}} that does this, with these named variables in RAM:

- `booted`: set to 1 once the program is running.
- `presses`: counts presses of the probe input (the first button or key of the plan's controls).
- `sound_writes`: counts writes to the sound hardware; one write per press.
- `saved_value`: on the second press, save 42 to persistent storage, and after a reset read it back into `saved_value`.
- Draw something visible on boot.

Build it with `../build.sh` into `build/`, run `dmk conformance {{id}}`, and commit the build and the result.

For multi-tile artwork use `python3 -m dmk art <scene.py> --target {{id}} --out <dir> --preview` to pack geometry into authentic hardware assets.
