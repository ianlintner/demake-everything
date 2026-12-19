// Unit tests for teleprinter pacing (web/tty/pacing.js): a DOM-free module driven by an injected clock.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createPacer, CHARS_PER_SECOND } from '../../../web/tty/pacing.js';

function rig() {
  const clock = { t: 0 };
  const out = [];
  const pacer = createPacer({ now: () => clock.t, send: (code) => out.push(code) });
  // Advance the fake clock in 1 ms steps, ticking each step, so no instant is skipped.
  const run = (ms) => { for (let i = 0; i < ms; i += 1) { clock.t += 1; pacer.tick(); } };
  return { clock, out, pacer, run };
}
const text = (out) => String.fromCharCode(...out);
const TWENTY = 'ABCDEFGHIJKLMNOPQRST';

test('the rate is 10 characters per second', () => {
  assert.equal(CHARS_PER_SECOND, 10);
});

test('20 characters at 1x take 2.0 s of clock time', () => {
  const { out, pacer, run } = rig();
  pacer.enqueue(TWENTY);
  run(1999);
  assert.equal(out.length, 19);
  run(1);
  assert.equal(out.length, 20);
  assert.equal(text(out), TWENTY);
  assert.equal(pacer.pending(), 0);
});

test('nothing prints before the first character slot has passed', () => {
  const { out, pacer, run } = rig();
  pacer.enqueue('AB');
  run(99);
  assert.equal(out.length, 0);
  run(1);
  assert.equal(out.length, 1);
});

test('20 characters at 3x take one third of that', () => {
  const { out, pacer, run } = rig();
  pacer.setSpeed('3x');
  pacer.enqueue(TWENTY);
  run(665);
  assert.ok(out.length < 20, `printed ${out.length} too early`);
  run(2);
  assert.equal(out.length, 20);
  assert.equal(text(out), TWENTY);
});

test('instant prints everything at once, with no tick', () => {
  const { out, pacer } = rig();
  pacer.setSpeed('instant');
  pacer.enqueue(TWENTY);
  assert.equal(text(out), TWENTY);
  assert.equal(pacer.pending(), 0);
});

test('switching to instant mid-line flushes the rest in order', () => {
  const { out, pacer, run } = rig();
  pacer.enqueue(TWENTY);
  run(500);
  assert.equal(out.length, 5);
  pacer.setSpeed('instant');
  assert.equal(text(out), TWENTY);
});

test('switching 1x to 3x mid-line keeps order, loses nothing and speeds up', () => {
  const { out, pacer, run } = rig();
  pacer.enqueue(TWENTY);
  run(500); // 5 printed at 1x
  assert.equal(out.length, 5);
  pacer.setSpeed('3x');
  run(500); // 15 left at ~33 ms each: all done well inside 500 ms
  assert.equal(text(out), TWENTY);
  assert.equal(pacer.speed(), '3x');
});

test('switching 3x to 1x mid-line slows the rest down without loss', () => {
  const { out, pacer, run } = rig();
  pacer.setSpeed('3x');
  pacer.enqueue(TWENTY);
  run(200); // about 6 printed
  const soFar = out.length;
  assert.ok(soFar >= 5 && soFar <= 7, `printed ${soFar}`);
  pacer.setSpeed('1x');
  run(100);
  assert.ok(out.length <= soFar + 2, 'did not slow down');
  run(2000);
  assert.equal(text(out), TWENTY);
});

test('text enqueued while printing is appended in order', () => {
  const { out, pacer, run } = rig();
  pacer.enqueue('ABC');
  run(150);
  pacer.enqueue('DEF');
  run(1000);
  assert.equal(text(out), 'ABCDEF');
});

test('an idle pacer starts a fresh slot, it does not burst to catch up', () => {
  const { out, pacer, run } = rig();
  pacer.enqueue('A');
  run(100);
  run(5000); // idle for a long time
  pacer.enqueue('BC');
  run(99);
  assert.equal(out.length, 1);
  run(1);
  assert.equal(out.length, 2);
});

test('a late tick prints the characters that fell due, once each', () => {
  const clock = { t: 0 };
  const out = [];
  const pacer = createPacer({ now: () => clock.t, send: (c) => out.push(c) });
  pacer.enqueue(TWENTY);
  clock.t = 1000; // the page was backgrounded for a second
  pacer.tick();
  pacer.tick();
  assert.equal(out.length, 10);
  assert.equal(text(out), TWENTY.slice(0, 10));
});

test('accepts numeric codes as well as text', () => {
  const { out, pacer } = rig();
  pacer.setSpeed('instant');
  pacer.enqueue([13, 10]);
  assert.deepEqual(out, [13, 10]);
});

test('nextDelay says how long until the next character, or null when idle', () => {
  const { pacer, clock } = rig();
  assert.equal(pacer.nextDelay(), null);
  pacer.enqueue('AB');
  assert.equal(pacer.nextDelay(), 100);
  clock.t = 40;
  assert.equal(pacer.nextDelay(), 60);
});

test('slotMs reports the time one character takes at the current speed', () => {
  const { pacer } = rig();
  assert.equal(pacer.slotMs(), 100);
  pacer.setSpeed('3x');
  assert.ok(Math.abs(pacer.slotMs() - 100 / 3) < 1e-9);
  pacer.setSpeed('instant');
  assert.equal(pacer.slotMs(), 0);
});

test('an unknown speed is rejected', () => {
  const { pacer } = rig();
  assert.throws(() => pacer.setSpeed('9x'), /speed/);
});

test('the pacer module is DOM-free and reads no real clock', async () => {
  const { readFileSync } = await import('node:fs');
  const src = readFileSync(new URL('../../../web/tty/pacing.js', import.meta.url), 'utf8');
  for (const banned of ['document.', 'window.', 'Date.now', 'setTimeout', 'performance.', 'requestAnimationFrame']) {
    assert.ok(!src.includes(banned), banned);
  }
});
