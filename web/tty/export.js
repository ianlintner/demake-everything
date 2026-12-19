// Tear-off (D8), DOM-free: cut the part of the roll printed since the last tear out of the core.
// The text is the core's own transcript for those lines, untouched. A line the carriage is still on
// (no line feed yet) is not torn; it stays on the roll and goes with the next tear.
import { buildPdf } from './pdf.js';

// Whole paper lines [from, to) of a `tty-text` transcript. LF ends a line, so splitting on it indexes them.
export function sliceTranscript(transcript, from, to) {
  const complete = transcript.split('\n').slice(0, -1); // the last piece is the open line, or empty
  return complete.slice(from, to).map((line) => `${line}\n`).join('');
}

// tty: the device core. from: first line index still on the roll. Returns null when no line is complete.
// Otherwise { from, to, text, lines, pdf }: lines [from, to) were torn; `lines` are their cell stacks.
export function tearOff(tty, from) {
  const to = tty.state().line;
  if (to <= from) return null;
  const lines = tty.paper().slice(from, to).map((line) => line.cells);
  return { from, to, text: sliceTranscript(tty.transcript(), from, to), lines, pdf: buildPdf(lines) };
}
