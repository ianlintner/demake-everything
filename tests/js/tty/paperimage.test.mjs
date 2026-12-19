// Paper picture (D8): the torn paper drawn like the screen, from a canvas-like context.
// A recording fake stands in for the canvas; the browser check decodes the real PNG.
import test from 'node:test';
import assert from 'node:assert/strict';
import { drawPaper, paperSize, PAPER_WIDTH, MARGIN_Y } from '../../../web/tty/paperimage.js';
import { LINE_PX } from '../../../web/tty/scroll.js';

function fakeCanvas() {
  const calls = [];
  const ctx = {
    calls,
    set fillStyle(v) { calls.push(['fillStyle', v]); },
    set globalAlpha(v) { this.alpha = v; },
    set font(v) { this.fontValue = v; },
    set textAlign(v) { this.align = v; },
    set textBaseline(v) { this.baseline = v; },
    set globalCompositeOperation(v) { this.blend = v; },
    fillRect: (...a) => calls.push(['fillRect', ...a]),
    fillText(char, x, y) { calls.push(['fillText', char, x, y, this.alpha]); },
    getImageData: (x, y, w, h) => ({ width: w, height: h, data: new Uint8ClampedArray(w * h * 4).fill(255) }),
  };
  const canvas = { width: 0, height: 0, getContext: () => ctx };
  return { canvas, ctx };
}

const lines = [[['A', 'X'], ['B']], [], [['C']]]; // line 0: overstrike in column 0

test('the picture is the paper width and one line height per line, plus a margin', () => {
  assert.deepEqual(paperSize(3), { width: PAPER_WIDTH, height: 3 * LINE_PX + 2 * MARGIN_Y });
  assert.equal(PAPER_WIDTH, 760);
});

test('every glyph in every cell is drawn once, stacked glyphs in the same place', () => {
  const { canvas, ctx } = fakeCanvas();
  drawPaper({ canvas, lines, firstLine: 10, inkAt: () => ({ opacity: 0.5, dy: 0 }) });
  const texts = ctx.calls.filter((c) => c[0] === 'fillText');
  assert.deepEqual(texts.map((c) => c[1]), ['A', 'X', 'B', 'C']);
  assert.equal(texts[0][2], texts[1][2]); // same x
  assert.equal(texts[0][3], texts[1][3]); // same y
  assert.equal(texts[2][2], texts[0][2] + 10); // next column, one cell on
  assert.ok(texts[3][3] > texts[0][3]); // line 2 is lower
});

test('the ink comes from the same seeded lookup the screen uses', () => {
  const { canvas, ctx } = fakeCanvas();
  const asked = [];
  drawPaper({
    canvas, lines, firstLine: 10,
    inkAt: (line, column, depth) => { asked.push([line, column, depth]); return { opacity: 0.1 * (depth + 1), dy: 1 }; },
  });
  assert.deepEqual(asked, [[10, 0, 0], [10, 0, 1], [10, 1, 0], [12, 0, 0]]);
  const texts = ctx.calls.filter((c) => c[0] === 'fillText');
  assert.deepEqual(texts.map((c) => c[4]), [0.1, 0.2, 0.1, 0.1]);
  // dy of 1 moves the glyph one pixel down relative to dy of 0.
  const flat = fakeCanvas();
  drawPaper({ canvas: flat.canvas, lines, firstLine: 10, inkAt: () => ({ opacity: 1, dy: 0 }) });
  assert.equal(texts[0][3] - flat.ctx.calls.find((c) => c[0] === 'fillText')[3], 1);
});

test('the canvas is sized to the paper and the pixels come back as RGBA', () => {
  const { canvas } = fakeCanvas();
  const image = drawPaper({ canvas, lines, firstLine: 0, inkAt: () => ({ opacity: 1, dy: 0 }) });
  assert.equal(canvas.width, PAPER_WIDTH);
  assert.equal(canvas.height, 3 * LINE_PX + 2 * MARGIN_Y);
  assert.equal(image.width, PAPER_WIDTH);
  assert.equal(image.height, canvas.height);
  assert.equal(image.data.length, image.width * image.height * 4);
});
