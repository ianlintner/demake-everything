## Usual Cuts

The original screen is redesigned around a tile grid, not a frame buffer. Text
is rewritten short enough for a narrow status row, and complex input is replaced
with a D-Pad cursor. Anything that needed a pointer becomes a highlighted list.

## Build & QA Notes

Builds use the pack's pinned assembler and linker. ROM size is checked after
linking; a failing size check is treated as a build failure, never as a warning.
QA walks each screen, captures a contact sheet, and compares a small set of RAM
addresses before and after input.

## Quirks

The palettes are register writes rather than pixel values, so a screenshot can
look correct while the register state is wrong. Save data lives in a small
cartridge RAM bank and must survive a soft reset; a cold start is not evidence
that saving works.
