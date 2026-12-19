// Unit tests for the print head plan (web/tty/head.js): where the head goes and how long it takes.
import test from 'node:test';
import assert from 'node:assert/strict';
import { headMove, MIN_SWEEP_MS, MAX_SWEEP_MS } from '../../../web/tty/head.js';

const live = { slotMs: 100, reducedMotion: false };

test('a printed character moves the head one cell right over one character slot', () => {
  const move = headMove({ type: 'print', line: 0, column: 4, char: 'A', pileup: false }, live);
  assert.deepEqual(move, { column: 5, durationMs: 100 });
});

test('a space moves the head one cell right too', () => {
  assert.deepEqual(headMove({ type: 'space', line: 0, column: 9 }, live), { column: 10, durationMs: 100 });
});

test('a pile-up at the margin keeps the head at the end of the line', () => {
  const move = headMove({ type: 'print', line: 0, column: 71, char: 'X', pileup: true }, live);
  assert.deepEqual(move, { column: 72, durationMs: 0 });
});

test('a carriage return sweeps the head back to column 0, longer for a longer line', () => {
  const short = headMove({ type: 'carriage_return', line: 0, from: 5 }, live);
  const long = headMove({ type: 'carriage_return', line: 0, from: 70 }, live);
  assert.equal(short.column, 0);
  assert.equal(long.column, 0);
  assert.ok(short.durationMs >= MIN_SWEEP_MS);
  assert.ok(long.durationMs > short.durationMs);
  assert.ok(long.durationMs <= MAX_SWEEP_MS);
});

test('a carriage return at column 0 has nothing to sweep', () => {
  assert.deepEqual(headMove({ type: 'carriage_return', line: 0, from: 0 }, live), { column: 0, durationMs: 0 });
});

test('at instant speed (slot 0) the head does not animate', () => {
  const opts = { slotMs: 0, reducedMotion: false };
  assert.deepEqual(headMove({ type: 'print', line: 0, column: 0, char: 'A', pileup: false }, opts), { column: 1, durationMs: 0 });
  assert.equal(headMove({ type: 'carriage_return', line: 0, from: 40 }, opts).durationMs, 0);
});

test('with reduced motion the head jumps: duration is always 0', () => {
  const opts = { slotMs: 100, reducedMotion: true };
  assert.deepEqual(headMove({ type: 'print', line: 0, column: 4, char: 'A', pileup: false }, opts), { column: 5, durationMs: 0 });
  assert.deepEqual(headMove({ type: 'carriage_return', line: 0, from: 50 }, opts), { column: 0, durationMs: 0 });
});

test('events that do not move the head give null', () => {
  assert.equal(headMove({ type: 'bell' }, live), null);
  assert.equal(headMove({ type: 'line_feed', line: 1 }, live), null);
});
