// 132-column green-bar fanfold printer core. DOM-free and clockless: the view hands in a canvas-like
// surface and a clock, and this module only computes geometry, ink placements and line pacing.
// Reuses ../tty/ink.js for seeded impressions; that module is never modified here.
import { glyphStyle } from '../tty/ink.js';

export { glyphStyle };

export const COLUMNS = 132;          // chain-printer paper width, cited in SOURCES.md
export const LINES_PER_SECOND = 10;  // 600 LPM at 1x, room-chosen "not verified" rate
export const SPEEDS = Object.freeze({ '1x': 1, '3x': 3, instant: Infinity });

export const CELL_PX = 6;            // 132 * 6 = 792 px of ink across the page
export const LINE_PX = 16;
export const LINES_PER_BAND = 3;     // classic three-line green bar
export const BAND_PX = LINE_PX * LINES_PER_BAND;
export const SPROCKET_W = 18;        // tractor-feed margin, one on each side
export const MARGIN_X = SPROCKET_W + 10;
export const PAPER_W = 2 * MARGIN_X + COLUMNS * CELL_PX;
export const FONT = '12px "Courier New", ui-monospace, monospace';
export const PAPER_COLOR = '#f5f1df';
export const BAND_COLOR = '#dcebcf';
export const HOLE_COLOR = '#3b4038';
export const INK_RGB = [26, 32, 27];
export const PERF_COLOR = '#a9b9a1';
export const BAND_COLORS = Object.freeze([PAPER_COLOR, BAND_COLOR]);

export const paperSize = (lineCount) => ({
  width: PAPER_W,
  height: Math.max(0, lineCount) * LINE_PX + 2 * BAND_PX,
});

// Band parity is keyed to the absolute printed line, so scrolling or tearing never shifts the bars.
export const bandForRow = (row) => Math.floor(row / LINES_PER_BAND) % BAND_COLORS.length;
export const bandColor = (row) => BAND_COLORS[bandForRow(row)];

// Perforation positions in absolute printed-line units, from a flat list of resolved lines.
export function perforationLines(sheets) {
  const out = [];
  let count = 0;
  let lastPage = null;
  for (const sheet of sheets ?? []) {
    const sheetPage = sheet && !Array.isArray(sheet) && sheet.rows ? sheet.page : undefined;
    for (const row of sheet.rows ?? sheet ?? []) {
      const page = row?.page ?? sheetPage;
      if (page !== undefined && lastPage !== null && page !== lastPage) out.push(count);
      if (page !== undefined) lastPage = page;
      count += 1;
    }
  }
  return out;
}

// Turn a resolved record (or plain text) into 132 stacks of glyphs. Overprint passes land in the
// same cell; the '+' carriage control does not advance the paper, so its stack darkens on screen.
export function cellStacks(record, columns = COLUMNS) {
  const text = typeof record === 'string' ? record : String(record?.text ?? '');
  const grid = Array.from({ length: columns }, () => []);
  const base = typeof record === 'string' ? [] : (record.stacks ?? []);
  for (let column = 0; column < Math.min(columns, text.length); column += 1) {
    const ch = text[column];
    if (ch !== ' ') grid[column].push(ch);
  }
  base.slice(0, columns).forEach((stack, column) => {
    grid[column] = [...(Array.isArray(stack) ? stack : [stack])];
  });
  return grid;
}

function flattenSheets(sheets) {
  if (!sheets) return [];
  if (Array.isArray(sheets)) return sheets.flatMap((sheet) => sheet.rows ?? sheet ?? []);
  return sheets.rows ?? [];
}

