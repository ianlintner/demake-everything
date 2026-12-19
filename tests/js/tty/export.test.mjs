// Tear-off (D8): the text export is the core's transcript for the torn-off part, byte for byte.
// With DMK_TTY_EXPORT_DIR set, every export is also written there so the Python suite can run the
// `transcript_text` verifier (spec 8.3 limits) over what this test really produced.
import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { createTeletype } from '../../../web/tty/device.js';
import { tearOff, sliceTranscript } from '../../../web/tty/export.js';
import { decodeInput } from './decode.mjs';

const DIR = fileURLToPath(new URL('../../fixtures/tty/', import.meta.url));
const fixture = (name, ext) => readFileSync(`${DIR}${name}.${ext}`, ext === 'in' ? 'utf8' : 'latin1');
const outDir = process.env.DMK_TTY_EXPORT_DIR;
function keep(name, text) {
  if (!outDir) return;
  mkdirSync(outDir, { recursive: true });
  writeFileSync(`${outDir}/${name}.txt`, text, 'latin1');
}

test('sliceTranscript cuts whole paper lines out of a transcript', () => {
  const t = 'ONE\nTWO\rTWO\nTHREE\nOPEN';
  assert.equal(sliceTranscript(t, 0, 1), 'ONE\n');
  assert.equal(sliceTranscript(t, 1, 3), 'TWO\rTWO\nTHREE\n');
  assert.equal(sliceTranscript(t, 3, 3), '');
});

test('tearing a whole fixture exports exactly its golden transcript', () => {
  for (const name of ['banner', 'linefeed', 'overstrike', 'pileup']) {
    const tty = createTeletype();
    tty.receiveText(decodeInput(fixture(name, 'in')));
    const piece = tearOff(tty, 0);
    assert.ok(piece, name);
    assert.equal(piece.text, fixture(name, 'txt'), name);
    keep(`whole-${name}`, piece.text);
  }
});

test('the torn part is the transcript slice from the last tear to the print line', () => {
  const tty = createTeletype();
  tty.receiveText(decodeInput(fixture('overstrike', 'in')));
  const first = tearOff(tty, 0);
  assert.equal(first.text, fixture('overstrike', 'txt'));
  assert.equal(first.from, 0);
  assert.equal(first.to, tty.state().line);

  tty.receiveText(decodeInput(fixture('linefeed', 'in')));
  const second = tearOff(tty, first.to);
  assert.equal(second.text, fixture('linefeed', 'txt'));
  assert.equal(second.from, first.to);
  // Together the two torn parts are the whole transcript.
  assert.equal(first.text + second.text, tty.transcript());
  keep('part-1', first.text);
  keep('part-2', second.text);
});

test('an unfinished line stays on the roll and is not exported', () => {
  const tty = createTeletype();
  tty.receiveText('DONE\r\nHALF');
  const piece = tearOff(tty, 0);
  assert.equal(piece.text, 'DONE\n');
  assert.equal(piece.to, 1);
  assert.equal(piece.lines.length, 1);
  tty.receiveText(' A LINE\r\n');
  const next = tearOff(tty, piece.to);
  assert.equal(next.text, 'HALF A LINE\n');
});

test('nothing to tear returns null', () => {
  const tty = createTeletype();
  assert.equal(tearOff(tty, 0), null);
  tty.receiveText('ABC');
  assert.equal(tearOff(tty, 0), null);
});

test('the export carries the cell stacks the PDF is drawn from', () => {
  const tty = createTeletype();
  tty.receiveText('AB\rXY\r\n');
  const piece = tearOff(tty, 0);
  assert.deepEqual(piece.lines, [[['A', 'X'], ['B', 'Y']]]);
  assert.ok(piece.pdf instanceof Uint8Array);
  assert.equal(new TextDecoder('latin1').decode(piece.pdf.slice(0, 8)), '%PDF-1.4');
});
