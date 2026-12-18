## Usual Cuts

Background layers are used for static scenery and one scrolling playfield. The
mode 7 style transforms of the original are replaced with a fixed tiled grid;
colour cycling carries the motion instead of extra sprites.

## Build & QA Notes

Assets are assembled separately from code. Sprites, tiles and palettes are
checked into the pack so a build does not depend on an image tool at site
generation time. QA captures frames across the screen transitions and checks the
state flags that drive them.

## Quirks

Two screens can share a tile bank with different palettes, so a frame may look
unchanged while the palette register changed. Timing differs between regions;
QA uses the region declared by the pack rather than the host machine's region.
