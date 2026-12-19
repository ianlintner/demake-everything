// PDF writer (D8): vector text in the standard font Courier, one text object per paper line,
// one glyph per printed cell, a valid cross-reference table.
import test from 'node:test';
import assert from 'node:assert/strict';
import { buildPdf, LINES_PER_PAGE, CELL_PT } from '../../../web/tty/pdf.js';

const text = (bytes) => new TextDecoder('latin1').decode(bytes);
const cells = (...passes) => {
  // passes: strings of equal-or-shorter length; the k-th char of each forms the stack of a cell.
  const width = Math.max(...passes.map((p) => p.length));
  return Array.from({ length: width }, (_, i) => passes.map((p) => p[i]).filter((c) => c && c !== ' '));
};
const unescape = (s) => s.replace(/\\([()\\])/g, '$1');

// Independent reader: the glyphs of every BT..ET block, in order, as [x, char].
function textObjects(pdf) {
  const blocks = [...pdf.matchAll(/BT\n([\s\S]*?)\nET/g)].map((m) => m[1]);
  return blocks.map((b) => [...b.matchAll(/1 0 0 1 ([\d.]+) ([\d.]+) Tm \(((?:\\.|[^\\)])*)\) Tj/g)]
    .map((m) => ({ x: Number(m[1]), y: Number(m[2]), char: unescape(m[3]) })));
}

test('the file starts with a PDF header and ends with %%EOF', () => {
  const pdf = text(buildPdf([cells('HELLO')]));
  assert.match(pdf, /^%PDF-1\.4\n/);
  assert.match(pdf, /startxref\n\d+\n%%EOF\n$/);
});

test('the cross-reference table points at every object', () => {
  const pdf = text(buildPdf([cells('ONE'), cells('TWO')]));
  const start = Number(pdf.match(/startxref\n(\d+)\n%%EOF\n$/)[1]);
  assert.equal(pdf.slice(start, start + 4), 'xref');
  const m = pdf.slice(start).match(/^xref\n0 (\d+)\n((?:\d{10} \d{5} [nf] \n)+)trailer\n<<([^>]*)>>/);
  assert.ok(m, 'xref table shape');
  const count = Number(m[1]);
  const entries = m[2].match(/[\s\S]{20}/g);
  assert.equal(entries.length, count);
  assert.equal(entries[0], '0000000000 65535 f \n');
  assert.match(m[3], new RegExp(`/Size ${count}\\b`));
  entries.slice(1).forEach((entry, i) => {
    const offset = Number(entry.slice(0, 10));
    assert.equal(entry.slice(10), ' 00000 n \n');
    assert.ok(pdf.startsWith(`${i + 1} 0 obj\n`, offset), `object ${i + 1} at ${offset}`);
  });
});

test('the font is the standard Courier with no embedded font and no image', () => {
  const pdf = text(buildPdf([cells('X')]));
  assert.match(pdf, /\/BaseFont \/Courier\b/);
  assert.doesNotMatch(pdf, /FontFile|\/Image|\/XObject/);
});

test('each paper line is one text object', () => {
  const lines = [cells('ONE'), cells('TWO', '___'), [], cells('FOUR')];
  const blocks = textObjects(text(buildPdf(lines)));
  assert.equal(blocks.length, lines.length - 1); // the blank line draws nothing
});

test('every printed character is in the file, overstrikes at the same position', () => {
  const lines = [cells('TOTAL', '_____'), cells('SLASHED O', '        /')];
  const blocks = textObjects(text(buildPdf(lines)));
  const printed = lines.map((l) => l.flat().join('')).join('');
  assert.equal(blocks.flat().map((g) => g.char).join('').length, printed.length);
  const at = (block, x) => block.filter((g) => g.x === x).map((g) => g.char);
  const x = (col) => Number((46.8 + col * CELL_PT).toFixed(2));
  assert.deepEqual(at(blocks[0], x(0)), ['T', '_']);
  assert.deepEqual(at(blocks[0], x(4)), ['L', '_']);
  assert.deepEqual(at(blocks[1], x(8)), ['O', '/']);
});

test('a glyph advances ten to the inch: 72 columns fit the page width', () => {
  assert.equal(CELL_PT, 7.2);
  const blocks = textObjects(text(buildPdf([cells('A'.repeat(72))])));
  const xs = blocks[0].map((g) => g.x);
  assert.equal(xs.length, 72);
  assert.ok(xs.at(-1) + CELL_PT <= 612);
  assert.ok(xs[0] >= 0);
});

test('parentheses and backslashes are escaped inside the string', () => {
  const pdf = text(buildPdf([cells('(\\)')]));
  const blocks = textObjects(pdf);
  assert.equal(blocks[0].map((g) => g.char).join(''), '(\\)');
  assert.ok(pdf.includes('(\\() Tj') && pdf.includes('(\\\\) Tj') && pdf.includes('(\\)) Tj'));
});

test('long rolls break into pages of LINES_PER_PAGE lines', () => {
  const lines = Array.from({ length: LINES_PER_PAGE * 2 + 1 }, (_, i) => cells(`LINE ${i}`));
  const pdf = text(buildPdf(lines));
  assert.match(pdf, new RegExp(`/Count 3\\b`));
  assert.equal((pdf.match(/\/Type \/Page\b/g) ?? []).length, 3);
  assert.equal(textObjects(pdf).length, lines.length);
});

test('an empty roll still makes a one-page file', () => {
  const pdf = text(buildPdf([]));
  assert.match(pdf, /\/Count 1\b/);
});

test('the output is plain ASCII', () => {
  const bytes = buildPdf([cells('OVER', '____')]);
  assert.ok(bytes.every((b) => b < 0x80));
});
