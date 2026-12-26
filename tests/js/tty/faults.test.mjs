// Paper-out and jam (D9): DOM-free, driven through the station with a fake clock and a fixed seed.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createTeletype } from '../../../web/tty/device.js';
import { createStation } from '../../../web/tty/station.js';
import { createFaults, ROLL_LINES, JAM_CHANCE } from '../../../web/tty/faults.js';

function rig(faultOptions = {}) {
  const clock = { t: 0 };
  const tty = createTeletype();
  const station = createStation({ now: () => clock.t, receive: (code) => tty.receive(code), faultOptions });
  const run = (ms) => { for (let i = 0; i < ms; i += 1) { clock.t += 1; station.tick(); } };
  return { clock, tty, station, run };
}
const LINES = ['A', 'B', 'C', 'D', 'E'];
const SOURCE = LINES.map((l) => `${l}\r\n`).join('');
const FULL = LINES.map((l) => `${l}\n`).join('');

test('paper-out and jam are off by default', () => {
  const faults = createFaults();
  assert.deepEqual(faults.state(), { paperOut: false, jam: false, stopped: null, linesFed: 0, rollLines: ROLL_LINES });
  const { station, tty } = rig();
  station.pacer.setSpeed('instant');
  station.type('X\r\n'.repeat(ROLL_LINES * 3));
  assert.equal(station.faults.stopped(), null);
  assert.equal(station.blocked(), false);
  assert.equal(tty.state().line, ROLL_LINES * 3);
});

test('the default roll is long enough for a demo and the default jam chance is small', () => {
  assert.ok(ROLL_LINES >= 50);
  assert.ok(JAM_CHANCE > 0 && JAM_CHANCE <= 0.1);
});

test('paper-out: printing stops after the set length of roll and nothing is lost', () => {
  const { station, tty } = rig({ paperOut: true, rollLines: 3 });
  station.pacer.setSpeed('instant');
  station.type(SOURCE);
  assert.equal(station.faults.stopped(), 'paper-out');
  assert.equal(tty.transcript(), 'A\nB\nC\n');
  assert.equal(station.pacer.pending(), 'D\r\nE\r\n'.length); // held, not dropped
  station.reload();
  assert.equal(station.faults.stopped(), null);
  assert.equal(tty.transcript(), FULL);
  assert.equal(station.pacer.pending(), 0);
});

test('paper-out: input typed while out of paper is held and prints in order after the reload', () => {
  const { station, tty } = rig({ paperOut: true, rollLines: 1 });
  station.pacer.setSpeed('instant');
  station.type('A\r\n');
  assert.equal(station.faults.stopped(), 'paper-out');
  station.type('LATE');
  assert.equal(tty.transcript(), 'A\n');
  station.reload();
  assert.equal(tty.transcript(), 'A\nLATE');
});

test('paper-out: after a reload the roll counts again from zero', () => {
  const { station } = rig({ paperOut: true, rollLines: 2 });
  station.pacer.setSpeed('instant');
  station.type('1\r\n2\r\n3\r\n4\r\n5\r\n');
  assert.equal(station.faults.stopped(), 'paper-out');
  station.reload();
  assert.equal(station.faults.stopped(), 'paper-out'); // two more lines used up, then out again
  assert.equal(station.faults.state().linesFed, 2);
  station.reload();
  assert.equal(station.faults.stopped(), null);
});

test('paper-out at 1x: the pace holds still while out, and resumes at the pace with no burst', () => {
  const { station, tty, run } = rig({ paperOut: true, rollLines: 1 });
  station.type('A\r\nBCD');
  run(1000);
  assert.equal(tty.transcript(), 'A\n');
  assert.equal(station.blocked(), true);
  run(5000);
  assert.equal(tty.transcript(), 'A\n');
  station.reload();
  run(99);
  assert.equal(tty.transcript(), 'A\n'); // a fresh slot, not a catch-up burst
  run(1);
  assert.equal(tty.transcript(), 'A\nB');
  run(200);
  assert.equal(tty.transcript(), 'A\nBCD');
});

test('switching paper-out off releases a held roll', () => {
  const { station, tty } = rig({ paperOut: true, rollLines: 1 });
  station.pacer.setSpeed('instant');
  station.type('A\r\nB\r\n');
  assert.equal(station.faults.stopped(), 'paper-out');
  station.faults.setPaperOut(false);
  station.kick();
  assert.equal(tty.transcript(), 'A\nB\n');
});

