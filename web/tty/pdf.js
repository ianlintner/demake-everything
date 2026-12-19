// PDF writer (D8). DOM-free. Vector text in the PDF standard font Courier (no embedded font, no image):
// one glyph per printed cell, stacked glyphs (overstrikes, the column-72 pile-up) drawn at the same
// position, one text object (BT..ET) per paper line. ASCII only, so byte offsets equal string offsets.
// Written for this repo; no third-party code.

export const PAGE_W = 612;            // US Letter, points
export const PAGE_H = 792;
export const FONT_PT = 12;            // Courier at 12 pt advances 7.2 pt: ten characters to the inch
export const CELL_PT = 7.2;
export const LINE_PT = 12;            // six lines to the inch
const MARGIN_X = (PAGE_W - 72 * CELL_PT) / 2;   // 72 columns centred: 46.8
const MARGIN_TOP = 54;
export const LINES_PER_PAGE = Math.floor((PAGE_H - 2 * MARGIN_TOP) / LINE_PT);

const num = (n) => String(Number(n.toFixed(2)));
const escape = (char) => (char === '(' || char === ')' || char === '\\' ? `\\${char}` : char);

// One text object for a paper line: pass-major, so the k-th glyph of each cell is drawn before the
// (k+1)-th. `cells` is an array of glyph stacks, as in the core's paper view. Empty lines draw nothing.
function lineObject(cells, row) {
  const y = PAGE_H - MARGIN_TOP - (row + 1) * LINE_PT + 3; // baseline a little above the line's bottom
  const depth = cells.reduce((max, stack) => Math.max(max, stack.length), 0);
  const ops = [];
  for (let k = 0; k < depth; k += 1) {
    cells.forEach((stack, column) => {
      if (stack[k] === undefined) return;
      ops.push(`1 0 0 1 ${num(MARGIN_X + column * CELL_PT)} ${num(y)} Tm (${escape(stack[k])}) Tj`);
    });
  }
  return ops.length ? `BT\n/F1 ${FONT_PT} Tf\n${ops.join('\n')}\nET` : '';
}

// lines: array of cell arrays (one per paper line). Returns the file bytes.
export function buildPdf(lines) {
  const pages = [];
  for (let i = 0; i < lines.length; i += LINES_PER_PAGE) pages.push(lines.slice(i, i + LINES_PER_PAGE));
  if (!pages.length) pages.push([]);

  // Object numbers: 1 catalog, 2 page tree, 3 font, then (page, content) pairs.
  const objects = [];
  const pageIds = pages.map((_, i) => 4 + i * 2);
  objects[1] = '<< /Type /Catalog /Pages 2 0 R >>';
  objects[2] = `<< /Type /Pages /Kids [${pageIds.map((id) => `${id} 0 R`).join(' ')}] /Count ${pages.length} >>`;
  objects[3] = '<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>';
  pages.forEach((rows, i) => {
    const content = rows.map((cells, row) => lineObject(cells, row)).filter(Boolean).join('\n');
    objects[4 + i * 2] = `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${PAGE_W} ${PAGE_H}] /Resources << /Font << /F1 3 0 R >> >> /Contents ${5 + i * 2} 0 R >>`;
    objects[5 + i * 2] = `<< /Length ${content.length} >>\nstream\n${content}\nendstream`;
  });

  let out = '%PDF-1.4\n';
  const offsets = [];
  for (let id = 1; id < objects.length; id += 1) {
    offsets[id] = out.length;
    out += `${id} 0 obj\n${objects[id]}\nendobj\n`;
  }
  const xref = out.length;
  const size = objects.length;
  out += `xref\n0 ${size}\n0000000000 65535 f \n`;
  for (let id = 1; id < size; id += 1) out += `${String(offsets[id]).padStart(10, '0')} 00000 n \n`;
  out += `trailer\n<< /Size ${size} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;

  const bytes = new Uint8Array(out.length);
  for (let i = 0; i < out.length; i += 1) bytes[i] = out.charCodeAt(i);
  return bytes;
}
