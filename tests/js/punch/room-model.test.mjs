// Tests for the DOM-free punch room model (web/punch/room-model.js).
// These cases pin the behaviour the page's action bar, editor and hopper rely on.
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  createRoomModel, deckFromText, formatDiagnostics, formatPrinterPreview,
} from '../../../web/punch/room-model.js';
import { createDeck, parseDeckText } from '../../../web/punch/carddeck.js';
import { sampleDeckText } from '../../../web/punch/samples.js';

test('deckFromText keeps ids and sequences unique after a blank source line', () => {
  // parseDeckText numbers cards by source line, so ids can be 1, 3, ...
  const parsed = parseDeckText('HELLO\n\nWORLD\n');
  assert.deepEqual(parsed.map((c) => c.id), [1, 3]);
  const deck = deckFromText('HELLO\n\nWORLD\n');
  assert.deepEqual(deck.deckCards().map((c) => c.id), [1, 2]);
  assert.deepEqual(deck.deckCards().map((c) => c.sequence), ['00001', '00002']);
  // A fresh card fed after the load cannot collide with a parsed card id.
  deck.feed();
  const fed = deck.current();
  assert.equal(fed.id, 3);
  assert.equal(deck.state().nextId, 4);
  deck.release();
  assert.deepEqual(deck.deckCards().map((c) => c.id), [1, 2, 3]);
  assert.equal(new Set(deck.deckCards().map((c) => c.id)).size, 3);
});

test('loadText replaces the deck without dropping a good in-progress card', () => {
  const model = createRoomModel();
  model.pressKey('A');
  assert.equal(model.state().hasCard, true);
  const saved = model.state().activeCard.text.trim();
  assert.equal(saved, 'A');
  assert.equal(model.loadText(sampleDeckText('HELLO'), 'HELLO'), true);
  assert.equal(model.state().hasCard, true);
  assert.equal(model.state().activeCard.text.trim(), 'A');
  assert.ok(model.state().cards.length >= 3);
  assert.equal(model.state().message, `Loaded HELLO: ${model.state().cards.length} cards.`);
  // A later load keeps working through the same model (no stale closure).
  assert.equal(model.loadText(sampleDeckText('FIBONACCI'), 'FIBONACCI'), true);
  assert.match(model.state().message, /Loaded FIBONACCI/);
});

test('a spoiled card in the punch is put in the scrap hopper before a load', () => {
  const model = createRoomModel();
  model.pressKey('A');
  model.action('backspace');
  assert.equal(model.state().activeCard.dirty, true);
  model.loadText(sampleDeckText('HELLO'), 'HELLO');
  assert.equal(model.state().stats.totalDisposed, 1);
  assert.equal(model.state().hasCard, false);
});

test('FEED and NEW CARD release the current card instead of silently losing it', () => {
  for (const name of ['feed', 'new-card']) {
    const model = createRoomModel();
    model.pressKey('A');
    model.pressKey('B');
    model.action(name);
    assert.equal(model.state().hasCard, true, name);
    assert.equal(model.state().activeCard.text.trim(), '', name);
    assert.equal(model.state().cards.length, 1, name);
    assert.equal(model.state().cards[0].text.trim(), 'AB', name);
    assert.equal(model.state().stats.totalDisposed, 0, name);
  }
  // A spoiled card still goes to the scrap bin on NEW CARD.
  const spoiled = createRoomModel();
  spoiled.pressKey('A');
  spoiled.action('backspace');
  spoiled.action('new-card');
  assert.equal(spoiled.state().stats.totalDisposed, 1);
  // A spoiled card is recycled, and carddeck's clean replacement stays in
  // the hopper with its (unchanged) holes rather than being lost.
  assert.equal(spoiled.state().cards.length, 1);
});

test('REG is an idempotent carriage registration, not a re-punch at column 1', () => {
  const model = createRoomModel();
  model.pressKey('A');
  model.pressKey('B');
  const before = model.state().activeCard;
  model.action('reg');
  assert.deepEqual(model.state().activeCard.punches, before.punches);
  assert.equal(model.state().activeCard.dirty, false);
  assert.equal(model.state().message, 'Carriage registered to column 1.');
  // Typing continues from the current column; column 1 is not overwritten.
  model.pressKey('C');
  assert.equal(model.state().activeCard.text.slice(0, 3), 'ABC');
  assert.equal(model.state().activeCard.dirty, false);
  // REG with no card feeds one rather than throwing.
  const empty = createRoomModel();
  assert.doesNotThrow(() => empty.action('reg'));
  assert.equal(empty.state().hasCard, true);
});

test('DUP and SKIP feed a card when needed and never throw to the caller', () => {
  const model = createRoomModel();
  assert.equal(model.action('dup'), false); // no previous card to copy
  // An empty deck has no previous card to duplicate, so this is reported.
  assert.match(model.state().message, /no previous card/i);
  assert.equal(model.state().hasCard, true); // the fed card is kept
  const skipper = createRoomModel();
  skipper.action('skip');
  assert.equal(skipper.state().hasCard, true);
  assert.equal(skipper.state().columnOneBased, 80);
});

test('editorChanged re-punches the deck with collision-free ids and keeps the active card', () => {
  const model = createRoomModel();
  model.pressKey('A');
  const active = model.state().activeCard.text;
  model.setEditorText('HELLO\n\nWORLD\n');
  assert.equal(model.editorChanged(), true);
  assert.deepEqual(model.state().cards.map((c) => c.id), [1, 2]);
  assert.equal(model.state().activeCard.text, active);
  assert.equal(model.state().message, 'Re-punched 2 card(s) from the editor.');
  // Bad editor input is reported without discarding the deck.
  const before = model.state().cards.length;
  model.setEditorText('X'.repeat(81));
  assert.equal(model.editorChanged(), false);
  assert.equal(model.state().cards.length, before);
  assert.match(model.state().message, /Line 1, column 81/);
});

test('submit reports export and job failures in the message area', () => {
  const model = createRoomModel();
  model.submit();
  assert.match(model.state().message, /nothing to submit/i);
  model.loadText(sampleDeckText('HELLO'), 'HELLO');
  model.submit();
  assert.match(model.state().diagnostics, /No diagnostics|DIAGNOSTIC|NOTE|WARNING|ERROR/i);
  assert.match(model.state().printerPreview, /RC=/);
  assert.match(model.state().message, /Job submitted/);
});

test('submit formatting is defensive about missing diagnostics and lines', () => {
  assert.equal(formatDiagnostics({ status: 'ok' }), 'No diagnostics.');
  assert.equal(formatDiagnostics({ status: 'error' }), 'Job failed.');
  assert.match(formatDiagnostics({ diagnostics: [{ severity: 'warning', cardNumber: 2, column: 3, message: 'oops' }] }), /WARNING CARD 2 COL 3: oops/);
  assert.match(formatPrinterPreview({ lines: [{ text: 'HI' }], returnCode: 0, cardsRead: 1 }), /^HI\n\nRC=0000  CARDS READ: 1$/);
});

test('setMode and loadSample drive the same model state', () => {
  const model = createRoomModel();
  model.setMode('editor');
  assert.equal(model.state().mode, 'editor');
  assert.equal(model.loadSample('FIZZBUZZ'), true);
  assert.equal(model.state().cards.length > 0, true);
  assert.equal(model.state().stats.cardsInDeck, model.state().cards.length);
  assert.equal(model.loadSample('NOPE'), false);
});
