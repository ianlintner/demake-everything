// IBM 029 / Hollerith card code table. DOM-free and clockless.
//
// Rows are listed in physical order from the top of the card: the two zone
// rows 12 and 11, the row that is both digit zero and zone zero, then digit
// rows 1 to 9. A column with no holes is a space. See SOURCES.md for the
// provenance of every figure and for the exact 64-character set.

export const CARD_COLUMNS = 80;
export const CARD_ROWS = Object.freeze([12, 11, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);

// The 64 graphics of the common IBM 029 "EL" arrangement, transcribed from
// the published row chart. The source prints two non-ASCII graphics (cent
// sign at 12-8-2 and logical NOT at 11-8-7); EBCDIC's usual graphic aliases
// `[` and `]` are used here so every character is plain ASCII text.
// Order: space, &, -, digits, A-Z, /, then the two-punch specials.
const CODE_ENTRIES = [
  [' ', []],
  ['&', [12]],
  ['-', [11]],
  ...'0123456789'.split('').map((ch) => [ch, [Number(ch)]]),
  ...'ABCDEFGHI'.split('').map((ch, i) => [ch, [12, i + 1]]),
  ...'JKLMNOPQR'.split('').map((ch, i) => [ch, [11, i + 1]]),
  ...'STUVWXYZ'.split('').map((ch, i) => [ch, [0, i + 2]]),
  ['/', [0, 1]],
  ['[', [12, 8, 2]],
  ['.', [12, 8, 3]],
  ['<', [12, 8, 4]],
  ['(', [12, 8, 5]],
  ['+', [12, 8, 6]],
  ['|', [12, 8, 7]],
  ['!', [11, 8, 2]],
  ['$', [11, 8, 3]],
  ['*', [11, 8, 4]],
  [')', [11, 8, 5]],
  [';', [11, 8, 6]],
  [']', [11, 8, 7]],
  [',', [0, 8, 3]],
  ['%', [0, 8, 4]],
  ['_', [0, 8, 5]],
  ['>', [0, 8, 6]],
  ['?', [0, 8, 7]],
  ['\\', [0, 8, 1]], // room extension: no 029 key; see SOURCES.md (not verified)
  [':', [8, 2]],
  ['#', [8, 3]],
  ['@', [8, 4]],
  ["'", [8, 5]],
  ['=', [8, 6]],
  ['"', [8, 7]],
];

export const IBM029_CODES = Object.freeze(
  Object.fromEntries(CODE_ENTRIES.map(([ch, rows]) => [ch, Object.freeze([...rows])])),
);

export const IBM029_CHARACTERS = Object.freeze(CODE_ENTRIES.map(([ch]) => ch));

const byPattern = Object.freeze(
  Object.fromEntries(
    CODE_ENTRIES.map(([ch, rows]) => [CARD_ROWS.filter((r) => rows.includes(r)).map((r) => (r === 0 ? '0' : String(r))).join('-'), ch]),
  ),
);

const validRow = (row) => Number.isInteger(row) && CARD_ROWS.includes(row);

function punchKey(rows) {
  if (!Array.isArray(rows)) throw new TypeError('punches must be an array of row numbers');
  if (new Set(rows).size !== rows.length) throw new Error(`invalid punches: duplicate row in ${rows.join('-')}`);
  for (const row of rows) if (!validRow(row)) throw new Error(`invalid punches: row ${row}`);
  // Row order in a caller-supplied array is irrelevant; physical order is.
  return CARD_ROWS.filter((r) => rows.includes(r)).map((r) => (r === 0 ? '0' : String(r))).join('-');
}

/** Punch rows for one character. Lowercase folds unless `strict` is set. */
export function encodeChar(ch, options = {}) {
  if (typeof ch !== 'string' || ch.length !== 1) throw new TypeError('encodeChar expects one character');
  let key = ch;
  if (/^[a-z]$/.test(key)) {
    if (options.strict) throw new Error(`unsupported character in strict mode: ${key} (lowercase)`);
    key = key.toUpperCase();
  }
  if (!Object.prototype.hasOwnProperty.call(IBM029_CODES, key)) throw new Error(`unsupported IBM 029 character: ${key}`);
  return [...IBM029_CODES[key]];
}

/** Character for an array of punched rows. An empty column reads as space. */
export function decodePunches(rows) {
  const key = punchKey(rows);
  if (key === '') return ' ';
  if (!Object.prototype.hasOwnProperty.call(byPattern, key)) throw new Error(`invalid punches: no IBM 029 character for ${key}`);
  return byPattern[key];
}

/** Punch an 80-column line. Lowercase folds unless `strict` is set. */
export function encodeCard(text, options = {}) {
  if (typeof text !== 'string') throw new TypeError('encodeCard expects a string');
  if (text.length > CARD_COLUMNS) throw new Error(`line is ${text.length} columns; the card holds ${CARD_COLUMNS}`);
  const columns = [];
  for (let i = 0; i < text.length; i += 1) {
    try {
      columns.push(encodeChar(text[i], options));
    } catch (err) {
      throw new Error(`${err.message} (column ${i + 1})`);
    }
  }
  while (columns.length < CARD_COLUMNS) columns.push([]);
  return columns.map((rows) => [...rows]);
}

/** Read an array of 80 punch arrays back into an 80-character line. */
export function decodeCard(columns) {
  if (!Array.isArray(columns) || columns.length !== CARD_COLUMNS) {
    throw new Error(`a card needs ${CARD_COLUMNS} columns, got ${Array.isArray(columns) ? columns.length : typeof columns}`);
  }
  return columns.map((rows, i) => {
    try {
      return decodePunches(rows);
    } catch (err) {
      throw new Error(`${err.message} (column ${i + 1})`);
    }
  }).join('');
}

/** Plain-text punch diagram: one 12-character row gutter, then 80 cells. */
export function formatPunchMask(rowsByColumn) {
  if (!Array.isArray(rowsByColumn) || rowsByColumn.length !== CARD_COLUMNS) {
    throw new Error(`a card needs ${CARD_COLUMNS} columns`);
  }
  const label = (row) => (row === 12 || row === 11 ? String(row) : String(row).padStart(2, ' '));
  return CARD_ROWS.map((row) =>
    label(row) + rowsByColumn.map((punches) => (validRow(row) && punches.includes(row) ? 'O' : '.')).join(''),
  ).join('\n');
}