// canvas: element-like { width, height, getContext('2d') }. sheets: pages of resolved lines or
// flat lines. firstLine: the absolute index of lines[0] for seeded ink. inkAt(line, col, depth).
export function drawFanfold({ canvas, sheets, lines, firstLine = 0, inkAt: ink = glyphStyle,
  seed = 0, level = 1, perforate = true }) {
  const rows = flattenSheets(sheets ?? lines ?? []);
  const perforations = perforationLines(perforate ? sheets : null);
  const { width, height } = paperSize(rows.length);
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d');
  const inkAt = ink === glyphStyle
    ? (line, column, depth) => glyphStyle({ seed, line, column, depth, level })
    : ink;
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = 'source-over';
  ctx.fillStyle = PAPER_COLOR;
  ctx.fillRect(0, 0, width, height);
  // Alternating bands, anchored to the printed line so tearing does not shift them.
  rows.forEach((_, row) => {
    ctx.fillStyle = bandColor(firstLine + row);
    ctx.fillRect(0, BAND_PX + row * LINE_PX, width, LINE_PX);
  });
  if (perforate && perforations.length) {
    ctx.fillStyle = PERF_COLOR;
    perforations.forEach((line) => {
      ctx.fillRect(0, BAND_PX + line * LINE_PX - 1, width, 2);
    });
  }
  // Tractor holes down both margins, one pair per line.
  ctx.fillStyle = HOLE_COLOR;
  for (let row = 0; row < rows.length; row += 1) {
    const y = BAND_PX + row * LINE_PX + LINE_PX / 2;
    ctx.fillRect(SPROCKET_W / 2 - 2, y - 2, 4, 4);
    ctx.fillRect(width - SPROCKET_W / 2 - 2, y - 2, 4, 4);
  }
  ctx.fillStyle = `rgb(${INK_RGB.join(' ')})`;
  ctx.font = FONT;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.globalCompositeOperation = 'multiply'; // overprints darken, as on the screen
  rows.forEach((record, row) => {
    cellStacks(record).forEach((stack, column) => {
      stack.forEach((char, depth) => {
        const { opacity, dy } = inkAt(firstLine + row, column, depth);
        ctx.globalAlpha = opacity;
        ctx.fillText(char, MARGIN_X + column * CELL_PX + CELL_PX / 2,
          BAND_PX + row * LINE_PX + LINE_PX / 2 + dy);
      });
    });
  });
  ctx.globalAlpha = 1;
  const image = ctx.getImageData(0, 0, width, height);
  return { width, height, data: image.data, rows: rows.length };
}

// Line-printer pacer. `now()` returns milliseconds; `emit(line)` prints one resolved line in order.
// enqueuePages accepts pages from resolveCarriageControl or arrays of records/lines.
export function createLinePacer({ now, emit }) {
  if (typeof now !== 'function' || typeof emit !== 'function') throw new TypeError('now and emit are required');
  const queue = [];
  let speedName = '1x';
  let due = null;
  const slotMs = () => (SPEEDS[speedName] === Infinity ? 0 : 1000 / LINES_PER_SECOND / SPEEDS[speedName]);

  function drain() {
    while (queue.length) emit(queue.shift());
    due = null;
  }
  function tick() {
    if (SPEEDS[speedName] === Infinity) { drain(); return; }
    while (queue.length && due !== null && now() >= due - 1e-9) {
      emit(queue.shift());
      due += slotMs();
    }
    if (!queue.length) due = null;
  }
  function enqueuePages(pages) {
    const rows = [];
    for (const page of pages ?? []) rows.push(...(page.rows ?? page ?? []));
    if (!rows.length) return;
    const wasIdle = queue.length === 0;
    queue.push(...rows);
    if (SPEEDS[speedName] === Infinity) { drain(); return; }
    if (wasIdle) due = now() + slotMs();
  }
  function setSpeed(name) {
    if (!Object.hasOwn(SPEEDS, name)) throw new Error(`unknown speed: ${name}`);
    const before = slotMs();
    speedName = name;
    if (SPEEDS[name] === Infinity) { drain(); return; }
    if (queue.length && due !== null && before > 0) {
      const remaining = Math.max(0, due - now()) / before;
      due = now() + remaining * slotMs();
    } else if (queue.length) {
      due = now() + slotMs();
    }
  }
  return {
    enqueuePages,
    tick,
    setSpeed,
    nextDelay() {
      if (!queue.length || due === null) return null;
      return Math.max(0, due - now());
    },
    pending: () => queue.length,
    speed: () => speedName,
    slotMs,
    reset() { queue.length = 0; due = null; },
  };
}
