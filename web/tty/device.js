// Teleprinter device core (D1, D4). DOM-free and clockless: codes go in, state and paper come out.
// Pacing, the print head and the view live in other modules and read this one.
//
// Paper model: each paper line is an array of cells; a cell is the stack of glyphs struck in that
// column, oldest first. Carriage return without a line feed lets the next pass strike the same cells,
// and a character arriving at or past the right margin strikes column 72 again (pile-up).
//
// Transcript (`tty-text`): LF ends a paper line; the k-th glyph of every cell forms pass k of the
// line; passes after the first are preceded by CR and carry spaces where they print nothing.
import {
  BEL, LF, CR, SPACE, DC1, DC2, DC3, DC4, foldCode, isPrintable,
} from './charset.js';

export { foldCode } from './charset.js';
export const COLUMNS = 72;

function renderLine(cells) {
  const depth = cells.reduce((max, stack) => Math.max(max, stack.length), 0);
  const passes = [];
  for (let k = 0; k < Math.max(depth, 1); k += 1) {
    passes.push(cells.map((stack) => stack[k] ?? ' ').join('').replace(/ +$/, ''));
  }
  return passes.join('\r');
}

// options.tape: optional { punch(code), readerStart(), readerStop() }. The core only calls the hooks;
// what a tape does is the tape module's business.
export function createTeletype({ tape = null } = {}) {
  let lines;
  let column;
  let shift;
  let punchOn;
  let readerOn;
  let bells;
  let printed;
  let pileups;

  function reset() {
    lines = [[]];
    column = 0;
    shift = false;
    punchOn = false;
    readerOn = false;
    bells = 0;
    printed = 0;
    pileups = 0;
  }
  reset();

  const current = () => lines[lines.length - 1];

  function strike(code) {
    const events = [];
    const pileup = column >= COLUMNS;
    const at = Math.min(column, COLUMNS - 1);
    const cells = current();
    while (cells.length <= at) cells.push([]);
    const char = String.fromCharCode(code);
    cells[at].push(char);
    printed += 1;
    if (pileup) pileups += 1;
    column = Math.min(column + 1, COLUMNS);
    events.push({ type: 'print', line: lines.length - 1, column: at, char, pileup });
    return events;
  }

  function receive(rawCode) {
    if (!Number.isInteger(rawCode) || rawCode < 0 || rawCode > 0xff) return [];
    const code = rawCode & 0x7f; // the eighth bit is parity
    const events = [];
    const line = lines.length - 1;

    if (code === DC2) { punchOn = true; return events; }
    if (code === DC4) { punchOn = false; return events; }
    if (code === DC1) { readerOn = true; tape?.readerStart?.(); return events; }
    if (code === DC3) { readerOn = false; tape?.readerStop?.(); return events; }
    if (punchOn) tape?.punch?.(code);

    if (code === BEL) {
      bells += 1;
      events.push({ type: 'bell' });
    } else if (code === LF) {
      lines.push([]);
      events.push({ type: 'line_feed', line: lines.length - 1 });
    } else if (code === CR) {
      const from = column;
      column = 0;
      events.push({ type: 'carriage_return', line, from });
    } else if (code === SPACE) {
      const at = column;
      column = Math.min(column + 1, COLUMNS);
      events.push({ type: 'space', line, column: Math.min(at, COLUMNS - 1) });
    } else {
      const glyph = foldCode(code);
      if (isPrintable(glyph)) events.push(...strike(glyph));
    }
    return events;
  }

  function receiveText(text) {
    const events = [];
    for (const ch of text) events.push(...receive(ch.codePointAt(0)));
    return events;
  }

  function transcript() {
    let out = '';
    lines.forEach((cells, i) => {
      const open = i === lines.length - 1;
      if (open && cells.length === 0) return;
      out += renderLine(cells) + (open ? '' : '\n');
    });
    return out;
  }

  function paper() {
    return lines.map((cells, i) => ({
      cells: cells.map((stack) => [...stack]),
      open: i === lines.length - 1,
    }));
  }

  function state() {
    return {
      columns: COLUMNS,
      column,
      line: lines.length - 1,
      shift,
      punch: punchOn,
      reader: readerOn,
      bells,
      printed,
      pileups,
    };
  }

  function setShift(on) { shift = Boolean(on); }

  return { receive, receiveText, transcript, paper, state, setShift, reset };
}
