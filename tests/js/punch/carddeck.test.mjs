// Tests for the keypunch card lifecycle and .deck I/O (web/punch/carddeck.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  createDeck,
  createCard,
  exportDeckText,
  parseDeckText,
  exportDeckJson,
  importDeckJson,
  CARD_COLUMNS,
} from '../../../web/punch/carddeck.js';
import { IBM029_CHARACTERS } from '../../../web/punch/hollerith.js';

test('a new card has 80 empty columns, a corner cut and a sequence', () => {
  const card = createCard({ id: 1, text: 'HELLO', sequence: '00010', createdAtSeq: 1 });
  assert.equal(card.text.length, CARD_COLUMNS);
  assert.equal(card.text.slice(0, 5), 'HELLO');
  assert.equal(card.punches.length, CARD_COLUMNS);
  assert.equal(card.cornerCut, 'upper-left');
  assert.equal(card.dirty, false);
  assert.equal(card.sequence, '00010');
  assert.equal(card.createdAtSeq, 1);
});

test('typing advances the column, stops at column 80 and marks overpunches dirty', () => {
  const deck = createDeck();
  deck.feed();
  assert.equal(deck.state().column, 0);
  assert.equal(deck.state().columnOneBased, 1);
  deck.typeChar('A');
  deck.typeChar('1');
  assert.equal(deck.state().column, 2);
  assert.equal(deck.state().columnOneBased, 3);
  assert.equal(deck.current().text.slice(0, 2), 'A1');
  assert.equal(deck.current().dirty, false);
  deck.typeChar('B');
  assert.equal(deck.current().dirty, false);
  assert.equal(deck.current().text.slice(0, 3), 'A1B');
  // Typing back over a punched column spoils the card, as a real punch does.
  deck.skip(1);
  deck.typeChar('X');
  assert.equal(deck.current().dirty, true);
  assert.equal(deck.current().text[1], 'X');
  deck.skip(79);
  deck.typeChar('Z');
  assert.equal(deck.state().column, 79);
  assert.equal(deck.current().text[79], 'Z');
  assert.equal(deck.state().columnOneBased, 80);
  deck.typeChar('Q');
  assert.equal(deck.state().column, 79);
  assert.equal(deck.current().text[79], 'Z');
});

test('backspace moves left and marks an already-punched column dirty', () => {
  const deck = createDeck();
  deck.feed();
  deck.typeChar('A');
  deck.typeChar('B');
  assert.equal(deck.state().column, 2);
  deck.backspace();
  assert.equal(deck.state().column, 1);
  assert.equal(deck.current().dirty, true);
  assert.equal(deck.current().text.slice(0, 2), 'AB');
  deck.backspace();
  assert.equal(deck.state().column, 0);
});

test('release commits a clean card and scraps a dirty one, then punches a clean copy', () => {
  const deck = createDeck();
  deck.feed();
  deck.typeChar('A');
  deck.release();
  assert.equal(deck.stats().cardsInDeck, 1);
  assert.equal(deck.stats().scrapCount, 0);
  assert.equal(deck.stats().totalPunched, 2); // A has two holes (12-1)
  deck.feed();
  deck.typeChar('B');
  deck.typeChar('C');
  deck.backspace(); // spoiled: a real card cannot be un-punched
  deck.release({ replace: true });
  assert.equal(deck.stats().cardsInDeck, 2);
  assert.equal(deck.stats().totalDisposed, 1);
  assert.equal(deck.stats().scrapCount, 1);
  assert.equal(deck.deckCards()[1].text[0], 'B');
  assert.equal(deck.deckCards()[1].dirty, false);
  const spoiled = deck.scrapCards()[0];
  assert.equal(spoiled.text[0], 'B');
  assert.equal(spoiled.dirty, true);
});

test('release can keep a dirty card explicitly', () => {
  const deck = createDeck();
  deck.feed();
  deck.typeChar('A');
  deck.backspace();
  deck.release({ keep: true });
  assert.equal(deck.stats().cardsInDeck, 1);
  assert.equal(deck.stats().scrapCount, 0);
  assert.equal(deck.deckCards()[0].dirty, true);
});

test('DUP copies the next column from the previous card and advances', () => {
  const deck = createDeck();
  deck.feed();
  deck.typeChar('H');
  deck.typeChar('I');
  deck.release();
  deck.feed();
  deck.dup();
  deck.dup();
  assert.equal(deck.current().text.slice(0, 2), 'HI');
  assert.equal(deck.state().column, 2);
  assert.equal(deck.current().dirty, false);
  deck.skip(7);
  deck.dup();
  assert.equal(deck.state().column, 8);
  assert.equal(deck.current().text[7], ' ');
});

