// Punch room view: the only module (with main.js) allowed to touch the DOM.
// All decisions live in the DOM-free room-model.js; this file just paints its
// state and forwards events, so both input modes feed the same deck.

import { createDeck } from './carddeck.js';
import { createRoomModel } from './room-model.js';
import { renderCardSvg, sourceEditorRuler } from './cardrender.js';
import { createScroll } from '../tty/scroll.js';
import { encodePng, rgbaToRgb } from '../tty/png.js';
import { createRibbon } from '../tty/ink.js';
import { glyphStyle, drawFanfold, LINE_PX } from './fanfold.js';
import { buildPdf } from './pdf.js';

const $ = (id) => document.getElementById(id);
const trimPreview = (text) => (text ?? '').trim().slice(0, 46) || '(blank card)';

export function createRoom({ doc = document, deck = createDeck(), now = () => 0,
  model = createRoomModel({ deck, now }), seed = 20260319, reducedMotion = () => globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false } = {}) {
  const el = {
    cardView: $('card-view'), stageEmpty: $('stage-empty'), stage: $('card-stage'),
    col: $('col-readout'), condition: $('condition-readout'), cardNo: $('card-readout'),
    list: $('deck-list'), deckEmpty: $('deck-empty'), message: $('deck-message'),
    statDeck: $('stat-deck'), statPunched: $('stat-punched'), statDisposed: $('stat-disposed'),
    sample: $('sample-select'), editor: $('source-editor'), editorPanel: $('editor-panel'),
    ruler: $('editor-ruler'), diagnostics: $('diagnostics'), printer: $('printer-preview'),
    modeKey: $('mode-keypunch'), modeEditor: $('mode-editor'),
    keyboard: $('keyboard'),
    viewport: $('fanfold-viewport'), canvas: $('fanfold-canvas'),
    highlight: $('source-highlight'), variables: $('variable-table').tBodies[0],
    jobStatus: $('job-status'), stepCounter: $('step-counter'), rc: $('rc-readout'),
    debugCard: $('debug-card-readout'), lines: $('lines-readout'),
    feed: $('feed-indicator'), exportMessage: $('export-message'),
    stepBtn: $('job-step'), runBtn: $('job-run'), resetBtn: $('job-reset'),
  };
  const ribbon = createRibbon();
  const styles = new Map();
  const scroll = createScroll({ visibleLines: 14, lineHeight: LINE_PX });
  let drawnCount = -1;
  let firstDrawn = 0;
  let feeding = false;
  let feedTimer = null;
  const inkKey = (line, column, depth) => `${line}:${column}:${depth}`;
  function inkAt(line, column, depth) {
    const key = inkKey(line, column, depth);
    if (!styles.has(key)) styles.set(key, glyphStyle({ seed, line, column, depth, level: ribbon.level() }));
    return styles.get(key);
  }
  function applyScroll() {
    const offset = scroll.offset();
    el.canvas.style.transform = `translateY(${-offset}px)`;
    el.viewport.dataset.scroll = String(offset);
    model.setScrollOffset(offset);
  }
  function redrawPrinter(force = false) {
    const s = model.state();
    const rows = s.printout;
    if (!force && rows.length === drawnCount) return;
    if (rows.length < drawnCount) { styles.clear(); ribbon.replace(); }
    if (rows.length > drawnCount) scroll.snap();
    drawnCount = rows.length;
    firstDrawn = Math.max(0, rows.length - 400);
    const visible = rows.slice(firstDrawn);
    drawFanfold({
      canvas: el.canvas, sheets: [{ rows: visible }], firstLine: firstDrawn, inkAt,
    });
    for (const row of visible) {
      for (const char of row.text ?? '') if (char !== ' ') ribbon.strike();
    }
    scroll.setTotal(visible.length);
    applyScroll();
  }
  function download(name, bytes, type) {
    const url = URL.createObjectURL(new Blob([bytes], { type }));
    const link = doc.createElement('a');
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function exportPrintout(kind) {
    try {
      const s = model.state();
      if (!s.printout.length) throw new Error('No printout to tear off yet.');
      if (kind === 'txt') {
        download('printout.txt', model.printoutText(), 'text/plain;charset=utf-8');
      } else if (kind === 'png') {
        const rows = s.printout;
        const painted = drawFanfold({
          canvas: doc.createElement('canvas'), sheets: [{ rows }], firstLine: 0, inkAt,
        });
        const png = encodePng({ width: painted.width, height: painted.height,
          rgb: rgbaToRgb(painted.data) });
        download('printout.png', png, 'image/png');
      } else {
        const sheets = model.printoutSheets();
        const rows = sheets.length ? sheets : [{ rows: s.printout }];
        download('printout.pdf', buildPdf(rows), 'application/pdf');
      }
      el.exportMessage.textContent = `Tore off printout.${kind} (local Blob, no network).`;
      el.exportMessage.classList.remove('is-error');
    } catch (err) {
      el.exportMessage.textContent = err.message;
      el.exportMessage.classList.add('is-error');
    }
  }
  function setFeeding(on) {
    if (feeding === on) return;
    feeding = on;
    if (feedTimer !== null) { clearTimeout(feedTimer); feedTimer = null; }
    el.feed.hidden = !on;
    el.feed.classList.toggle('is-feeding', on && !reducedMotion());
    if (on && !reducedMotion() && typeof el.feed.animate === 'function') {
      el.feed.animate([{ opacity: 0.3 }, { opacity: 1 }], { duration: 500, iterations: Infinity, direction: 'alternate' });
    }
    if (on) feedTimer = setTimeout(() => setFeeding(false), 1400);
  }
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
    el.jobStatus.textContent = `JOB ${s.jobStatus.toUpperCase()}`;
    el.stepCounter.textContent = `STEP ${String(s.steps).padStart(4, '0')}`;
    el.rc.textContent = s.returnCodeText;
    el.debugCard.textContent = s.sourceCard ? `CARD ${String(s.currentCard).padStart(3, '0')}` : 'CARD --';
    el.lines.textContent = `LINES ${s.printerLines} / PAGES ${s.printerPages}`;
    el.highlight.textContent = s.sourceCard
      ? `${String(s.currentCard).padStart(3, '0')}: ${s.sourceCard.text}` : 'No card highlighted.';
    el.variables.replaceChildren();
    const names = Object.keys(s.variables);
    if (!names.length) {
      const tr = doc.createElement('tr');
      const td = doc.createElement('td');
      td.colSpan = 3;
      td.textContent = 'No job loaded.';
      tr.append(td);
      el.variables.append(tr);
    } else {
      for (const name of names) {
        const value = s.variables[name];
        const tr = doc.createElement('tr');
        const type = /\(/.test(name) ? 'INTEGER/REAL ARRAY' : typeof value === 'boolean' ? 'LOGICAL'
          : Number.isInteger(value) ? 'INTEGER' : 'REAL';
        for (const text of [name, type, String(value)]) {
          const td = doc.createElement('td');
          td.textContent = text;
          tr.append(td);
        }
        el.variables.append(tr);
      }
    }
    el.stepBtn.disabled = s.jobStatus !== 'paused';
    el.runBtn.disabled = s.jobStatus !== 'paused';
    el.resetBtn.disabled = s.jobStatus === 'idle';
    for (const btn of doc.querySelectorAll('.speed-btn')) {
      btn.setAttribute('aria-pressed', String(btn.dataset.speed === s.speed));
    }
    setFeeding(model.pending() > 0 && s.jobStatus !== 'idle');
    redrawPrinter();
    const keypunchMode = s.mode === 'keypunch';
    el.modeKey.setAttribute('aria-pressed', String(keypunchMode));
    el.modeEditor.setAttribute('aria-pressed', String(!keypunchMode));
    el.editorPanel.hidden = keypunchMode;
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
    el.stepBtn.addEventListener('click', () => { model.step(); refresh(); });
    el.runBtn.addEventListener('click', () => { model.run(); refresh(); });
    el.resetBtn.addEventListener('click', () => { model.resetPrinter(); redrawPrinter(true); refresh(); });
    for (const btn of doc.querySelectorAll('.speed-btn')) {
      btn.addEventListener('click', () => { model.setSpeed(btn.dataset.speed); refresh(); });
    }
    for (const kind of ['txt', 'png', 'pdf']) {
      $(`export-${kind}`).addEventListener('click', () => exportPrintout(kind));
    }
    el.viewport.addEventListener('wheel', (event) => {
      scroll.wheel(event.deltaY, event.deltaMode);
      applyScroll();
      event.preventDefault();
    }, { passive: false });
    let dragY = null;
    el.viewport.addEventListener('pointerdown', (event) => {
      dragY = event.clientY;
      scroll.dragStart(event.clientY);
      el.viewport.setPointerCapture?.(event.pointerId);
    });
    el.viewport.addEventListener('pointermove', (event) => {
      if (dragY === null) return;
      scroll.dragMove(event.clientY);
      applyScroll();
    });
    el.viewport.addEventListener('pointerup', () => { dragY = null; scroll.dragEnd(); });
    el.viewport.addEventListener('pointercancel', () => { dragY = null; scroll.dragEnd(); });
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
    step: () => { model.step(); refresh(); },
    run: () => { model.run(); refresh(); },
    resetPrinter: () => { model.resetPrinter(); redrawPrinter(true); refresh(); },
    setSpeed: (name) => { model.setSpeed(name); refresh(); },
    tick: () => {
      const before = model.pending();
      model.tick();
      if (model.pending() !== before || (before && model.pending() === 0)) refresh();
    },
    nextDelay: () => model.nextDelay(),
    exportPrintout,
    setMode: (next) => { model.setMode(next); refresh(); },
  };
}
