// 5081-style cream card renderer for the punch room. Pure and DOM-free: it
// produces SVG markup strings and the geometry behind them, so Node can test
// every figure without a browser. No images, fonts or network requests; the
// printed line uses the browser's built-in monospace face.
//
// Geometry is a clean-room choice sized so a whole card fits a laptop screen:
// 80 columns at about 11 px, 12 rows at about 11 px, with a printed line above
// the grid and row/column gutters. SOURCES.md records which figures are read
// from the hardware and which are this room's layout choices.

import { CARD_COLUMNS, CARD_ROWS } from './hollerith.js';

export const CARD_SVG_WIDTH = 960;
export const CARD_SVG_HEIGHT = 258;
export const CARD_INSET = 28;
export const CARD_GRID_TOP = 66;
export const CARD_GRID_BOTTOM = 204;
export const CARD_CORNER_CUT = 26;
export const CARD_ROW_LABELS = Object.freeze([...CARD_ROWS]);
export const CARD_COLUMN_LABELS = Object.freeze(
  Array.from({ length: CARD_COLUMNS }, (_, i) => String(i + 1)),
);
export const SPOILED_STAMP = 'SPOILED';

const escapeXml = (value) => String(value)
  .replace(/&/g, '&amp;')
  .replace(/</g, '&lt;')
  .replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;')
  .replace(/'/g, '&apos;');

/** Physical layout of the card in SVG user units. */
export function cardGeometry() {
  const left = CARD_INSET;
  const right = CARD_SVG_WIDTH - CARD_INSET;
  const top = CARD_GRID_TOP;
  const bottom = CARD_GRID_BOTTOM;
  const width = right - left;
  return Object.freeze({
    columns: CARD_COLUMNS,
    rows: CARD_ROW_LABELS.length,
    width: CARD_SVG_WIDTH,
    height: CARD_SVG_HEIGHT,
    left,
    right,
    top,
    bottom,
    cellWidth: width / CARD_COLUMNS,
    cellHeight: (bottom - top) / CARD_ROW_LABELS.length,
    cornerCut: CARD_CORNER_CUT,
  });
}

const checkColumn = (column) => {
  if (!Number.isInteger(column) || column < 1 || column > CARD_COLUMNS) {
    throw new Error(`column ${column} is outside 1..${CARD_COLUMNS}`);
  }
};

// Ids and pointer columns are interpolated into SVG attributes. Validate
// their integer shape at the view-model boundary so callers cannot inject
// markup or trigger a geometry exception deep inside the renderer.
const checkCardId = (id) => {
  if (!Number.isInteger(id) || id < 1) throw new Error(`invalid card id ${id}`);
};

/** Centre of a one-based column, in SVG user units. */
export function columnX(column) {
  checkColumn(column);
  const g = cardGeometry();
  return g.left + (column - 0.5) * g.cellWidth;
}

/** Centre of a punch row, in SVG user units. */
export function rowY(row) {
  if (!CARD_ROW_LABELS.includes(row)) throw new Error(`row ${row} is not a punch row`);
  const g = cardGeometry();
  return g.top + (CARD_ROW_LABELS.indexOf(row) + 0.5) * g.cellHeight;
}

/** Printed column number for a one-based column. */
export function formatColumnNumber(column) {
  checkColumn(column);
  return CARD_COLUMN_LABELS[column - 1];
}

/** The interpreted characters printed along the top edge of the card. */
export function interpretLine(card) {
  const text = card?.text ?? '';
  if (typeof text !== 'string') throw new TypeError('card text must be a string');
  return text.slice(0, CARD_COLUMNS).padEnd(CARD_COLUMNS, ' ');
}

/**
 * DOM-free layout of one card. `holes` carries every active punch with its
 * centre, character and column so a renderer (or a test) never has to repeat
 * the geometry arithmetic.
 */
export function buildCardViewModel(card, state = {}) {
  if (!card || !Array.isArray(card.punches) || card.punches.length !== CARD_COLUMNS) {
    throw new Error(`a card needs ${CARD_COLUMNS} columns of punches`);
  }
  const text = interpretLine(card);
  const holes = [];
  for (let i = 0; i < CARD_COLUMNS; i += 1) {
    for (const row of CARD_ROW_LABELS) {
      if (!card.punches[i].includes(row)) continue;
      holes.push({
        column: i + 1,
        row,
        x: columnX(i + 1),
        y: rowY(row),
        character: text[i],
      });
    }
  }
  const dirty = card.dirty === true;
  const column = state?.columnOneBased ?? null;
  if (column !== null) checkColumn(column);
  if (card.id !== null && card.id !== undefined) checkCardId(card.id);
  return Object.freeze({
    cardId: card.id ?? null,
    sequence: card.sequence ?? '',
    text,
    holes: Object.freeze(holes),
    activeColumn: column,
    dirty,
    stamp: dirty ? SPOILED_STAMP : '',
    cornerCut: card.cornerCut ?? 'upper-left',
    geometry: cardGeometry(),
  });
}

/**
 * A fixed-column ruler for the source editor: 1-5 label, 6 continuation,
 * 7-72 statement, 73-80 sequence. One character per card column.
 */
export function sourceEditorRuler() {
  const cells = Array.from({ length: CARD_COLUMNS }, () => ' ');
  for (let i = 0; i < 5; i += 1) cells[i] = 'L';
  cells[5] = '|';
  for (let i = 6; i < 72; i += 1) cells[i] = 'S';
  for (let i = 72; i < CARD_COLUMNS; i += 1) cells[i] = String((i - 71) % 10);
  return cells.join('');
}

function cardOutline(g) {
  const c = g.cornerCut;
  // The upper-left corner is clipped: in from the left edge, down, then to the top.
  return `M${CARD_INSET - c},0 H${g.width} V${g.height} H0 V${CARD_INSET + c} `
    + `L${c},${CARD_INSET} H${CARD_INSET} Z`;
}

function gridLines(g) {
  const parts = [];
  for (let c = 0; c <= g.columns; c += 1) {
    const x = g.left + c * g.cellWidth;
    parts.push(`<line class="punch-grid" x1="${x}" y1="${g.top}" x2="${x}" y2="${g.bottom}"/>`);
  }
  for (let r = 0; r <= CARD_ROW_LABELS.length; r += 1) {
    const y = g.top + r * g.cellHeight;
    parts.push(`<line class="punch-grid" x1="${g.left}" y1="${y}" x2="${g.right}" y2="${y}"/>`);
  }
  return parts.join('');
}

/**
 * Render a complete card as a standalone SVG element string, ready to place
 * with innerHTML (only room.js touches the DOM). `ariaLabel` is escaped.
 */
export function renderCardSvg(card, state = {}, options = {}) {
  const vm = buildCardViewModel(card, state);
  const g = vm.geometry;
  const holeWidth = Math.max(4, g.cellWidth * 0.46);
  const holeHeight = Math.max(3, g.cellHeight * 0.44);
  const holes = vm.holes.map((h) =>
    `<rect class="punch-hole" data-row="${h.row}" data-col="${h.column}" `
    + `x="${(h.x - holeWidth / 2).toFixed(2)}" y="${(h.y - holeHeight / 2).toFixed(2)}" `
    + `width="${holeWidth.toFixed(2)}" height="${holeHeight.toFixed(2)}" rx="0.6"/>`).join('');
  const printed = vm.text.split('').map((ch, i) =>
    `<text class="punch-print" x="${columnX(i + 1).toFixed(2)}" y="44">${escapeXml(ch === ' ' ? '\u00a0' : ch)}</text>`).join('');
  const numbers = CARD_COLUMN_LABELS.map((n, i) =>
    `<text class="punch-colnum" x="${columnX(i + 1).toFixed(2)}" y="60">${n}</text>`).join('');
  const rowLabels = CARD_ROW_LABELS.map((r) =>
    `<text class="punch-rownum" x="${CARD_INSET - 8}" y="${(rowY(r) + 3).toFixed(2)}">${r}</text>`).join('');
  const pointer = vm.activeColumn === null ? '' :
    `<rect class="punch-pointer ${vm.dirty ? 'dirty' : ''}" data-col="${vm.activeColumn}" `
    + `x="${(columnX(vm.activeColumn) - g.cellWidth / 2).toFixed(2)}" y="${g.top}" `
    + `width="${g.cellWidth.toFixed(2)}" height="${(g.bottom - g.top).toFixed(2)}"/>`;
  const stamp = vm.dirty
    ? `<text class="punch-stamp" x="${(g.width / 2).toFixed(1)}" y="${(g.height - 22).toFixed(1)}">${SPOILED_STAMP}</text>`
    : '';
  const label = escapeXml(options.ariaLabel ?? `Punch card ${vm.cardId ?? ''}, column ${vm.activeColumn ?? '-'} of 80`);
  return `<svg class="punch-card-svg${vm.dirty ? ' is-dirty' : ''}" viewBox="0 0 ${g.width} ${g.height}" `
    + `role="img" aria-label="${label}">`
    + `<path class="punch-stock" d="${cardOutline(g)}"/>`
    + `<path class="punch-border" d="${cardOutline(g)}"/>`
    + printed + numbers + rowLabels + gridLines(g) + pointer + holes + stamp
    + '</svg>';
}