test('SKIP moves to a column without punching', () => {
  const deck = createDeck();
  deck.feed();
  deck.skip(5);
  assert.equal(deck.state().column, 5);
  assert.equal(deck.current().text.slice(0, 5), '     ');
  deck.typeChar('X');
  assert.equal(deck.current().text[5], 'X');
  deck.skip();
  assert.equal(deck.state().column, 79);
  assert.throws(() => deck.skip(80), /column/i);
});

test('newCard discards the in-progress card without committing it', () => {
  const deck = createDeck();
  deck.feed();
  deck.typeChar('A');
  deck.newCard();
  assert.equal(deck.current().text.trim(), '');
  assert.equal(deck.stats().cardsInDeck, 0);
  assert.equal(deck.state().column, 0);
});

test('deck operations insert, replace, reorder, delete, select and restore', () => {
  const deck = createDeck();
  deck.insert(createCard({ id: 1, text: 'ONE', sequence: '00010' }));
  deck.insert(createCard({ id: 2, text: 'TWO', sequence: '00020' }));
  deck.insert(createCard({ id: 3, text: 'THREE', sequence: '00030' }));
  assert.deepEqual(deck.deckCards().map((c) => c.sequence), ['00010', '00020', '00030']);
  deck.select(1);
  assert.equal(deck.state().selected, 1);
  deck.replace(createCard({ id: 4, text: 'FOUR', sequence: '00040' }));
  assert.deepEqual(deck.deckCards().map((c) => c.sequence), ['00010', '00040', '00030']);
  deck.reorder(2, 0);
  assert.deepEqual(deck.deckCards().map((c) => c.sequence), ['00030', '00010', '00040']);
  const removed = deck.delete(1);
  assert.equal(removed.sequence, '00010');
  assert.equal(deck.stats().cardsInDeck, 2);
  assert.equal(deck.stats().totalDisposed, 1);
  deck.restore(removed);
  assert.equal(deck.stats().cardsInDeck, 3);
  assert.equal(deck.stats().totalDisposed, 0);
  assert.throws(() => deck.select(9), /card/i);
  assert.throws(() => deck.reorder(0, 5), /card/i);
});

test('exportDeckText writes 80-column lines with a trailing LF', () => {
  const cards = [createCard({ id: 1, text: 'HELLO' }), createCard({ id: 2, text: 'WORLD' })];
  const text = exportDeckText(cards);
  assert.equal(text, `HELLO${' '.repeat(75)}\nWORLD${' '.repeat(75)}\n`);
  assert.ok(text.endsWith('\n'));
  assert.ok(text.split('\n').slice(0, -1).every((line) => line.length === 80));
  assert.equal(exportDeckText([]), '');
});

test('exportDeckText reports structured diagnostics for long lines and bad chars', () => {
  const cards = [{ id: 1, text: 'AB~' }];
  assert.throws(() => exportDeckText(cards), (err) => {
    assert.equal(err.diagnostics.length, 1);
    assert.deepEqual(
      { line: err.diagnostics[0].line, column: err.diagnostics[0].column, char: err.diagnostics[0].char },
      { line: 1, column: 3, char: '~' },
    );
    assert.match(err.diagnostics[0].message, /unsupported/i);
    return true;
  });
  const long = { id: 2, text: 'X'.repeat(81) };
  assert.throws(() => exportDeckText([long]), (err) => {
    assert.match(err.diagnostics[0].message, /80/i);
    assert.equal(err.diagnostics[0].line, 1);
    return true;
  });
});

test('parseDeckText accepts LF and CRLF, pads short lines and round-trips', () => {
  const cards = [createCard({ id: 1, text: 'HELLO' }), createCard({ id: 2, text: IBM029_CHARACTERS.slice(0, 40).join('') })];
  const text = exportDeckText(cards);
  const parsed = parseDeckText(text);
  assert.equal(parsed.length, 2);
  assert.deepEqual(parsed.map((c) => c.text), cards.map((c) => c.text));
  const crlf = text.replaceAll('\n', '\r\n');
  assert.deepEqual(parseDeckText(crlf).map((c) => c.text), cards.map((c) => c.text));
  assert.deepEqual(parseDeckText('AB\n').map((c) => c.text), ['AB'.padEnd(80, ' ')]);
  assert.deepEqual(parseDeckText(''), []);
  assert.deepEqual(parseDeckText('\n'), []);
});

