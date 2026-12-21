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

test('loadText renumbers scrap cards too so deck and scrap never share a card id', () => {
  // Deleting deck cards parks them in the scrap hopper with live (high) ids.
  // loadText must renumber them alongside the fresh deck, or a later restore()
  // can bring back the wrong card because restore() matches scrap by id.
  const model = createRoomModel();
  model.loadText(sampleDeckText('HELLO'), 'HELLO');
  model.deck().select(0);
  model.deck().delete(0); // scrape the first card (id 1)
  model.deck().delete(0); // scrape the new first card (id 2)
  const scrapped = model.deck().scrapCards().map((c) => c.text.trim());
  assert.equal(scrapped.length, 2);

  model.loadText(sampleDeckText('FIZZBUZZ'), 'FIZZBUZZ');

  const deckIds = model.deck().deckCards().map((c) => c.id);
  const scrapIds = model.deck().scrapCards().map((c) => c.id);
  // No id appears in both the deck and the scrap hopper.
  const overlap = deckIds.filter((id) => scrapIds.includes(id));
  assert.deepEqual(overlap, []);
  // Ids are the union of {1..n active} + scrap, all unique and positive.
  const all = [...deckIds, ...scrapIds];
  assert.equal(new Set(all).size, all.length);
  assert.ok(all.every((id) => Number.isInteger(id) && id >= 1));
  // nextId never collides with any existing id.
  assert.ok(!all.includes(model.deck().state().nextId), String(model.deck().state().nextId));
});

test('loadText restores the exact scrapped card, not an id-matched lookalike', () => {
  const model = createRoomModel();
  model.loadText(sampleDeckText('HELLO'), 'HELLO');
  const firstText = model.deck().deckCards()[0].text;
  model.deck().select(0);
  model.deck().delete(0); // 'PROGRAM HELLO...'
  model.loadText(sampleDeckText('FIBONACCI'), 'FIBONACCI');
  // Fetch the scrapped card from the live hopper (the model renumbers it); a
  // stale pre-load snapshot intentionally does not name the new deck's ids.
  const scrapAfter = model.deck().scrapCards();
  assert.equal(scrapAfter.length, 1);
  const scrapped = scrapAfter[0];
  assert.equal(scrapped.text, firstText);
  const deckLen = model.deck().deckCards().length;
  // Scrap ids never collide with deck ids, so restore() cannot grab a lookalike.
  assert.ok(!model.deck().deckCards().some((c) => c.id === scrapped.id));
  const restored = model.deck().restore(scrapped, deckLen);
  assert.equal(restored.text, scrapped.text);
  assert.equal(restored.id, scrapped.id);
  // The scrapped card is the one removed from the hopper, and none is lost.
  assert.equal(model.deck().scrapCards().length, 0, 'the deleted card must leave the scrap hopper');
  assert.ok(!model.deck().scrapCards().some((c) => c.text === firstText));
  // The restored card is unique across deck and scrap.
  const deckIds = model.deck().deckCards().map((c) => c.id);
  const scrapIds = model.deck().scrapCards().map((c) => c.id);
  assert.equal(new Set([...deckIds, ...scrapIds]).size, deckIds.length + scrapIds.length);
});

test('loadText renumbers the forwarded active card so sequences stay unique', () => {
  const model = createRoomModel();
  model.action('feed'); // active card id/seq assigned by the session
  model.pressKey('A');
  model.loadText(sampleDeckText('FIZZBUZZ'), 'FIZZBUZZ');
  model.action('release'); // pushes the active card into the deck
  const sequences = model.deck().deckCards().map((c) => c.sequence);
  assert.equal(new Set(sequences).size, sequences.length,
    `duplicate sequence after feed->loadText->release: ${sequences.join(',')}`);
  const ids = model.deck().deckCards().map((c) => c.id);
  assert.equal(new Set(ids).size, ids.length);
});

test('compile failures surface structured CARD/COL diagnostics on submit', () => {
  const model = createRoomModel();
  const lines = [
    '      XNOT A STATEMENT'.padEnd(72, ' ') + '00000001',
    '      END'.padEnd(72, ' ') + '00000002',
  ];
  assert.equal(model.loadText(lines.join('\n') + '\n', 'broken'), true);
  model.submit();
  const s = model.state();
  assert.match(s.diagnostics, /CARD 1 COL 7: unsupported statement/);
  assert.equal(s.returnCodeText, 'RC=0008');
  assert.equal(s.message, 'Job failed: RC=0008.');
});

test('submitting a good deck leaves the step debugger ready', () => {
  const model = createRoomModel();
  const lines = [
    '      I=1', '      J=2', '      END',
  ].map((s, i) => s.padEnd(72, ' ') + String(i + 1).padStart(8, '0'));
  assert.equal(model.loadText(lines.join('\n') + '\n', 'small'), true);
  model.submit();
  assert.equal(model.state().jobStatus, 'paused');
  // submit() selects the first source card but has not executed a statement;
  // stepping must advance both the statement count and the highlighted card.
  const afterSubmit = model.state();
  assert.equal(afterSubmit.steps, 0);
  assert.equal(afterSubmit.currentCard, 1);
  assert.ok(afterSubmit.sourceCard?.text.includes('I=1'),
    `submitted card highlight is the first source card: ${afterSubmit.sourceCard?.text}`);
  const s1 = model.step();
  assert.equal(s1.steps, 1);
  assert.equal(model.state().currentCard, 1);
  model.step();
  const stepped = model.state();
  assert.equal(stepped.steps, 2);
  assert.equal(stepped.currentCard, 2);
  assert.ok(stepped.sourceCard?.text, 'the next source card is highlighted after stepping');
  assert.equal(stepped.sourceCard.number, 2);
  assert.ok(stepped.sourceCard.text.includes('J=2'),
    `highlighted card is the second source card: ${stepped.sourceCard.text}`);
  model.step();
  const third = model.state();
  assert.equal(third.steps, 3);
  assert.equal(third.jobStatus, 'done');
  assert.equal(third.currentCard, 0, 'the finished job clears the card highlight');
});

test('a run failure reports the return code once, without an RC= prefix', () => {
  const model = createRoomModel();
  const lines = [
    '      XNOT A STATEMENT'.padEnd(72, ' ') + '00000001',
    '      END'.padEnd(72, ' ') + '00000002',
  ];
  assert.equal(model.loadText(lines.join('\n') + '\n', 'broken'), true);
  model.submit();
  assert.equal(model.state().message, 'Job failed: RC=0008.');
  model.run();
  assert.equal(model.state().message, 'Job submitted: error, RC=0008.',
    'the run message must not invent a second "RC=" (regression: "RC=RC=0008")');
  assert.equal((model.state().message.match(/RC=/g) ?? []).length, 1);
  assert.equal(model.state().returnCodeText, 'RC=0008');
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
