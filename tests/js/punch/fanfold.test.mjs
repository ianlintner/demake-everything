// 132-column green-bar fanfold geometry, ink and pacing. Core is DOM-free and clockless;
// the canvas and clock here are fakes, so the tests run in plain Node.
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  COLUMNS, LINES_PER_BAND, CELL_PX, LINE_PX, BAND_PX, MARGIN_X, SPROCKET_W,
  FONT, PAPER_W, paperSize, bandForRow, bandColor, perforationLines, cellStacks,
  drawFanfold, createLinePacer, LINES_PER_SECOND, SPEEDS,
} from '../../../web/punch/fanfold.js';
import { createRibbon, glyphStyle } from '../../../web/tty/ink.js';

// Minimal canvas: records fillRect/fillText calls instead of painting pixels.
function fakeCanvas() {
  const calls = { rect: [], text: [], font: null, alpha: 1, composite: null };
  const ctx = {
    set font(v) { calls.font = v; }, get font() { return calls.font; },
    set globalAlpha(v) { calls.alpha = v; }, get globalAlpha() { return calls.alpha; },
    set globalCompositeOperation(v) { calls.composite = v; }, get globalCompositeOperation() { return calls.composite; },
    fillStyle: '', textAlign: '', textBaseline: '',
    fillRect(...args) { calls.rect.push([...args, this.fillStyle]); },
    fillText(...args) { calls.text.push([...args, calls.alpha]); },
    getImageData(x, y, w, h) { return { data: new Uint8ClampedArray(w * h * 4) }; },
  };
  return { width: 0, height: 0, getContext: () => ctx, calls };
}

const inkAt = (line, column, depth) => glyphStyle({ seed: 7, line, column, depth, level: 1 });
const textLines = ['A'.repeat(132), 'B'.repeat(132)];

test('132 columns fit between the tractor-feed margins', () => {
  assert.equal(COLUMNS, 132);
  assert.equal(CELL_PX * COLUMNS, 792);
  assert.equal(MARGIN_X, SPROCKET_W + 10);
  assert.equal(PAPER_W, 2 * MARGIN_X + COLUMNS * CELL_PX);
  assert.equal(paperSize(7).width, PAPER_W);
  assert.equal(paperSize(7).height, 7 * LINE_PX + 2 * LINES_PER_BAND * LINE_PX);
});

test('green-bar bands alternate every three lines', () => {
  assert.equal(LINES_PER_BAND, 3);
  assert.deepEqual([0, 1, 2, 3, 4, 5, 6].map(bandForRow), [0, 0, 0, 1, 1, 1, 0]);
  assert.notEqual(bandColor(0), bandColor(3));
  const canvas = fakeCanvas();
  drawFanfold({ canvas, lines: textLines, firstLine: 0, inkAt });
  const bands = canvas.calls.rect.filter((r) => String(r[4]).startsWith('#'));
  assert.ok(bands.length >= 3, 'one pale band per three lines');
  assert.equal(canvas.calls.font, FONT);
});

test('sprocket holes are painted in both margins and ink is seeded', () => {
  const canvas = fakeCanvas();
  drawFanfold({ canvas, lines: ['X'.padEnd(COLUMNS)], firstLine: 12, inkAt });
  assert.ok(canvas.calls.rect.some((r) => r[0] < MARGIN_X), 'left tractor holes');
  assert.ok(canvas.calls.rect.some((r) => r[0] > MARGIN_X + COLUMNS * CELL_PX), 'right margin too');
  const chars = canvas.calls.text;
  assert.equal(chars.length, 1);
  assert.equal(chars[0][0], 'X');
  const again = fakeCanvas();
  drawFanfold({ canvas: again, lines: ['X'.padEnd(COLUMNS)], firstLine: 12, inkAt });
  assert.equal(again.calls.text[0][3], canvas.calls.text[0][3], 'seeded opacity is stable');
});

test('overprint stacks darken: three passes of + control are all drawn', () => {
  const stacks = Array.from({ length: COLUMNS }, () => []);
  stacks[0] = ['=', '|', '+'];
  stacks[1] = ['A'];
  const canvas = fakeCanvas();
  drawFanfold({ canvas, lines: [{ text: '', stacks }], firstLine: 0, inkAt });
  const atZero = canvas.calls.text.filter((c) => c[1] === MARGIN_X + CELL_PX / 2);
  assert.equal(atZero.length, 3);
  assert.deepEqual(atZero.map((c) => c[0]), ['=', '|', '+']);
  assert.ok(atZero[0][3] !== undefined, 'each pass has seeded ink');
  const ribbon = createRibbon();
  ribbon.strike();
  assert.ok(ribbon.level() < 1);
});

