// Landscape US Letter vector PDF for the 132-column line printer. DOM-free and clockless.
// Standard /Courier only: no embedded font, no image, ASCII-only output so byte offsets equal
// string offsets. One BT..ET text object per printed line, pass-major for overprint stacks.
export const PAGE_W = 792;              // 11 in landscape, points
export const PAGE_H = 612;              // 8.5 in
export const FONT_PT = 9;
export const CELL_PT = 5.4;             // Courier advance is 0.6 em: 132 * 5.4 = 712.8 pt
export const LINE_PT = 11;
const MARGIN_X = (PAGE_W - COLUMNS_TOTAL()) / 2;
const MARGIN_TOP = 36;
export const LINES_PER_PAGE = Math.floor((PAGE_H - 2 * MARGIN_TOP) / LINE_PT);

function COLUMNS_TOTAL() { return 132 * CELL_PT; }

const num = (n) => String(Number(n.toFixed(2)));
export const escapePdfText = (s) => [...s].map((char) =>
  (char === '(' || char === ')' || char === '\\' ? `\\${char}` : char)).join('');

// Accept a flat string with \f breaks, arrays of strings, cell stacks, a {pages:[...]} report, or a
// bare array of resolveCarriageControl pages ({page, rows:[line]}). Overprint rows share the
// previous row's baseline.
function isPage(item) {
  return item && typeof item === 'object' && !Array.isArray(item) && Array.isArray(item.rows);
}
function normalize(input) {
  if (typeof input === 'string') return input.split('\f').map((page) => page.split('\n'));
  if (input && Array.isArray(input.pages)) return input.pages.map((page) => page.rows ?? []);
  if (input && typeof input === 'object' && Array.isArray(input.rows)) return [input.rows];
  if (!Array.isArray(input)) return [];
  if (input.length > 0 && input.every(isPage)) return input.map((page) => page.rows);
  const isPages = input.every((item) => Array.isArray(item) && item.every(
    (row) => typeof row !== 'string' && (Array.isArray(row) || row?.text !== undefined)));
  if (isPages) return input;
  if (input.every((row) => typeof row === 'string')) {
    return input.reduce((pages, row) => {
      if (row === '\f' || row.includes('\f')) {
        const parts = row.split('\f');
        parts.forEach((part, i) => {
          if (i > 0 || pages.at(-1)?.length) pages.push([]);
          if (part) pages.at(-1).push(part);
        });
      } else if (row !== '') pages.at(-1).push(row);
      return pages;
    }, [[]]);
  }
  return [input];
}

function lineObject(cells, row) {
  const y = PAGE_H - MARGIN_TOP - (row + 1) * LINE_PT + 2;
  const depth = cells.reduce((max, stack) => Math.max(max, stack.length), 0);
  const ops = [];
  for (let k = 0; k < depth; k += 1) {
    let run = '';
    let start = 0;
    const flush = (end) => {
      if (run) ops.push(`1 0 0 1 ${num(MARGIN_X + start * CELL_PT)} ${num(y)} Tm (${escapePdfText(run)}) Tj`);
      run = '';
      start = end + 1;
    };
    cells.forEach((stack, column) => {
      if (stack[k] === undefined) { flush(column); return; }
      if (!run) start = column;
      run += stack[k];
    });
    flush(cells.length - 1);
  }
  return ops.length ? `BT\n/F1 ${FONT_PT} Tf\n${ops.join('\n')}\nET` : '';
}

function stacksOf(row) {
  if (Array.isArray(row)) return row;
  if (row?.stacks) return row.stacks;
  const text = String(row?.text ?? row ?? '');
  return Array.from({ length: 132 }, (_, column) =>
    (column < text.length ? [text[column]] : []));
}

// Print rows are grouped by physical line: ASA '+' (or a repeated `row`) re-strikes the
// previous line, so those passes share a baseline and darken the same cells.
function physicalRows(rows) {
  const out = [];
  let last = null;
  for (const row of rows) {
    const shares = row?.overprint === true || row?.control === '+'
      || (Number.isInteger(row?.row) && row.row === last?.row?.row);
    if (shares && last) {
      last.passes.push(row);
      continue;
    }
    last = { row, passes: [row] };
    out.push(last);
  }
  return out;
}

function mergedStacks(group) {
  const [base, ...rest] = group.passes.map(stacksOf);
  for (const over of rest) {
    over.forEach((stack, column) => {
      if (!stack.length) return;
      base[column] = [...(base[column] ?? []), ...stack];
    });
  }
  return base;
}

export function buildPdf(input) {
  const pagesIn = normalize(input);
  const pages = [];
  for (const page of pagesIn) {
    for (let i = 0; i < page.length; i += LINES_PER_PAGE) pages.push(page.slice(i, i + LINES_PER_PAGE));
  }
  if (!pages.length) pages.push([]);

  const objects = [];
  const pageIds = pages.map((_, i) => 4 + i * 2);
  objects[1] = '<< /Type /Catalog /Pages 2 0 R >>';
  objects[2] = `<< /Type /Pages /Kids [${pageIds.map((id) => `${id} 0 R`).join(' ')}] /Count ${pages.length} >>`;
  objects[3] = '<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>';
  pages.forEach((rows, i) => {
    const content = physicalRows(rows).map((group, index) =>
      lineObject(mergedStacks(group), index)).filter(Boolean).join('\n');
    objects[4 + i * 2] = `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${PAGE_W} ${PAGE_H}] `
      + `/Resources << /Font << /F1 3 0 R >> >> /Contents ${5 + i * 2} 0 R >>`;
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
  for (let i = 0; i < out.length; i += 1) {
    const code = out.charCodeAt(i);
    if (code > 127) throw new Error('PDF output must stay ASCII');
    bytes[i] = code;
  }
  return bytes;
}
