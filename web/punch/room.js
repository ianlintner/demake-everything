// Punch room view: the only module (with main.js) allowed to touch the DOM.
// It owns no clock; every action is a direct event handler. Core state lives
// in carddeck.js; card pixels come from the pure cardrender.js view model.

import { createDeck, createCard, exportDeckText, parseDeckText } from './carddeck.js';
import { renderCardSvg, sourceEditorRuler } from './cardrender.js';
import { SAMPLES, sampleDeckText } from './samples.js';
import { runJob } from './batch.js';

const $ = (id) => document.getElementById(id);
const trimPreview = (text) => (text ?? '').trim().slice(0, 46) || '(blank card)';

export function createRoom({ doc = document, deck = createDeck() } = {}) {
  const el = {
    cardView: $('card-view'), stageEmpty: $('stage-empty'), stage: $('card-stage'),
    col: $('col-readout'), condition: $('condition-readout'), cardNo: $('card-readout'),
    list: $('deck-list'), deckEmpty: $('deck-empty'), message: $('deck-message'),
    statDeck: $('stat-deck'), statPunched: $('stat-punched'), statDisposed: $('stat-disposed'),
    sample: $('sample-select'), editor: $('source-editor'), editorPanel: $('editor-panel'),
    ruler: $('editor-ruler'), diagnostics: $('diagnostics'), printer: $('printer-preview'),
    modeKey: $('mode-keypunch'), modeEditor: $('mode-editor'),
    keyboard: $('keyboard'),
  };
  let mode = 'keypunch';
  let syncing = false;
  let lastSample = SAMPLES[0].id;

  const say = (text, error = false) => {
    el.message.textContent = text;
    el.message.classList.toggle('is-error', error);
  };

  function refreshCard(fed = false) {
    const card = deck.current();
    const state = deck.state();
    if (!card) {
      el.cardView.replaceChildren();
      el.stageEmpty.hidden = false;
      el.col.textContent = 'COL --/80';
      el.cardNo.textContent = 'CARD --';
      el.condition.textContent = 'NO CARD';
      el.condition.className = 'condition-clean';
      return;
    }
    el.stageEmpty.hidden = true;
    // renderCardSvg escapes every card character and label; no deck text is
    // ever inserted raw, so this innerHTML is our own markup only.
    el.cardView.innerHTML = renderCardSvg(card, state);
    if (fed) {
      el.cardView.classList.remove('is-fed');
      // Reading offsetWidth restarts the CSS feed animation.
      void el.cardView.offsetWidth;
      el.cardView.classList.add('is-fed');
    }
    el.col.textContent = `COL ${String(state.columnOneBased).padStart(2, '0')}/80`;
    el.cardNo.textContent = `CARD ${String(card.id).padStart(3, '0')}`;
    el.condition.textContent = card.dirty ? 'SPOILED' : 'CLEAN';
    el.condition.className = card.dirty ? 'condition-dirty' : 'condition-clean';
  }

  function selectEditorLine(index) {
    const lines = el.editor.value.split('\n');
    const start = lines.slice(0, index).reduce((n, line) => n + line.length + 1, 0);
    el.editor.focus();
    el.editor.setSelectionRange(start, start + (lines[index]?.length ?? 0));
  }

  function editorLineAtSelection() {
    const before = el.editor.value.slice(0, el.editor.selectionStart);
    return before.split('\n').length - 1;
  }

  function refreshDeck() {
    const cards = deck.deckCards();
    const state = deck.state();
    const stats = deck.stats();
    el.statDeck.textContent = String(stats.cardsInDeck);
    el.statPunched.textContent = String(stats.totalPunched);
    el.statDisposed.textContent = String(stats.totalDisposed);
    el.list.replaceChildren();
    cards.forEach((card, index) => {
      const li = doc.createElement('li');
      li.dataset.index = String(index);
      li.classList.toggle('is-selected', index === state.selected);
      const number = doc.createElement('span');
      number.className = 'card-no';
      number.textContent = String(index + 1).padStart(2, '0');
      const preview = doc.createElement('span');
      preview.className = 'card-preview';
      preview.textContent = trimPreview(card.text.replace(/\s+$/, ''));
      preview.title = card.text;
      const seq = doc.createElement('span');
      seq.className = 'card-seq';
      seq.textContent = card.sequence;
      li.append(number, preview, seq);
      el.list.append(li);
    });
    el.deckEmpty.hidden = cards.length > 0;
    $('deck-up').disabled = cards.length === 0 || state.selected === 0;
    $('deck-down').disabled = cards.length === 0 || state.selected >= cards.length - 1;
    $('deck-delete').disabled = cards.length === 0;
    $('deck-clear').disabled = cards.length === 0;
  }

  // Source editor text is the whole deck, one 80-column line per card.
  function deckText() {
    return exportDeckText(deck.deckCards());
  }

  function refreshEditor() {
    if (syncing) return;
    syncing = true;
    try {
      el.editor.value = deckText();
    } finally {
      syncing = false;
    }
  }

  function refresh() {
    refreshCard();
    refreshDeck();
    refreshEditor();
  }

  function modeTo(next) {
    mode = next;
    const keypunch = mode === 'keypunch';
    el.modeKey.setAttribute('aria-pressed', String(keypunch));
    el.modeEditor.setAttribute('aria-pressed', String(!keypunch));
    el.editorPanel.hidden = keypunch;
    if (!keypunch) refreshEditor();
  }

  function afterKeypunchChange(fed = false) {
    refreshCard(fed);
    refreshDeck();
    refreshEditor();
  }

  function pressKey(ch) {
    if (!deck.state().hasCard) deck.feed();
    try {
      deck.typeChar(ch);
      const button = el.keyboard.querySelector(`button[data-key="${CSS.escape(ch)}"]`);
      if (button) {
        button.classList.add('is-struck');
        setTimeout(() => button.classList.remove('is-struck'), 110);
      }
      afterKeypunchChange();
    } catch (err) {
      say(err.message, true);
    }
  }

  const actions = {
    feed: () => { deck.feed(); afterKeypunchChange(true); say('Card fed into the punch.'); },
    'new-card': () => { deck.newCard(); afterKeypunchChange(true); say('New card in the punch.'); },
    release: () => {
      if (!deck.state().hasCard) { say('No card in the punch.', true); return; }
      const card = deck.release();
      afterKeypunchChange(true);
      say(card.dirty ? 'Spoiled card released to the scrap hopper.' : `Card ${card.id} released to the deck.`);
    },
    reg: () => {
      // REG: register/reset the carriage to column 1 (a 029 carriage-return key).
      if (!deck.state().hasCard) { say('No card in the punch.', true); return; }
      deck.skip(0);
      refreshCard();
      say('Carriage registered to column 1.');
    },
    dup: () => {
      try {
        if (!deck.state().hasCard) deck.feed();
        deck.dup();
        afterKeypunchChange();
      } catch (err) { say(err.message, true); }
    },
    skip: () => {
      if (!deck.state().hasCard) { say('No card in the punch.', true); return; }
      deck.skip();
      refreshCard();
      say('Skipped to column 80.');
    },
    backspace: () => {
      if (!deck.state().hasCard) { say('No card in the punch.', true); return; }
      deck.backspace();
      afterKeypunchChange();
    },
  };

  function loadText(text, label) {
    try {
      const cards = parseDeckText(text);
      if (cards.length === 0) throw new Error('no cards in that deck');
      const next = createDeck({ cards, nextId: cards.length + 1, seq: cards.length, selected: 0 });
      // Swap the core instance in place so external holders see the new deck.
      replaceDeck(next);
      afterKeypunchChange(true);
      say(`Loaded ${label}: ${cards.length} cards.`);
      if (cards.diagnostics.length) say(`Loaded with ${cards.diagnostics.length} diagnostic(s).`, true);
      return true;
    } catch (err) {
      say(err.message, true);
      return false;
    }
  }

  // Deck order, selection and card contents are moved onto the existing deck
  // instance so callers holding it (window.__dmkPunch) keep the same object.
  let replaceDeck = (next) => { deck = next; };

  function editorChanged() {
    if (syncing) return;
    let cards;
    try {
      cards = parseDeckText(el.editor.value);
    } catch (err) {
      const detail = err.diagnostics?.[0];
      say(detail ? `Line ${detail.line}, column ${detail.column}: ${detail.message}` : err.message, true);
      return;
    }
    const next = createDeck({ cards, nextId: cards.length + 1, seq: cards.length, selected: 0 });
    replaceDeck(next);
    refreshCard();
    refreshDeck();
    say(`Re-punched ${cards.length} card(s) from the editor.`);
  }

  function submit() {
    const text = deckText();
    if (!text.trim()) { say('Nothing to submit: the deck is empty.', true); return; }
    let result;
    try {
      result = runJob(text);
    } catch (err) {
      el.diagnostics.textContent = `JOB ABORTED: ${err.message}`;
      el.printer.textContent = '';
      return;
    }
    const notes = (result.diagnostics ?? []).map((d) =>
      `${String(d.severity ?? 'note').toUpperCase()} CARD ${d.cardNumber ?? d.cardIndex ?? '-'} `
      + `COL ${d.column ?? '-'}: ${d.message}`).join('\n');
    el.diagnostics.textContent = notes || (result.status === 'error' ? 'Job failed.' : 'No diagnostics.');
    el.printer.textContent = (result.lines ?? []).map((line) => line.text).join('\n')
      + `\n\nRC=${String(result.returnCode).padStart(4, '0')}  CARDS READ: ${result.cardsRead}`;
    say(`Job submitted: ${result.status}, RC=${result.returnCode}.`);
  }

  function wire() {
    el.modeKey.addEventListener('click', () => modeTo('keypunch'));
    el.modeEditor.addEventListener('click', () => modeTo('editor'));
    el.keyboard.addEventListener('click', (event) => {
      const button = event.target.closest('button[data-key]');
      if (button) pressKey(button.dataset.key);
    });
    for (const button of document.querySelectorAll('.action-bar button[data-action]')) {
      button.addEventListener('click', () => actions[button.dataset.action]?.());
    }
    el.list.addEventListener('click', (event) => {
      const li = event.target.closest('li[data-index]');
      if (!li) return;
      const index = Number(li.dataset.index);
      deck.select(index);
      refreshCard();
      refreshDeck();
      if (mode === 'editor' && index < deck.deckCards().length) selectEditorLine(index);
    });
    $('deck-up').addEventListener('click', () => {
      const i = deck.state().selected;
      if (i > 0) { deck.reorder(i, i - 1); refresh(); }
    });
    $('deck-down').addEventListener('click', () => {
      const i = deck.state().selected;
      if (i < deck.deckCards().length - 1) { deck.reorder(i, i + 1); refresh(); }
    });
    $('deck-delete').addEventListener('click', () => {
      if (deck.deckCards().length) { deck.delete(); afterKeypunchChange(); say('Card moved to the scrap bin.'); }
    });
    $('deck-clear').addEventListener('click', () => {
      let n = deck.deckCards().length;
      while (n > 0) { deck.delete(n - 1); n -= 1; }
      afterKeypunchChange();
      say('Deck cleared to the scrap bin.');
    });
    for (const sample of SAMPLES) {
      const option = doc.createElement('option');
      option.value = sample.id;
      option.textContent = `${sample.name} - ${sample.title}`;
      el.sample.append(option);
    }
    el.sample.value = lastSample;
    $('sample-load').addEventListener('click', () => {
      const id = el.sample.value;
      lastSample = id;
      loadText(sampleDeckText(id), id);
    });
    $('deck-import').addEventListener('change', async (event) => {
      const file = event.target.files?.[0];
      if (!file) return;
      try {
        loadText(await file.text(), file.name);
      } catch (err) { say(`Import failed: ${err.message}`, true); }
      event.target.value = '';
    });
    $('deck-export').addEventListener('click', () => {
      try {
        const text = deckText();
        const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
        const link = doc.createElement('a');
        link.href = url;
        link.download = 'deck.deck';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        say('Exported deck.deck (local Blob, no network).');
      } catch (err) { say(err.message, true); }
    });
    el.editor.addEventListener('input', editorChanged);
    const syncSelection = () => {
      if (mode !== 'editor' || syncing) return;
      const line = editorLineAtSelection();
      if (line >= 0 && line < deck.deckCards().length && line !== deck.state().selected) {
        deck.select(line);
        refreshCard();
        refreshDeck();
      }
    };
    el.editor.addEventListener('click', syncSelection);
    el.editor.addEventListener('keyup', syncSelection);
    $('submit-job').addEventListener('click', submit);
    // Build the keyboard once from compact row descriptions in the page.
    for (const row of el.keyboard.querySelectorAll('.keyrow')) {
      const keys = (row.dataset.keys ?? '').match(/&lt;|&gt;|[^]/g) ?? [];
      row.replaceChildren();
      for (const key of keys) {
        const ch = key === '&lt;' ? '<' : key === '&gt;' ? '>' : key;
        const button = doc.createElement('button');
        button.type = 'button';
        button.dataset.key = ch;
        button.textContent = ch === ' ' ? 'SPACE' : ch;
        button.setAttribute('aria-label', `Punch ${ch}`);
        row.append(button);
      }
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
      diagnostics: el.diagnostics.textContent,
      printerPreview: el.printer.textContent,
    };
  }

  wire();
  el.ruler.textContent = sourceEditorRuler();
  modeTo('keypunch');
  refresh();

  return {
    state,
    deck: () => deck,
    replaceDeck: (next) => { replaceDeck = (value) => { deck = value; }; replaceDeck(next); refresh(); },
    pressKey,
    action: (name) => actions[name]?.(),
    loadSample: (id) => { el.sample.value = id; lastSample = id; return loadText(sampleDeckText(id), id); },
    submit,
    setMode: modeTo,
  };
}
