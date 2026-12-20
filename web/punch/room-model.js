// DOM-free view model for the punch room. It owns the deck, the two input
// modes, the action bar and the job submission hook; room.js only paints its
// state. No clock, DOM, storage or network calls live here.

import { createDeck, createCard, exportDeckText, parseDeckText } from './carddeck.js';
import { SAMPLES, sampleDeckText } from './samples.js';
import { runJob } from './batch.js';

/**
 * Turn .deck text into a deck whose card ids and sequence numbers are
 * contiguous, independent of the source line numbers used by parseDeckText.
 * Without this, a blank source line (ids 1, 3) lets the next freshly fed card
 * collide with an existing card id on release().
 *
 * The scrap hopper and the in-progress card are part of the same session and
 * share one id/sequence namespace: they are renumbered too so that no id (or
 * sequence) ever names both a deck card and a scrap card. Otherwise a
 * restore() would match a scrap card by an ambiguous id and hand back the
 * wrong card.
 */
export function deckFromText(text, options = {}) {
  const { active: activeIn, scrap: scrapIn, ...rest } = options;
  const cards = parseDeckText(text, rest).map((card, index) => createCard({
    ...card,
    id: index + 1,
    sequence: String(index + 1).padStart(5, '0'),
  }));
  if (cards.length === 0) throw new Error('no cards in that deck');
  // Deck cards and scrap cards each restart at 1 by design, so their ids only
  // coexist if we keep them in separate namespaces. A single monotonically
  // increasing id space removes the ambiguity restore() relies on matching by
  // id: scrap ids continue after the deck ids, leaving no overlap.
  const scrapOffset = cards.length;
  const scrapRenumbered = (scrapIn ?? []).map((card, index) => createCard({
    ...card,
    id: scrapOffset + index + 1,
    sequence: String(scrapOffset + index + 1).padStart(5, '0'),
  }));
  const activeId = scrapOffset + scrapRenumbered.length + 1;
  const active = activeIn
    ? createCard({ ...activeIn, id: activeId, sequence: String(activeId).padStart(5, '0') })
    : undefined;
  return createDeck({
    cards,
    scrap: scrapRenumbered,
    nextId: (active ? activeId : scrapOffset + scrapRenumbered.length) + 1,
    seq: cards.length,
    selected: 0,
    active,
    ...rest,
  });
}

export function formatDiagnostics(result) {
  const notes = (result?.diagnostics ?? []).map((d) =>
    `${String(d.severity ?? 'note').toUpperCase()} CARD ${d.cardNumber ?? d.cardIndex ?? '-'} `
    + `COL ${d.column ?? '-'}: ${d.message}`).join('\n');
  return notes || (result?.status === 'error' ? 'Job failed.' : 'No diagnostics.');
}

export function formatPrinterPreview(result) {
  return (result?.lines ?? []).map((line) => line.text).join('\n')
    + `\n\nRC=${String(result?.returnCode ?? 0).padStart(4, '0')}  CARDS READ: ${result?.cardsRead ?? 0}`;
}

