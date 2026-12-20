// Tests for the DOM-free IBM 029 Hollerith code table (web/punch/hollerith.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  CARD_COLUMNS,
  CARD_ROWS,
  IBM029_CODES,
  encodeChar,
  decodePunches,
  encodeCard,
  decodeCard,
  formatPunchMask,
  IBM029_CHARACTERS,
} from '../../../web/punch/hollerith.js';

test('the card is 80 columns and 12 rows in physical order', () => {
  assert.equal(CARD_COLUMNS, 80);
  assert.deepEqual(CARD_ROWS, [12, 11, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
});

test('the table has the 64 IBM 029 characters and no duplicate punch codes', () => {
  assert.equal(IBM029_CHARACTERS.length, 64);
  assert.equal(Object.keys(IBM029_CODES).length, 64);
  assert.ok(Object.isFrozen(IBM029_CODES));
  const seen = new Map();
  for (const ch of IBM029_CHARACTERS) {
    const rows = IBM029_CODES[ch];
    assert.ok(Array.isArray(rows), ch);
    if (ch !== ' ') assert.ok(rows.length > 0, ch);
    const key = rows.join('-');
    assert.ok(!seen.has(key), `duplicate punch ${key}: ${seen.get(key)} and ${ch}`);
    seen.set(key, ch);
    assert.deepEqual(decodePunches(rows), ch);
  }
});

test('letter, digit and special punches match the published table', () => {
  assert.deepEqual(IBM029_CODES['A'], [12, 1]);
  assert.deepEqual(IBM029_CODES['I'], [12, 9]);
  assert.deepEqual(IBM029_CODES['J'], [11, 1]);
  assert.deepEqual(IBM029_CODES['R'], [11, 9]);
  assert.deepEqual(IBM029_CODES['S'], [0, 2]);
  assert.deepEqual(IBM029_CODES['Z'], [0, 9]);
  assert.deepEqual(IBM029_CODES['0'], [0]);
  assert.deepEqual(IBM029_CODES['9'], [9]);
  assert.deepEqual(IBM029_CODES[' '], []);
  assert.deepEqual(IBM029_CODES['&'], [12]);
  assert.deepEqual(IBM029_CODES['-'], [11]);
  assert.deepEqual(IBM029_CODES['/'], [0, 1]);
  assert.deepEqual(IBM029_CODES['.'], [12, 8, 3]);
  assert.deepEqual(IBM029_CODES[','], [0, 8, 3]);
  assert.deepEqual(IBM029_CODES['#'], [8, 3]);
  assert.deepEqual(IBM029_CODES['@'], [8, 4]);
  assert.deepEqual(IBM029_CODES['='], [8, 6]);
  assert.deepEqual(IBM029_CODES['"'], [8, 7]);
  assert.deepEqual(IBM029_CODES['|'], [12, 8, 7]);
  assert.deepEqual(IBM029_CODES['?'], [0, 8, 7]);
  assert.deepEqual(IBM029_CODES['['], [12, 8, 2]);
  assert.deepEqual(IBM029_CODES[']'], [11, 8, 7]);
  assert.deepEqual(IBM029_CODES['\\'], [0, 8, 1]); // room extension, not a real 029 key
});

test('every supported character round-trips through a full 80-column card', () => {
  for (const ch of IBM029_CHARACTERS) {
    const text = ch.repeat(CARD_COLUMNS);
    const encoded = encodeCard(text);
    assert.equal(encoded.length, CARD_COLUMNS, ch);
    assert.equal(decodeCard(encoded), text, ch);
    assert.equal(decodeCard(encodeCard(ch)), ch.padEnd(CARD_COLUMNS, ' '), ch);
  }
});

test('a mixed line round-trips uppercased and padded to 80 columns', () => {
  const line = 'HELLO, WORLD. 12345 $%!?';
  assert.equal(decodeCard(encodeCard(line)), line.padEnd(CARD_COLUMNS, ' '));
});

test('lowercase folds to uppercase unless strict mode rejects it', () => {
  assert.equal(encodeChar('a').join('-'), encodeChar('A').join('-'));
  assert.equal(decodeCard(encodeCard('ab cd')), 'AB CD'.padEnd(80, ' '));
  assert.throws(() => encodeChar('a', { strict: true }), /unsupported|lowercase/i);
  assert.throws(() => encodeCard('hello', { strict: true }), /unsupported|lowercase/i);
});

test('unsupported characters are rejected with a position', () => {
  assert.throws(() => encodeChar('~'), /unsupported/i);
  assert.throws(() => encodeChar('{'), /unsupported/i);
  assert.throws(() => encodeChar('\n'), /unsupported/i);
  assert.throws(() => encodeCard('AB\x00C'), /column 3/i);
  assert.throws(() => encodeCard('A'.repeat(81)), /80|length/i);
});

test('decodePunches rejects invalid, duplicate and unknown rows', () => {
  assert.throws(() => decodePunches([13, 1]), /row|invalid/i);
  assert.throws(() => decodePunches([10, 1]), /row|invalid/i);
  assert.throws(() => decodePunches([12, 12, 1]), /duplicate|invalid/i);
  assert.throws(() => decodePunches([12, 8, 8, 2]), /duplicate|invalid/i);
  assert.throws(() => decodePunches([12, 3, 4]), /unknown|invalid/i);
  assert.equal(decodePunches([]), ' ');
});

test('decodeCard validates column count', () => {
  assert.throws(() => decodeCard([]), /80|length/i);
  assert.throws(() => decodeCard(Array.from({ length: 79 }, () => [])), /80|length/i);
});

test('formatPunchMask draws row gutter and 80 columns', () => {
  const mask = formatPunchMask(encodeCard('A'));
  const lines = mask.split('\n');
  assert.equal(lines.length, 12);
  assert.deepEqual(lines.map((line) => line.length), Array(12).fill(2 + 80));
  assert.ok(lines[0].startsWith('12'));
  assert.ok(lines[11].startsWith(' 9'));
  assert.equal(lines[0][2], 'O');
  assert.equal(lines[3][2], 'O');
  assert.equal(mask.match(/O/g).length, 2);
});
