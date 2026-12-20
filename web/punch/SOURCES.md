# Sources for web/punch

One line per hardware figure the core uses. This room models an IBM 029-style keypunch and
the 80-column punched card it punches. The reference read for the hardware figures below is
Doug Jones's "Punched Card Codes" mirror,
https://landley.net/history/mirror/pre/punchedcards/codes.html (fetched 2026-12-20), which
reproduces the row chart and the 029/EBCDIC graphic rows; the manufacturer reference is the
*IBM 29 Card Punch Reference Manual*, A24-3332-3, figure 1 ("Card Codes and Graphics for
64-Character Set"), available at https://bitsavers.org/pdf/ibm/punchedCard/Keypunch/029/A24-3332-3_29_Reference_Man.pdf
(fetched 2026-12-20). Both are secondary/public archive reads; no manual text or image is
bundled here. Lines marked "not verified" are this cut's own choices. All punch patterns and
prose in `hollerith.js`, `carddeck.js` and this file were written from those published charts.

- Card width: 80 columns, numbered 1 to 80 from the left (`CARD_COLUMNS`). Read: Jones,
  "The standard punched card had 80 columns, numbered 1 to 80 from left to right"; the IBM 29
  manual also describes card fields out to column 80.
- Card height: 12 punch rows (`CARD_ROWS`). Read: IBM 29 manual, "Each column has 12 punching
  positions: one each for the digits 1 to 9, and one each for the zones 0, 11, and 12."
- Row order: 12, 11, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, top to bottom. Read: Jones's row chart,
  which also notes that row 0 doubles as the third zone row.
- Zone rows: 12 and 11 (also called X and 11-zone); row 0 acts as a zone when combined with a
  digit. Read: Jones, "Rows were numbered and grouped as follows" and "row 0 ... served to mark
  one of the three zones"; IBM 29 manual, "A letter is a combination of one zone punch and one
  digit punch ... A is a 12-zone and digit-1 punches, N is an 11-zone and digit-5 punches, and
  Z is a 0-zone and digit-9 punches."
- Digit rows: 0 to 9; a digit is one punch in its row (`0`..`9`). Read: IBM 29 manual, "The
  digits are recorded by punching a single hole in the corresponding digit or zero position."
- Letters: A-I = 12-1..12-9, J-R = 11-1..11-9, S-Z = 0-2..0-9. Read: Jones's 029 chart row and
  the IBM 29 manual quote above.
- Special characters: `&` = 12, `-` = 11, `/` = 0-1; the remaining two-punch codes are
  12-8-2..7, 11-8-2..7, 0-8-3..7 and 8-2..7. Read: Jones's chart and its 029 row
  `&-0123456789ABCDEFGHIJKLMNOPQR/STUVWXYZ:#@'="¢.<(+|!$*);¬ ,%_>?`.
- Character set size: the IBM 29 manual calls the expanded keyboard a "64-character" or
  "arrangement EL" keyboard, System/360 compatible. Read: IBM 29 manual, "These 64 characters
  are known as arrangement EL". The published chart lists 62 non-space graphics; Mackenzie,
  *Coded Character Sets, History and Development* (quoted in the search result at
  https://archive.org/stream/mackenzie-coded-char-sets/Mackenzie_CodedCharSets_djvu.txt,
  fetched 2026-12-20) notes 64 hole patterns with the no-hole pattern used by space, leaving 63
  to be assigned. This core therefore exposes a frozen 64-entry map: 62 chart graphics, space
  (no punches) and one room extension (backslash, below).
- Exact 64-character set in this core (`IBM029_CHARACTERS`, in table order): space, `&`, `-`,
  `0`..`9`, `A`..`Z`, `/`, `[`, `.`, `<`, `(`, `+`, `|`, `!`, `$`, `*`, `)`, `;`, `]`, `,`,
  `%`, `_`, `>`, `?`, `\`, `:`, `#`, `@`, `'`, `=`, `"`. Read for all but the two bracket and
  the backslash aliases: Jones's 029 chart row above. The chart prints a cent sign at 12-8-2
  and a logical NOT at 11-8-7; EBCDIC's usual graphic aliases `[` (12-8-2) and `]` (11-8-7)
  are used so the core stays plain ASCII. Those two alias choices are read from Jones's EBCD
  and EBCDIC rows (`[` and `]` in the EBCD row, `[`/`]` as 4A/5F-style aliases in the
  System/360 table); the physical hole patterns are unchanged.
- Backslash: `\` = 0-8-1. **Not verified.** The 029 keyboard has no backslash key (Jones's
  chart assigns 0-8-7 to `?`), and IBM's EBCDIC does not print one. This room uses the otherwise
  unassigned 0-8-1 pattern so that common listing text can round-trip. It is a room extension,
  not a claim about the hardware; `strict` mode still rejects lowercase, and any character not
  in the 64-entry map is rejected.
- Unassigned punch patterns (for example 12-8-1, 11-8-1, 0-8-2): no character. Read: the
  chart's blank cells. `decodePunches` rejects an unknown pattern rather than guessing.
- Lowercase: no lowercase on the card. Read: Jones, "the machine ... only supports an
  upper-case subset" (said of the ASR 33 in `web/tty/SOURCES.md`) and the 029 chart, which has
  only A-Z; Columbia's 029 page also notes the set "lacks lowercase letters". Folding `a`..`z`
  to `A`..`Z` on encode is this core's default and is **not verified** as a hardware behaviour;
  `{ strict: true }` instead rejects them.
- Corner cut: upper-left (`cornerCut: 'upper-left'`). Read: IBM 29 manual, "Corner Cuts"
  section and figure 1's cut corner; Jones's card diagram also shows the top-left corner cut.
- Card fields: columns 1-5, 6, 7-72, 73-80 are the usual COBOL/Fortran punching fields.
  **Not verified** in this cut: the core stores all 80 columns uniformly and does not interpret
  the fields; divisions of columns are a convention of the programs punched on the card, not a
  feature of the 029 mechanism. The IBM 29 manual's program-card examples show similarly divided
  fields (for example columns 3-6 and 26-31), but do not fix one universal layout.
- `.deck` (`cards-80`) format: 80-column fixed-width lines joined by LF, with a trailing LF;
  CRLF is accepted on import, short lines pad with spaces. **Not verified:** this is the room's
  plain-text interchange format, not a IBM card format. `dmk` lists `cards-80` as a
  `source_deck` format in `docs/SPEC-V2.md` section 9; the exact line ending and padding rules
  here are this cut's choice. Import rejects an invalid line by default rather than silently
  dropping it; `dryRun` (collect diagnostics) and `skipInvalid` (explicitly drop bad lines) are
  **not verified** room options, not hardware behaviour.
- Index validation and single-character key presses: **not verified** room rules. `delete`
  and `restore` reject negative, fractional and out-of-range indexes instead of letting
  `splice()` wrap or clamp them; snapshot imports likewise reject an out-of-range `selected`,
  and `createCard` validates every supplied punch column before copying it. `typeChar` and
  `dup` reject anything but a one-character key press before any other branch, so a full
  column cannot bypass the rule; DUP over an already-punched column spoils the card and
  never silently clears the holes.
- Blank lines in a `.deck` are skipped as cards but still occupy their source line number,
  so diagnostics and card ids refer to the original text. **Not verified** room rule.
- JavaScript tests run under CI through `tests/test_web_punch.py`, which invokes
  `node --test` with explicit file paths. **Not verified** room convention; CI cannot
  discover `.mjs` tests with `unittest` alone.
- Keypunch lifecycle: typing advances one column and stops at column 80; overpunching an
  already-punched column or backing up spoils the card; SKIP moves without punching; DUP copies
  the next column from the preceding card; RELEASE commits the card. Read: IBM 29 manual,
  "Skipping", "Duplication", "Error Correction-Normal", "Spacing Over Columns" and "Keyboard
  Locking" sections. The scrap hopper, `dirty` flag, card ids, sequence strings and the
  `createdAtSeq` counter are **not verified** room abstractions: the machine has a chip box
  for spoiled cards, but no such in-memory record.
- Statistics (`cardsInDeck`, `totalPunched`, `totalDisposed`, `scrapCount`) and JSON snapshots:
  **not verified**, room-chosen bookkeeping for the view and tests.
- FORTRAN IV fixed-form fields: column 1 `C` or `*` comment, columns 1-5 optional 1..99999
  statement label, column 6 continuation (non-blank, non-zero), columns 7-72 statement,
  columns 73-80 sequence/identification ignored by the compiler. **Not verified** from a
  fetched copy of a period manual: the field positions are the conventional FORTRAN IV
  layout; this clean-room cut implements the common forms (comment, blank, label,
  continuation, statement, sequence) and diagnoses the rest.
- Language subset (PROGRAM/STOP/END, INTEGER/REAL/LOGICAL, DIMENSION, DO, arithmetic and
  logical IF, GOTO, intrinsics MOD/ABS/IABS/SQRT/FLOAT/IFIX/INT/SIN/COS/EXP/LOG/MIN0/MAX0,
  formatted READ/WRITE/PRINT/FORMAT): **not verified** as a historical compiler. This is an
  original interpreter of a documented subset of FORTRAN 66 semantics, written from the
  published language description, with no code or text copied from a prior implementation.
  Implicit I-N integer and A-H/O-Z real typing, integer division truncation and the
  precedence of `**` over unary sign follow that description.
- FORMAT descriptors `nH...`, `'...'`, Iw, Fw.d, Ew.d, Aw, wX, `/`, repeat counts and
  nested groups: **not verified** room subset. Hollerith constants are read as exact
  character counts, including leading blanks, as in the period languages.
- ASA / IBM 1403 first-character carriage control: blank advance one line, `0` two lines,
  `1` top of next page, `+` overprint without advancing: **not verified** from a fetched
  manual; this is the well-known ASA/IBM convention implemented from general knowledge.
  Line width 132 columns and a configurable 60 lines per page are **not verified** room
  choices matching the usual 1403 chain-printer paper width.
- Job framing `//JOB`, `//EXEC`, `$DATA` or `//SYSIN DD *`, `/*`, return codes `RC=0000` and
  `RC=0008`, and the fanfold header/trailer banner: **not verified** room convention, an
  original simplification of OS/360 batch JCL rather than a JCL implementation. Diagnostics
  carry card index/number/column and never leak JavaScript stack traces; `maxSteps`
  (200000) and `maxOutputLines` (5000) are **not verified** room safety limits that stop
  runaway decks without hanging a browser.
- Five sample decks (`HELLO`, `FIBONACCI`, `FIZZBUZZ`, `TEMPCONV`, `PAYROLL`) are original
  clean-room programs and data. Their golden printouts in `tests/fixtures/punch/` are
  generated by the batch core and compared byte for byte in `tests/js/punch/batch.test.mjs`.
  **Not verified** as historical programs; they exercise this subset only.

## Visual 5081 renderer and console layout (CARD-ROOM:3)

No UI layout figure is copied from a cited illustration; the room's card and console are original drawings.
The physical facts below are already cited above; the rest are this cut's own choices.

- 80 columns x 12 rows, upper-left corner cut, printed interpreted line, column numbers in the card's own
  rows and rectangular punch holes: physical facts cited above (Jones row chart, IBM 29 manual figure 1).
- SVG viewBox 960 x 258, insets of 28 units, grid top 66 and bottom 204, corner cut 26 units,
  hole size about 46 percent of a cell: **not verified**, this room's geometry, chosen to keep 80 columns
  legible on a laptop and a phone; tested in `tests/js/punch/cardrender.test.mjs`.
- Cream stock `#f4e6c5`, warm steel/beige console, orange pointer and SPOILED stamp: **not verified**,
  original palette and typography using only system monospace fonts and CSS.
- IBM 029 action names FEED, REL, REG, DUP, SKIP, BACKSPACE, NEW CARD: read from the IBM 29 manual's
  keyboard/operation sections described above ("Skipping", "Duplication", "Error Correction-Normal").
  REG is used here as carriage-return-to-column-1; the exact modern label is **not verified**.
- Source editor ruler `1-5 LABEL | 6 CONT | 7-72 STATEMENT | 73-80 SEQ`: the fixed-form field positions
  cited above; the glyphs `L`, `|`, `S` are **not verified** room notation. The eight digits in columns 73-80 are
  position markers across the sequence field, not the five-digit sequence numbers the deck emits (`00001` in
  `carddeck.js`); the ruler marks field coverage, not values.
- 44 px minimum button hit targets and reduced-motion transition off: **not verified** accessibility
  choices following current web practice, not period hardware.

## 132-column green-bar fanfold line printer (CARD-ROOM:4)

No figure below is copied from a period manual; the physical width and carriage-control
convention are already cited above. Everything else is this room's own choice.

- 132 columns of 6 px monospace ink across an 848 px canvas (132 * 6 + 2 * 28), with 18 px tractor-feed
  margins and 10 px of white paper between the margin and the first ink column: **not verified** room
  geometry, chosen so the full line is legible on a laptop and a phone. Tested in
  `tests/js/punch/fanfold.test.mjs`.
- Three lines to a green-bar band, alternating pale green and white, one tractor hole pair per line,
  and a two-pixel perforation line above each form-feed sheet: **not verified**, an original drawing of
  the continuous-form look; tested in the same file.
- 600 printed lines per minute at 1x (one line every 100 ms; 10 lines/second), 3x divides that slot by
  three, and instant drains the queue without a tick: **not verified** room-chosen pacing, not a cited
  hardware rating. The chain-printer rate is recorded here so the number is visible to readers.
- Landscape US Letter 792 x 612 pt, 9 pt Courier, 5.4 pt per cell (132 columns = 712.8 pt, centred in
  39.6 pt side margins), 11 pt line pitch: **not verified** room-chosen PDF layout. No font or image is
  embedded; the PDF uses the standard `/Courier` font and ASCII-only text; tested for byte-exact xref
  offsets in `tests/js/punch/pdf.test.mjs`.
- Step debugger: one FORTRAN statement per Step, live variable inspector and highlighted source card,
  RC=0000 / RC=0008: **not verified** room UI convention built on the clean-room FORTRAN interpreter.
- Card-reader feed lamp, wheel/drag scrollback that snaps to the print line on new output, and the three
  client-side tear-off downloads are **not verified** original UI choices; reduced motion is honoured.
