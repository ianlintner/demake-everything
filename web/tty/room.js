// Teleprinter view (D3, D5, D6): the only module in web/tty that touches the DOM.
// It reads the core's events and paper view and draws them; it measures no time. The slot length and the
// reduced-motion preference are handed in as functions.
import { COLUMNS } from './device.js';
import { headMove } from './head.js';
import { glyphStyle } from './ink.js';

export const VISIBLE_LINES = 14;   // lines of paper showing above the platen
const MAX_DOM_LINES = 60;           // older lines leave the DOM (scrollback is a later ticket)
const FEED_MS = 90;                 // a line feed moves the paper one line in this time

// els: { viewport, lines, head, meter, meterText } (elements), tty (the core), ribbon (ink.js ribbon).
// options.slotMs(): ms one character takes now. options.reducedMotion(): boolean. options.seed: ink seed.
export function createRoom({ els, tty, ribbon, slotMs, reducedMotion, seed = 1 }) {
  const doc = els.lines.ownerDocument;
  const styles = new Map(); // "line:col:depth" -> { opacity, dy }, so a rebuild redraws the same ink
  let headColumn = 0;
  let fed = 0;

  const key = (line, column, depth) => `${line}:${column}:${depth}`;

  function glyphEl(char, line, column, depth, level) {
    const k = key(line, column, depth);
    if (!styles.has(k)) styles.set(k, glyphStyle({ seed, line, column, depth, level }));
    const { opacity, dy } = styles.get(k);
    const el = doc.createElement('span');
    el.className = 'glyph';
    el.textContent = char;
    el.style.setProperty('--col', String(column));
    el.style.opacity = String(opacity);
    el.style.transform = `translateY(${dy}px)`;
    return el;
  }

  function lineEl(index) {
    const el = doc.createElement('div');
    el.className = 'line';
    el.dataset.line = String(index);
    return el;
  }

  const lineNode = (index) => els.lines.querySelector(`[data-line="${index}"]`);

  function trim() {
    while (els.lines.childElementCount > MAX_DOM_LINES) els.lines.firstElementChild.remove();
  }

  function setHead({ column, durationMs }) {
    headColumn = column;
    els.head.style.transitionDuration = `${durationMs}ms`;
    els.head.style.setProperty('--col', String(column));
    els.head.dataset.column = String(column);
  }

  function updateMeter() {
    const level = ribbon.level();
    els.meter.value = level;
    if (els.meterText) els.meterText.textContent = `${Math.round(level * 100)}%`;
    els.viewport.style.setProperty('--ribbon', level.toFixed(3));
  }

  function publish() {
    const s = tty.state();
    els.viewport.dataset.linesFed = String(s.line);
    els.viewport.dataset.printed = String(s.printed);
    els.viewport.dataset.column = String(s.column);
    els.viewport.dataset.pileups = String(s.pileups);
  }

  function feedAnimation() {
    if (reducedMotion() || slotMs() <= 0 || typeof els.lines.animate !== 'function') return;
    const lh = els.lines.lastElementChild?.getBoundingClientRect().height ?? 0;
    if (lh > 0) els.lines.animate([{ transform: `translateY(${lh}px)` }, { transform: 'translateY(0)' }], { duration: FEED_MS, easing: 'linear' });
  }

  // Redraw the whole paper from the core's paper view (used at start and after a reset).
  function rebuild() {
    els.lines.replaceChildren();
    const paper = tty.paper();
    const first = Math.max(0, paper.length - MAX_DOM_LINES);
    for (let i = first; i < paper.length; i += 1) {
      const row = lineEl(i);
      paper[i].cells.forEach((stack, column) => {
        stack.forEach((char, depth) => row.append(glyphEl(char, i, column, depth, ribbon.level())));
      });
      els.lines.append(row);
    }
    setHead({ column: Math.min(tty.state().column, COLUMNS), durationMs: 0 });
    updateMeter();
    publish();
  }

  // Feed one received code into the core and draw what it did.
  function receive(code) {
    const events = tty.receive(code);
    for (const event of events) {
      if (event.type === 'print') {
        const row = lineNode(event.line);
        const depth = tty.paper()[event.line].cells[event.column].length - 1;
        row?.append(glyphEl(event.char, event.line, event.column, depth, ribbon.level()));
        ribbon.strike();
        updateMeter();
      } else if (event.type === 'line_feed') {
        els.lines.append(lineEl(event.line));
        trim();
        feedAnimation();
        fed += 1;
      }
      const move = headMove(event, { slotMs: slotMs(), reducedMotion: reducedMotion() });
      if (move) setHead(move);
    }
    publish();
    return events;
  }

  function reset() {
    tty.reset();
    styles.clear();
    fed = 0;
    rebuild();
  }

  rebuild();
  return { receive, rebuild, reset, replaceRibbon() { ribbon.replace(); updateMeter(); }, head: () => headColumn, fed: () => fed };
}
