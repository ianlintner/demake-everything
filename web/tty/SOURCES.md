# Sources for web/tty

One line per hardware figure the core uses. The device is a Teletype Model 33 style teleprinter (ASR:
keyboard, printer, tape reader and punch). The reference read for the figures marked "read" is the
Wikipedia article https://en.wikipedia.org/wiki/Teletype_Model_33 (fetched 2026-12-18); it is a secondary
source, so a later ticket may replace a line with a manufacturer document. Lines marked "not verified" are
this cut's own reading and say so.

- Columns: 72 (`COLUMNS` in `device.js`). Read: the article says the printer "supported 74-character
  lines, although 72 characters is often commonly stated"; the spec 8.3 platform (`display.columns: 72`)
  fixes 72 for this project.
- Pitch: 10 characters per inch on 8.5-inch paper. Read: same article, "fixed pitch of 10 characters per
  inch". Used by the later paper/view ticket, not by the core.
- Rate: 10 characters per second, 110 baud, 11 bits per character. Read: same article ("maximum ten
  characters per second", "symbol rate of 110 baud"); the spec 8.3 `timing` block carries the figures. The
  core takes no clock; pacing is ticket 3.
- Character set: 7-bit ASCII with an eighth parity bit, upper case subset only; codes 32 to 95 print.
  Read: same article ("only supports an upper-case subset ... does not support lower-case letters or the
  `, {, |, }, and ~ characters").
- Lower-case fold: codes 96 to 126 (`` ` `` a..z `{ | } ~`) print as the glyph 32 below (`@` A..Z `[ \ ] ^`).
  Not verified: the article gives the unsupported set but not what the machine does with those codes; the
  mapping is this core's choice, and it keeps the output inside the `ascii-upper` charset.
- Parity: the eighth bit is ignored on receive. Read: same article (one parity bit with the seven-bit code).
- Bell: BEL (code 7) rings the bell and prints nothing. Not verified in this cut; ASCII control code 7.
- Line feed and carriage return: LF (10) moves the paper only and CR (13) returns the carriage only, so CR
  without LF overstrikes. Not verified in this cut; follows the mechanism (carriage and paper are separate
  motions) and the project's `tty-text` transcript format.
- Right margin: no automatic wrap; characters past the margin strike the last column. Not verified in
  this cut; stated by the card TTY-CORE:2 as the D4 quirk.
- Tape control: DC1 (17) reader start, DC2 (18) punch on, DC3 (19) reader stop, DC4 (20) punch off.
  Read: the article names codes 17 and 19 (XON, XOFF) as Model 33 assignments; DC2 and DC4 as punch
  on/off are not verified in this cut. The core only calls hooks; tape behaviour is TTY-KEYS.
- Key names (`LINE_FEED`, `RETURN`, `RUB_OUT`, `BREAK`, `HERE_IS`, `REPT`): listed in spec 8.3
  `input.keyboard.keys`. Not used by this core; the keyboard is TTY-KEYS.

## View (ticket TTY-CORE:3)

- Pacing: 1x is 10 characters per second (one slot of 100 ms per character); 3x and instant are the room's
  own speed-ups. Read for 1x: same article as the Rate line above. 3x and instant: not verified, a
  convenience, not a hardware figure.
- Paper pitch on screen: 10 characters per inch, drawn as 10 CSS pixels per column (`--cw` in `room.css`),
  so the 72 columns are 720 px. Read: same article (10 characters per inch). The pixel scale is not verified,
  it is the room's own choice.
- Line height: 20 px per paper line (`--lh`), 6 lines per inch at 120 px per inch. Not verified: the room's
  own choice; the article is not cited for the line spacing.
- Visible roll: 14 lines above the platen, tear bar drawn across the top edge. Not verified: the room's own
  layout.
- Carriage-return sweep: 120 to 450 ms, longer for a longer line. Not verified: the room's own choice.
- Ribbon: a fresh ribbon lasts 6000 strikes and fades linearly to a faint ghost (25 percent ink). Not
  verified: a drawing parameter, not a measured ribbon life.
- Ink unevenness: opacity 75 to 100 percent of the ribbon's level and vertical offset within 1 px, from a
  seeded generator. Not verified: the room's own choice.
