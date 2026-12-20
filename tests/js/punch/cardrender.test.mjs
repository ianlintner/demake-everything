// Tests for the pure 5081 card geometry and view helpers (web/punch/cardrender.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  CARD_SVG_WIDTH, CARD_SVG_HEIGHT, CARD_INSET, CARD_GRID_TOP, CARD_GRID_BOTTOM,
  CARD_ROW_LABELS, CARD_COLUMN_LABELS, CARD_CORNER_CUT,
  cardGeometry, formatColumnNumber, columnX, rowY, buildCardViewModel,
  renderCardSvg, interpretLine, sourceEditorRuler,
} from '../../../web/punch/cardrender.js';
import { createCard, createDeck } from '../../../web/punch/carddeck.js';

test('geometry is an 80 by 12 crisp grid inside a cream card', () => {
  const g = cardGeometry();
  assert.equal(g.columns, 80);
  assert.equal(g.rows, CARD_ROW_LABELS.length);
  assert.equal(g.rows, 12);
  assert.deepEqual(CARD_ROW_LABELS, [12, 11, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
  assert.equal(g.width, CARD_SVG_WIDTH);
  assert.equal(g.height, CARD_SVG_HEIGHT);
  assert.equal(g.left, CARD_INSET);
  assert.equal(g.right, CARD_SVG_WIDTH - CARD_INSET);
  assert.equal(g.cellWidth > 0, true);
  assert.equal(g.cellHeight > 0, true);
  assert.equal(g.top, CARD_GRID_TOP);
  assert.equal(g.bottom, CARD_GRID_BOTTOM);
  assert.equal(g.cornerCut, CARD_CORNER_CUT);
  // Column centres stay strictly inside the card and are evenly spaced.
  assert.equal(columnX(1) < columnX(80), true);
  assert.equal(columnX(80) < g.right, true);
  const step = columnX(2) - columnX(1);
  for (let c = 1; c <= 80; c += 1) {
    assert.ok(Math.abs(columnX(c) - (columnX(1) + step * (c - 1))) < 1e-9, `column ${c}`);
  }
  // Row centres run top to bottom in physical order.
  for (let r = 1; r < CARD_ROW_LABELS.length; r += 1) {
    assert.ok(rowY(CARD_ROW_LABELS[r]) > rowY(CARD_ROW_LABELS[r - 1]));
  }
  assert.throws(() => columnX(0), /column/);
  assert.throws(() => columnX(81), /column/);
  assert.throws(() => rowY(10), /row/);
});

test('column numbers and interpreted text align with the 80 columns', () => {
  assert.equal(CARD_COLUMN_LABELS.length, 80);
  assert.equal(CARD_COLUMN_LABELS[0], '1');
  assert.equal(CARD_COLUMN_LABELS[79], '80');
  assert.equal(formatColumnNumber(1), '1');
  assert.equal(formatColumnNumber(80), '80');
  assert.throws(() => formatColumnNumber(0), /column/);
  const card = createCard({ id: 1, text: 'HELLO WORLD' });
  assert.equal(interpretLine(card), card.text);
  assert.equal(interpretLine(card).length, 80);
});

test('view model marks holes, pointer, dirty stamp and the corner cut', () => {
  const deck = createDeck();
  deck.feed();
  deck.typeChar('A');
  deck.typeChar('1');
  deck.skip(5);
  const state = deck.state();
  const card = deck.current();
  const vm = buildCardViewModel(card, state);
  assert.equal(vm.cardId, card.id);
  assert.equal(vm.activeColumn, state.columnOneBased);
  assert.equal(vm.dirty, false);
  assert.equal(vm.cornerCut, 'upper-left');
  assert.equal(vm.holes.length, card.punches.reduce((n, rows) => n + rows.length, 0));
  assert.equal(vm.holes.every((h) => card.punches[h.column - 1].includes(h.row)), true);
  const a = vm.holes.find((h) => h.column === 1 && h.row === 12);
  assert.deepEqual(a, { column: 1, row: 12, x: columnX(1), y: rowY(12), character: 'A' });
  const one = vm.holes.find((h) => h.column === 2 && h.row === 1);
  assert.equal(one.character, '1');
  assert.equal(vm.holes.filter((h) => h.column === 3).length, 0);
  assert.equal(vm.holes.every((h) => h.x >= cardGeometry().left && h.x <= cardGeometry().right), true);
  deck.backspace();
  const spoiled = buildCardViewModel(deck.current(), deck.state());
  assert.equal(spoiled.dirty, true);
  assert.equal(spoiled.stamp, 'SPOILED');
});

test('the renderer validates ids and pointer columns before writing SVG attributes', () => {
  const card = createCard({ id: 7, text: 'OK' });
  const svg = renderCardSvg(card, { columnOneBased: 1 }, { ariaLabel: 'card "7" <ok>' });
  assert.match(svg, /aria-label="card &quot;7&quot; &lt;ok&gt;"/);
  assert.doesNotMatch(svg, /<script|onload=/);
  for (const column of [0, 81, 1.5, '1" onload="evil()', NaN]) {
    assert.throws(() => buildCardViewModel(card, { columnOneBased: column }), /column/, String(column));
  }
  for (const id of [0, -1, 1.5, '1"', NaN]) {
    assert.throws(() => buildCardViewModel({ ...card, id }), /card id/, String(id));
  }
  // A missing pointer is allowed (null means no card in the punch).
  assert.doesNotMatch(renderCardSvg(card), /punch-pointer/);
});

test('the source editor ruler names the fixed Fortran fields', () => {
  const ruler = sourceEditorRuler();
  assert.equal(ruler.length, 80);
  assert.equal(ruler.slice(0, 5), 'LLLLL');
  assert.equal(ruler[5], '|');
  assert.equal(ruler.slice(6, 72), 'S'.repeat(66));
  assert.equal(ruler.slice(72, 80), '12345678');
  assert.equal(ruler.includes('L'), true);
  assert.equal(ruler.includes('S'), true);
});

test('the SVG has a cut corner, crisp holes, pointer, stamp and no external assets', () => {
  const deck = createDeck();
  deck.feed();
  deck.typeChar('A');
  deck.backspace();
  const svg = renderCardSvg(deck.current(), deck.state());
  assert.match(svg, /^<svg class="punch-card-svg is-dirty"/);
  // The corner cut starts at CARD_INSET - CARD_CORNER_CUT, not a magic "2".
  assert.match(svg, new RegExp(`class="punch-stock" d="M${CARD_INSET - CARD_CORNER_CUT},0`));
  assert.match(svg, /data-row="12" data-col="1"/);
  assert.match(svg, /class="punch-pointer dirty" data-col="1"/);
  assert.match(svg, /class="punch-stamp"[^>]*>SPOILED<\/text>/);
  assert.equal(svg.includes('12'), true);
  assert.equal(svg.includes('80'), true);
  assert.doesNotMatch(svg, /<(image|use|foreignObject)\b|href=|@font-face|http:\/\/|https:\/\//);
  const clean = renderCardSvg(createCard({ id: 2, text: 'HI' }), { columnOneBased: 3 });
  assert.doesNotMatch(clean, /punch-stamp/);
  assert.match(clean, /class="punch-pointer " data-col="3"/);
  assert.equal((clean.match(/class="punch-print"/g) ?? []).length, 80);
  assert.equal((clean.match(/class="punch-colnum"/g) ?? []).length, 80);
});
