// Step debugger and line-printer pacing wired into the punch room model.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRoomModel } from '../../../web/punch/room-model.js';
import { sampleDeckText } from '../../../web/punch/samples.js';

test('submit prepares a paused job; Run prints and reports RC=0000', () => {
  let clock = 0;
  const model = createRoomModel({ now: () => clock });
  model.loadText(sampleDeckText('HELLO'), 'HELLO');
  model.submit();
  let s = model.state();
  assert.equal(s.jobStatus, 'paused');
  assert.equal(s.printerLines, 0);
  assert.equal(s.returnCodeText, 'RC=0000');
  model.run();
  s = model.state();
  assert.equal(s.jobStatus, 'done');
  assert.equal(s.returnCode, 0);
  assert.ok(s.steps > 0);
  assert.ok(model.pending() > 0, 'printout queued for the pacer');
  for (let i = 0; i < 1000 && model.pending(); i += 1) { clock += 100; model.tick(); }
  assert.equal(model.pending(), 0);
  s = model.state();
  assert.equal(s.printerLines, s.printout.length);
  assert.ok(s.printerPages >= 1);
  assert.ok(model.printoutText().includes('FORTRAN IV BATCH'));
  assert.equal(model.printoutSheets().length >= 1, true);
});

test('Step advances one statement and highlights the FORTRAN card', () => {
  const model = createRoomModel();
  model.loadText(sampleDeckText('HELLO'), 'HELLO');
  model.submit();
  const first = model.state().steps;
  model.step();
  const s = model.state();
  assert.equal(s.steps, first + 1);
  assert.ok(s.currentCard > 0);
  assert.ok(s.sourceCard?.text, 'highlighted source card has text');
  assert.equal(typeof s.variables, 'object');
  model.resetPrinter();
  const after = model.state();
  assert.equal(after.jobStatus, 'idle');
  assert.equal(after.printerLines, 0);
  assert.equal(model.pending(), 0);
});

test('running a compile-failure deck keeps the failure RC instead of throwing', () => {
  const model = createRoomModel();
  const lines = [
    '      XNOT A STATEMENT'.padEnd(72, ' ') + '00000001',
    '      END'.padEnd(72, ' ') + '00000002',
  ];
  model.loadText(lines.join('\n') + '\n', 'broken');
  model.submit();
  const state = model.run();
  assert.equal(state.status, 'error');
  assert.equal(model.state().jobStatus, 'error');
  assert.match(model.state().diagnostics, /CARD 1 COL 7:/);
});

test('speed switch drains instantly; scroll offset is preserved for the view', () => {
  const model = createRoomModel();
  model.loadText(sampleDeckText('FIBONACCI'), 'FIBONACCI');
  model.submit();
  model.run();
  model.setSpeed('instant');
  assert.equal(model.state().speed, 'instant');
  assert.equal(model.pending(), 0);
  assert.ok(model.state().printerLines > 0);
  model.setScrollOffset(42);
  assert.equal(model.state().scrollOffset, 42);
});