test('jam: with a jam certain, the feed stops at the first line feed until cleared, and nothing is lost', () => {
  const { station, tty } = rig({ jam: true, jamChance: 1 });
  station.pacer.setSpeed('instant');
  station.type(SOURCE);
  assert.equal(station.faults.stopped(), 'jam');
  assert.equal(tty.transcript(), 'A\n');
  station.reload(); // a new roll does not clear a jam
  assert.equal(station.faults.stopped(), 'jam');
  station.faults.setJam(false);
  station.clearJam();
  assert.equal(tty.transcript(), FULL);
});

test('jam: with a chance of zero it never jams', () => {
  const { station, tty } = rig({ jam: true, jamChance: 0 });
  station.pacer.setSpeed('instant');
  station.type('X\r\n'.repeat(200));
  assert.equal(station.faults.stopped(), null);
  assert.equal(tty.state().line, 200);
});

// Paper-out switched on while the feed is jammed on an already spent roll: releasing the jam, by either
// control, must leave the machine stopped for paper, with everything held until the reload.
for (const [name, release] of [
  ['Clear jam', (s) => s.clearJam()],
  ['switching jams off', (s) => { s.faults.setJam(false); s.kick(); }],
  ['switching jams off then Clear jam', (s) => { s.faults.setJam(false); s.clearJam(); }],
  ['Clear jam then switching jams off', (s) => { s.clearJam(); s.faults.setJam(false); s.kick(); }],
]) {
  test(`a spent roll still stops printing after ${name}`, () => {
    const { station, tty } = rig({ jam: true, jamChance: 1, rollLines: 1 });
    station.pacer.setSpeed('instant');
    station.type(SOURCE);
    assert.equal(station.faults.stopped(), 'jam');
    station.faults.setPaperOut(true);
    release(station);
    assert.equal(station.faults.stopped(), 'paper-out');
    assert.equal(tty.transcript(), 'A\n');
    station.faults.setJam(false);
    let guard = 0;
    while (station.faults.stopped() === 'paper-out' && guard < 10) { station.reload(); guard += 1; }
    assert.equal(tty.transcript(), FULL); // exactly once
    assert.equal(station.pacer.pending(), 0);
  });
}

// Run 300 lines through a jam-enabled station, clearing each jam, and report the line each jam struck on.
function jamLines(seed, chance = 0.1) {
  const { station } = rig({ jam: true, jamChance: chance, seed });
  station.pacer.setSpeed('instant');
  const hits = [];
  station.type('X\r\n'.repeat(300));
  let guard = 0;
  while (station.faults.stopped() === 'jam' && guard < 300) {
    hits.push(station.faults.state().linesFed);
    station.clearJam();
    guard += 1;
  }
  return hits;
}

test('jam: the same seed jams on the same lines every time', () => {
  const a = jamLines(1974);
  const b = jamLines(1974);
  assert.ok(a.length > 0, 'a 10 percent chance over 300 lines should jam at least once');
  assert.deepEqual(a, b);
});

test('jam: a different seed jams on different lines', () => {
  assert.notDeepEqual(jamLines(1974), jamLines(2));
});

test('jam: the jam lines for seed 1974 at 10 percent are pinned', () => {
  assert.deepEqual(jamLines(1974), PINNED_1974);
});

test('jam at 1x: a jammed feed holds the pace until cleared, then resumes without a burst', () => {
  const { station, tty, run } = rig({ jam: true, jamChance: 1 });
  station.type('A\r\nB');
  run(1000);
  assert.equal(tty.transcript(), 'A\n');
  assert.equal(station.faults.stopped(), 'jam');
  station.faults.setJam(false);
  station.clearJam();
  run(99);
  assert.equal(tty.transcript(), 'A\n');
  run(1);
  assert.equal(tty.transcript(), 'A\nB');
});

// Measured once from the generator (mulberry32, seed 1974, 10 percent per line feed); a change to the
// generator or to when it is drawn shows up here.
const PINNED_1974 = [
  3, 8, 52, 67, 82, 87, 104, 117, 137, 151, 162, 163, 169, 173,
  177, 184, 189, 194, 230, 247, 257, 259, 265, 281, 282, 287, 290,
];