export function createRoomModel({ deck = createDeck() } = {}) {
  let mode = 'keypunch';
  let editorText = '';
  let message = '';
  let messageError = false;
  let diagnostics = 'No job submitted.';
  let printerPreview = 'Submit a deck to see the printout here.';

  const say = (text, error = false) => { message = text; messageError = error; };

  function deckText() {
    return exportDeckText(deck.deckCards());
  }

  // Snapshot the old session onto the fresh deck: card contents and scrap
  // history survive, and the in-progress card stays in the punch. A spoiled
  // card goes to the scrap bin rather than into the new deck.
  function transferOptions() {
    const active = deck.current();
    return {
      active: active && !active.dirty ? active : undefined,
      scrap: [...deck.scrapCards(), ...(active?.dirty ? [active] : [])],
    };
  }

  function loadText(text, label) {
    try {
      const next = deckFromText(text, transferOptions());
      deck = next;
      say(`Loaded ${label}: ${next.deckCards().length} cards.`);
      return true;
    } catch (err) {
      say(err.message, true);
      return false;
    }
  }

  function setEditorText(text) { editorText = text; }

  function editorChanged() {
    try {
      const next = deckFromText(editorText, transferOptions());
      deck = next;
      say(`Re-punched ${next.deckCards().length} card(s) from the editor.`);
      return true;
    } catch (err) {
      const detail = err.diagnostics?.[0];
      say(detail ? `Line ${detail.line}, column ${detail.column}: ${detail.message}` : err.message, true);
      return false;
    }
  }

  function ensureCard() {
    if (!deck.state().hasCard) deck.feed();
  }

  function pressKey(ch) {
    ensureCard();
    try {
      deck.typeChar(ch);
      return true;
    } catch (err) {
      say(err.message, true);
      return false;
    }
  }

  function safe(fn, success) {
    try {
      fn();
      if (success) say(success);
      return true;
    } catch (err) {
      say(err.message, true);
      return false;
    }
  }

  const actions = {
    // A fresh card in a real punch pushes the current one out; it must never
    // silently destroy it. Release first, then feed the next blank.
    feed: () => safe(() => {
      if (deck.state().hasCard) deck.release();
      deck.feed();
      say('Card fed into the punch.');
    }),
    'new-card': () => safe(() => {
      if (deck.state().hasCard) deck.release();
      deck.newCard();
      say('New card in the punch.');
    }),
    release: () => safe(() => {
      if (!deck.state().hasCard) { say('No card in the punch.', true); return false; }
      const card = deck.release();
      say(card.dirty ? 'Spoiled card released to the scrap hopper.' : `Card ${card.id} released to the deck.`);
      return card;
    }),
    // REG registers the carriage; it does not move back to column 1 and it
    // never re-punches a character (which would spoil the card).
    reg: () => safe(() => {
      ensureCard();
      say('Carriage registered to column 1.');
    }),
    dup: () => safe(() => {
      ensureCard();
      deck.dup();
    }),
    skip: () => safe(() => {
      ensureCard();
      deck.skip();
      say('Skipped to column 80.');
    }),
    backspace: () => safe(() => {
      ensureCard();
      deck.backspace();
    }),
  };

  function submit() {
    try {
      const text = deckText();
      if (!text.trim()) { say('Nothing to submit: the deck is empty.', true); return false; }
      const result = runJob(text);
      diagnostics = formatDiagnostics(result);
      printerPreview = formatPrinterPreview(result);
      say(`Job submitted: ${result.status}, RC=${result.returnCode}.`);
      return result;
    } catch (err) {
      diagnostics = `JOB ABORTED: ${err.message}`;
      printerPreview = '';
      say(err.message, true);
      return false;
    }
  }

  function state() {
    const s = deck.state();
    const stats = deck.stats();
    const card = deck.current();
    return {
      mode,
      column: s.column,
      columnOneBased: s.columnOneBased,
      selected: s.selected,
      hasCard: s.hasCard,
      activeCard: card ? {
        id: card.id, text: card.text, dirty: card.dirty,
        sequence: card.sequence, punches: card.punches,
      } : null,
      cards: deck.deckCards().map((c) => ({ id: c.id, text: c.text, dirty: c.dirty })),
      scrap: deck.scrapCards().length,
      stats,
      editorText,
      message,
      messageError,
      diagnostics,
      printerPreview,
    };
  }

  return {
    state,
    deck: () => deck,
    setMode: (next) => { mode = next; },
    setEditorText,
    editorText: () => editorText,
    editorChanged,
    pressKey,
    action: (name) => actions[name]?.(),
    loadText,
    loadSample: (id) => {
      try { return loadText(sampleDeckText(id), id); }
      catch (err) { say(err.message, true); return false; }
    },
    samples: SAMPLES,
    submit,
    deckText,
  };
}