test('perforation dividers appear between form-feed pages', () => {
  const sheets = [
    { rows: [{ page: 1, row: 1, control: ' ', text: 'first', overprint: false }] },
    { rows: [{ page: 2, row: 1, control: '1', text: 'second', overprint: false }] },
  ];
  assert.deepEqual(perforationLines(sheets), [1]);
  const canvas = fakeCanvas();
  drawFanfold({ canvas, sheets, firstLine: 0, inkAt });
  assert.ok(canvas.calls.rect.some((r) => r[1] === LINES_PER_BAND * LINE_PX + LINE_PX - 1), 'perforation painted');
  const cells = cellStacks(sheets[1].rows[0]);
  assert.equal(cells.length, COLUMNS);
  assert.equal(cells[0][0], 's');
});

test('bare {page, rows} sheets keep page boundaries and paint perforations', () => {
  const sheets = [
    { page: 1, rows: ['first line', 'second line'] },
    { page: 2, rows: ['third line', 'fourth line'] },
  ];
  assert.deepEqual(perforationLines(sheets), [2]);
  const canvas = fakeCanvas();
  drawFanfold({ canvas, sheets, firstLine: 0, inkAt });
  const perfY = BAND_PX + 2 * LINE_PX - 1;
  assert.ok(canvas.calls.rect.some((r) => r[1] === perfY), 'perforation at the flattened page boundary');
  const third = canvas.calls.text.find((c) => c[0] === 't' && c[1] === MARGIN_X + CELL_PX / 2);
  assert.ok(third, 'second page text drawn');
  assert.ok(third[2] > BAND_PX + 2 * LINE_PX, 'second page starts below the first');
});

test('perforations also track page changes inside one sheet', () => {
  const sheets = [{ page: 1, rows: [
    { page: 1, row: 1, control: ' ', text: 'one' },
    { page: 2, row: 1, control: '1', text: 'two' },
  ] }];
  assert.deepEqual(perforationLines(sheets), [1]);
  const canvas = fakeCanvas();
  drawFanfold({ canvas, sheets, inkAt });
  assert.ok(canvas.calls.rect.some((r) => r[1] === BAND_PX + LINE_PX - 1));
});

test('pacer prints 1x at the chosen LPM and 3x three times faster', () => {
  let clock = 0;
  const out = [];
  const pacer = createLinePacer({ now: () => clock, emit: (line) => out.push(line) });
  assert.equal(LINES_PER_SECOND, 10);
  assert.deepEqual(SPEEDS, { '1x': 1, '3x': 3, instant: Infinity });
  pacer.enqueuePages([{ rows: [1, 2, 3].map((n) => ({ page: 1, row: n, control: ' ', text: String(n) })) }]);
  assert.equal(pacer.pending(), 3);
  assert.equal(pacer.speed(), '1x');
  pacer.tick();
  assert.equal(out.length, 0, 'first slot has not elapsed');
  clock = 100;
  pacer.tick();
  assert.deepEqual(out.map((l) => l.text), ['1']);
  clock = 200;
  pacer.tick();
  assert.equal(out.length, 2);
  clock = 201;
  pacer.tick();
  assert.equal(out.length, 2);
  clock = 300;
  pacer.tick();
  assert.equal(out.length, 3);
  assert.equal(pacer.pending(), 0);
  assert.equal(pacer.nextDelay(), null);

  clock = 1000;
  pacer.setSpeed('3x');
  pacer.enqueuePages([{ rows: [{ page: 1, row: 1, control: ' ', text: 'fast' }] }]);
  assert.equal(Math.round(pacer.nextDelay()), 33);
  clock = 1034;
  pacer.tick();
  assert.equal(out.at(-1).text, 'fast');
});

test('instant drains immediately; speed changes mid-job keep remaining work', () => {
  let clock = 0;
  const out = [];
  const pacer = createLinePacer({ now: () => clock, emit: (line) => out.push(line) });
  const rows = [1, 2, 3, 4].map((n) => ({ page: 1, row: n, control: ' ', text: String(n) }));
  pacer.enqueuePages([{ rows }]);
  clock = 100;
  pacer.tick(); // '1' printed
  assert.equal(out.length, 1);
  pacer.setSpeed('instant');
  assert.equal(out.length, 4, 'instant drains the rest without a tick');
  assert.equal(pacer.pending(), 0);
  assert.equal(pacer.nextDelay(), null);

  clock = 5000;
  pacer.setSpeed('1x');
  pacer.enqueuePages([{ rows: [{ page: 1, row: 1, control: ' ', text: 'N' }] }]);
  assert.equal(out.length, 4);
  clock = 5100;
  pacer.tick();
  assert.equal(out.at(-1).text, 'N');
  pacer.reset();
  assert.equal(pacer.pending(), 0);
  pacer.tick();
  assert.equal(out.length, 5, 'reset drops queued work');
});