test('parseDeckText reports structured line/column diagnostics and rejects invalid decks', () => {
  const bad = parseDeckText('AB\x00C\n', { dryRun: true });
  assert.equal(bad.diagnostics.length, 1);
  assert.deepEqual(
    {
      code: bad.diagnostics[0].code,
      line: bad.diagnostics[0].line,
      column: bad.diagnostics[0].column,
      char: bad.diagnostics[0].char,
    },
    { code: 'unsupported-char', line: 1, column: 3, char: '\x00' },
  );
  // The safe default mirrors exportDeckText: never drop a bad line silently.
  assert.throws(() => parseDeckText('A~Z\n'), (err) => {
    assert.match(err.message, /line 1/i);
    assert.equal(err.diagnostics[0].code, 'unsupported-char');
    assert.equal(err.diagnostics[0].column, 2);
    return true;
  });
  assert.throws(() => parseDeckText('AB~C\n', { truncate: true }), /unsupported|line 1/i);
  assert.throws(() => parseDeckText('X'.repeat(81)), (err) => {
    assert.equal(err.diagnostics[0].code, 'line-too-long');
    assert.match(err.message, /81|80|column/i);
    return true;
  });
  assert.equal(parseDeckText('X'.repeat(81), { truncate: true })[0].text, 'X'.repeat(80));
  assert.equal(parseDeckText('ab\n')[0].text[0], 'A');
  assert.equal(parseDeckText('ab\n', { strict: true, dryRun: true }).diagnostics.length, 2);
  // Explicit opt-in still allows a caller to skip bad lines.
  assert.deepEqual(parseDeckText('GOOD\nA~Z\n', { skipInvalid: true }).map((c) => c.text[0]), ['G']);
});

test('deck indexes are validated before splice: delete rejects negative and fractional indexes', () => {
  const deck = createDeck();
  deck.insert(createCard({ id: 1, text: 'A' }));
  deck.insert(createCard({ id: 2, text: 'B' }));
  deck.insert(createCard({ id: 3, text: 'C' }));
  assert.throws(() => deck.delete(-1), /no card at index -1/);
  assert.throws(() => deck.delete(1.5), /no card at index 1.5/);
  assert.deepEqual(deck.deckCards().map((c) => c.text[0]), ['A', 'B', 'C']);
  assert.equal(deck.delete(2).text[0], 'C');
  assert.deepEqual(deck.deckCards().map((c) => c.text[0]), ['A', 'B']);
});

test('restore rejects negative, fractional and out-of-range insertion slots', () => {
  const deck = createDeck();
  deck.insert(createCard({ id: 1, text: 'A' }));
  const card = createCard({ id: 9, text: 'B' });
  assert.throws(() => deck.restore(card, -1), /no card slot/);
  assert.throws(() => deck.restore(card, 1.5), /no card slot/);
  assert.throws(() => deck.restore(card, 50), /no card slot/);
  assert.deepEqual(deck.deckCards().map((c) => c.text[0]), ['A']);
  assert.equal(deck.restore(card, 1).text[0], 'B');
  assert.deepEqual(deck.deckCards().map((c) => c.text[0]), ['A', 'B']);
});

test('createCard rejects a partial punch array instead of ignoring it', () => {
  assert.throws(() => createCard({ id: 1, text: 'A', punches: [[12, 1]] }), /80 columns/);
  assert.equal(createCard({ id: 1, text: 'A' }).text[0], 'A');
});

test('typeChar and dup punch exactly one character per key depression', () => {
  const deck = createDeck();
  deck.feed();
  assert.throws(() => deck.typeChar('AB'), /one character/);
  assert.throws(() => deck.typeChar(''), /one character/);
  assert.equal(deck.state().column, 0);
  assert.equal(deck.current().text.trim(), '');
  deck.typeChar('A');
  assert.equal(deck.state().column, 1);
  assert.throws(() => deck.typeChar(7), /one character/);
  assert.equal(deck.current().text[0], 'A');
});

test('JSON snapshot round-trips cards, scrap and sequence counters', () => {
  const deck = createDeck();
  deck.feed();
  deck.typeChar('A');
  deck.typeChar('B');
  deck.backspace();
  deck.release({ replace: true });
  deck.feed();
  deck.typeChar('C');
  deck.release();
  const json = exportDeckJson(deck);
  const restored = importDeckJson(json);
  assert.equal(restored.stats().cardsInDeck, 2);
  assert.equal(restored.stats().scrapCount, 1);
  assert.equal(restored.stats().totalDisposed, 1);
  assert.deepEqual(restored.deckCards().map((c) => c.text.slice(0, 3)), ['AB ', 'C  ']);
  assert.equal(restored.state().seq, deck.state().seq);
  assert.throws(() => importDeckJson('{'), /JSON/i);
  assert.throws(() => importDeckJson(JSON.stringify({ cards: [], scrap: [], seq: 0, version: 99 })), /version|schema/i);
});
