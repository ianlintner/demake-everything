// Landscape 132-column vector PDF: header, byte-exact xref, page geometry and escaping.
import test from 'node:test';
import assert from 'node:assert/strict';
import { buildPdf, PAGE_W, PAGE_H, CELL_PT, FONT_PT, LINES_PER_PAGE, escapePdfText } from '../../../web/punch/pdf.js';
import { createRoomModel } from '../../../web/punch/room-model.js';
import { sampleDeckText } from '../../../web/punch/samples.js';

const text = (bytes) => Buffer.from(bytes).toString('latin1');

function checkXref(pdf) {
  const s = text(pdf);
  const start = Number(s.match(/startxref\n(\d+)/)[1]);
  assert.equal(s.slice(start, start + 4), 'xref');
  const count = Number(s.slice(start + 5).match(/^0 (\d+)/)[1]);
  for (let id = 1; id < count; id += 1) {
    const row = s.slice(start).split('\n')[2 + id];
    const offset = Number(row.slice(0, 10));
    assert.equal(s.slice(offset, offset + `${id} 0 obj`.length), `${id} 0 obj`, `object ${id} at its xref offset`);
  }
  return { s, count, start };
}

test('header, trailer and exact xref offsets', () => {
  const pdf = buildPdf([['HELLO']]);
  const s = text(pdf);
  assert.ok(s.startsWith('%PDF-1.4\n'));
  assert.ok(s.includes('/BaseFont /Courier'));
  assert.ok(!s.includes('/FontFile'), 'no embedded font');
  assert.ok(s.endsWith('%%EOF\n'));
  const { count } = checkXref(pdf);
  assert.equal(count, 6); // free entry, catalog, pages, font, page, content
  assert.equal(pdf.length, s.length, 'ASCII only: byte offsets equal string offsets');
});

test('landscape letter MediaBox fits all 132 columns', () => {
  assert.equal(PAGE_W, 792);
  assert.equal(PAGE_H, 612);
  assert.equal(FONT_PT, 9);
  assert.ok(CELL_PT * 132 < PAGE_W - 40);
  assert.ok(CELL_PT * 132 > 700);
  const s = text(buildPdf([['A'.repeat(132)]]));
  assert.ok(s.includes('/MediaBox [0 0 792 612]'));
  assert.ok(s.includes('BT\n/F1 9 Tf'), 'one text object per line');
  assert.ok(s.includes('(A) Tj'));
  // The last column starts inside the page, and Courier's advance keeps it inside too.
  const x = Number(s.match(/1 0 0 1 ([\d.]+) [\d.]+ Tm/)[1]);
  assert.ok(x + CELL_PT < 792 - 20, `last cell at ${x}`);
  assert.match(s, /\nET\nendstream/);
});

test('parentheses and backslashes are escaped, other ASCII passes through', () => {
  assert.equal(escapePdfText('a(b)\\c)'), 'a\\(b\\)\\\\c\\)');
  const row = 'a(b)\\c)';
  const pdf = buildPdf([row]);
  const s = text(pdf);
  assert.ok(s.includes(`(${escapePdfText(row)}) Tj`));
  checkXref(pdf);
});

test('form-feed makes a new page, and page breaks use real offsets', () => {
  const rows = Array.from({ length: 12 }, (_, i) => `${'page one line '.repeat(9)}${i}`);
  const input = `${rows.join('\n')}\fSTART OF PAGE TWO`;
  const pdf = buildPdf(input);
  const { s, count } = checkXref(pdf);
  assert.equal(count, 8); // two pages: 3 + 2 * 2 objects
  assert.equal((s.match(/\/Type \/Page /g) ?? []).length, 2);
  assert.equal(s.match(/\/Count (\d+)/)[1], '2');
  for (const line of [...rows, 'START OF PAGE TWO']) {
    assert.ok(s.includes(`(${line.trimEnd()}) Tj`), `printed line present: ${line.slice(0, 20)}`);
  }
});

test('overprint cells draw every pass at the same position', () => {
  const cells = Array.from({ length: 132 }, () => []);
  cells[3] = ['A', '=', '_'];
  const s = text(buildPdf([[cells]]));
  const tm = s.match(/1 0 0 1 [\d.]+ [\d.]+ Tm/g);
  assert.equal(tm.length, 3);
  assert.equal(new Set(tm).size, 1, 'all three passes share the same cell position');
  assert.ok(s.includes('(A) Tj') && s.includes('(=) Tj') && s.includes('(_) Tj'));
  checkXref(buildPdf([[cells]]));
});

test('bare resolveCarriageControl pages render their text, not stringified objects', () => {
  // This is the exact shape printoutSheets() hands to buildPdf from the page.
  const pages = [
    { page: 1, rows: [{ page: 1, row: 1, control: '1', text: 'JOB FORTRAN IV BATCH' }] },
    { page: 2, rows: [{ page: 2, row: 1, control: '1', text: 'HELLO WORLD' },
      { page: 2, row: 2, control: '+', text: 'UNDERLINE' }] },
  ];
  const pdf = buildPdf(pages);
  const s = text(pdf);
  assert.ok(!s.includes('[object Object]'));
  assert.ok(s.includes('(JOB FORTRAN IV BATCH) Tj'));
  assert.ok(s.includes('(HELLO WORLD) Tj'));
  assert.ok(s.includes('(UNDERLINE) Tj'));
  checkXref(pdf);
});

test('bare pages from a real job also render their printed lines', () => {
  const model = createRoomModel();
  model.loadText(sampleDeckText('HELLO'), 'HELLO');
  model.submit();
  model.setSpeed('instant');
  model.run();
  const s = text(buildPdf(model.printoutSheets()));
  assert.ok(!s.includes('[object Object]'));
  assert.ok(s.includes('FORTRAN IV BATCH'));
  assert.ok(s.includes('RC=0000'));
  checkXref(buildPdf(model.printoutSheets()));
});

test('lines per page is bounded and long listings paginate', () => {
  const lines = Array.from({ length: LINES_PER_PAGE * 2 + 3 }, (_, i) => `line ${i}`);
  const s = text(buildPdf(lines));
  assert.equal(s.match(/\/Count (\d+)/)[1], '3');
  checkXref(buildPdf(lines));
});
