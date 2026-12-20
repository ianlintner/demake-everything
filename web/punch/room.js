// Punch room view: the only module (with main.js) allowed to touch the DOM.
// All decisions live in the DOM-free room-model.js; this file just paints its
// state and forwards events, so both input modes feed the same deck.

import { createDeck } from './carddeck.js';
import { createRoomModel } from './room-model.js';
import { renderCardSvg, sourceEditorRuler } from './cardrender.js';

const $ = (id) => document.getElementById(id);
const trimPreview = (text) => (text ?? '').trim().slice(0, 46) || '(blank card)';

export function createRoom({ doc = document, deck = createDeck(), model = createRoomModel({ deck }) } = {}) {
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
  let syncing = false;

  // The renderer validates and escapes every value it interpolates into SVG;
  // no deck text is ever inserted raw into this div.
  function refreshCard(fed = false) {
    const s = model.state();
    if (!s.activeCard || !s.hasCard) {
      el.cardView.replaceChildren();
      el.stageEmpty.hidden = false;
      el.col.textContent = 'COL --/80';
      el.cardNo.textContent = 'CARD --';
      el.condition.textContent = 'NO CARD';
      el.condition.className = 'condition-clean';
      return;
    }
    el.stageEmpty.hidden = true;
    el.cardView.innerHTML = renderCardSvg(model.deck().current(), model.deck().state());
    if (fed) {
      el.cardView.classList.remove('is-fed');
      // Reading offsetWidth restarts the CSS feed animation.
      void el.cardView.offsetWidth;
      el.cardView.classList.add('is-fed');
    }
    el.col.textContent = `COL ${String(s.columnOneBased).padStart(2, '0')}/80`;
    el.cardNo.textContent = `CARD ${String(s.activeCard.id).padStart(3, '0')}`;
    el.condition.textContent = s.activeCard.dirty ? 'SPOILED' : 'CLEAN';
    el.condition.className = s.activeCard.dirty ? 'condition-dirty' : 'condition-clean';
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
    const s = model.state();
    el.statDeck.textContent = String(s.stats.cardsInDeck);
    el.statPunched.textContent = String(s.stats.totalPunched);
    el.statDisposed.textContent = String(s.stats.totalDisposed);
    el.list.replaceChildren();
    s.cards.forEach((card, index) => {
      const li = doc.createElement('li');
      li.dataset.index = String(index);
      li.classList.toggle('is-selected', index === s.selected);
      const number = doc.createElement('span');
      number.className = 'card-no';
      number.textContent = String(index + 1).padStart(2, '0');
      const preview = doc.createElement('span');
      preview.className = 'card-preview';
      preview.textContent = trimPreview(card.text.replace(/\s+$/, ''));
      preview.title = card.text;
      const seq = doc.createElement('span');
      seq.className = 'card-seq';
      seq.textContent = model.deck().deckCards()[index].sequence;
      li.append(number, preview, seq);
      el.list.append(li);
    });
    el.deckEmpty.hidden = s.cards.length > 0;
    $('deck-up').disabled = s.cards.length === 0 || s.selected === 0;
    $('deck-down').disabled = s.cards.length === 0 || s.selected >= s.cards.length - 1;
    $('deck-delete').disabled = s.cards.length === 0;
    $('deck-clear').disabled = s.cards.length === 0;
  }

  let lastPunchedText = null;
  function refreshEditor() {
    if (syncing) return;
    const text = model.deckText();
    // Do not overwrite the operator's in-progress editor text after a parse
    // error; the editor is the source of truth while it has focus.
    if (text === lastPunchedText || doc.activeElement === el.editor) return;
    syncing = true;
    try {
      lastPunchedText = text;
      el.editor.value = text;
      model.setEditorText(text);
    } finally {
      syncing = false;
    }
  }

  function refresh(fed = false) {
    refreshCard(fed);
    refreshDeck();
    refreshEditor();
    const s = model.state();
    el.message.textContent = s.message;
    el.message.classList.toggle('is-error', s.messageError);
    el.diagnostics.textContent = s.diagnostics;
    el.printer.textContent = s.printerPreview;
    const keypunch = s.mode === 'keypunch';
    el.modeKey.setAttribute('aria-pressed', String(keypunch));
    el.modeEditor.setAttribute('aria-pressed', String(!keypunch));
    el.editorPanel.hidden = keypunch;
  }

  function pressKey(ch) {
    const before = model.state().activeCard?.text;
    if (!model.pressKey(ch)) { refresh(); return; }
    refresh();
    if (before === model.state().activeCard?.text) return;
    const button = el.keyboard.querySelector(`button[data-key="${CSS.escape(ch)}"]`);
    if (button) {
      button.classList.add('is-struck');
      setTimeout(() => button.classList.remove('is-struck'), 110);
    }
  }

  function wire() {
    el.modeKey.addEventListener('click', () => { model.setMode('keypunch'); refresh(); });
    el.modeEditor.addEventListener('click', () => { model.setMode('editor'); refresh(); });
    el.keyboard.addEventListener('click', (event) => {
      const button = event.target.closest('button[data-key]');
      if (button) pressKey(button.dataset.key);
    });
    for (const button of doc.querySelectorAll('.action-bar button[data-action]')) {
      button.addEventListener('click', () => {
        model.action(button.dataset.action);
        refresh(true);
      });
    }
    el.list.addEventListener('click', (event) => {
      const li = event.target.closest('li[data-index]');
      if (!li) return;
      const index = Number(li.dataset.index);
      model.deck().select(index);
      refresh();
      if (model.state().mode === 'editor' && index < model.state().cards.length) selectEditorLine(index);
    });
    $('deck-up').addEventListener('click', () => {
      const i = model.state().selected;
      if (i > 0) { model.deck().reorder(i, i - 1); refresh(); }
    });
    $('deck-down').addEventListener('click', () => {
      const i = model.state().selected;
      if (i < model.state().cards.length - 1) { model.deck().reorder(i, i + 1); refresh(); }
    });
    $('deck-delete').addEventListener('click', () => {
      if (model.state().cards.length) { model.deck().delete(); refresh(); }
    });
    $('deck-clear').addEventListener('click', () => {
      let n = model.state().cards.length;
      while (n > 0) { model.deck().delete(n - 1); n -= 1; }
      refresh();
    });
    for (const sample of model.samples) {
      const option = doc.createElement('option');
      option.value = sample.id;
      option.textContent = `${sample.name} - ${sample.title}`;
      el.sample.append(option);
    }
    el.sample.value = model.samples[0].id;
    $('sample-load').addEventListener('click', () => {
      model.loadSample(el.sample.value);
      refresh(true);
    });
    $('deck-import').addEventListener('change', async (event) => {
      const file = event.target.files?.[0];
      if (!file) return;
      try {
        model.loadText(await file.text(), file.name);
      } catch (err) { el.message.textContent = `Import failed: ${err.message}`; }
      event.target.value = '';
      refresh(true);
    });
    $('deck-export').addEventListener('click', () => {
      try {
        const url = URL.createObjectURL(new Blob([model.deckText()], { type: 'text/plain;charset=utf-8' }));
        const link = doc.createElement('a');
        link.href = url;
        link.download = 'deck.deck';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        el.message.textContent = 'Exported deck.deck (local Blob, no network).';
      } catch (err) { el.message.textContent = err.message; }
    });
    el.editor.addEventListener('input', () => {
      if (syncing) return;
      model.setEditorText(el.editor.value);
      model.editorChanged();
      refresh();
    });
    const syncSelection = () => {
      if (model.state().mode !== 'editor' || syncing) return;
      const line = editorLineAtSelection();
      if (line >= 0 && line < model.state().cards.length && line !== model.state().selected) {
        model.deck().select(line);
        refresh();
      }
    };
    el.editor.addEventListener('click', syncSelection);
    el.editor.addEventListener('keyup', syncSelection);
    $('submit-job').addEventListener('click', () => { model.submit(); refresh(); });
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

  el.ruler.textContent = sourceEditorRuler();
  wire();
  refresh();

  return {
    state: model.state,
    deck: model.deck,
    pressKey,
    action: (name) => { model.action(name); refresh(true); },
    loadSample: (id) => { el.sample.value = id; const ok = model.loadSample(id); refresh(true); return ok; },
    submit: () => { model.submit(); refresh(); },
    setMode: (next) => { model.setMode(next); refresh(); },
  };
}
