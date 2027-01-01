// Local echo and the demo tape (D19): the station joins the pacer, the core and the faults, with no DOM.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { createTeletype } from '../../../web/tty/device.js';
import { createStation } from '../../../web/tty/station.js';
import { DEMO_TAPE } from '../../../web/tty/tape.js';
import { decodeInput } from './decode.mjs';

const FIXTURES = fileURLToPath(new URL('../../fixtures/tty/', import.meta.url));

const GOLDEN = () => readFileSync(`${FIXTURES}demo-tape.txt`, 'latin1');

function rig(faultOptions) {
  const clock = { t: 0 };
  const tty = createTeletype();
  const station = createStation({ now: () => clock.t, receive: (code) => tty.receive(code), faultOptions });
  const run = (ms) => { for (let i = 0; i < ms; i += 1) { clock.t += 1; station.tick(); } };
  return { clock, tty, station, run };
}

test('local echo: typed characters go through the core and print at the selected pace', () => {
  const { station, tty, run } = rig();
  station.type('hello');
  run(499);
  assert.equal(tty.transcript(), 'HELL'); // 1x: ten a second; lower case folds to upper case in the core
  run(1);
  assert.equal(tty.transcript(), 'HELLO');
  station.pacer.setSpeed('instant');
  station.type('!');
  assert.equal(tty.transcript(), 'HELLO!');
});

test('local echo: Enter sends a carriage return and a line feed', () => {
  const { station, tty } = rig();
  station.pacer.setSpeed('instant');
  station.type('AB');
  station.enter();
  station.type('C');
  assert.equal(tty.transcript(), 'AB\nC');
  assert.equal(tty.state().line, 1);
});

test('local echo: 20 typed characters at 1x take 2.0 s', () => {
  const { station, tty, run } = rig();
  station.type('ABCDEFGHIJKLMNOPQRST');
  run(1999);
  assert.equal(tty.state().printed, 19);
  run(1);
  assert.equal(tty.state().printed, 20);
});

test('the demo tape text is exactly the golden input fixture', () => {
  const source = readFileSync(`${FIXTURES}demo-tape.in`, 'utf8');
  assert.equal(DEMO_TAPE, decodeInput(source));
});

test('the demo tape prints the golden transcript and final state at instant speed', () => {
  const { station, tty } = rig();
  station.pacer.setSpeed('instant');
  station.playTape();
  assert.equal(station.tapePlaying(), false);
  assert.equal(tty.transcript(), readFileSync(`${FIXTURES}demo-tape.txt`, 'latin1'));
  assert.deepEqual(tty.state(), JSON.parse(readFileSync(`${FIXTURES}demo-tape.json`, 'utf8')));
});

test('the demo tape prints at the selected pace and the golden transcript comes out in the end', () => {
  const { station, tty, run } = rig();
  station.playTape();
  assert.equal(station.tapePlaying(), true);
  run(1000);
  assert.equal(tty.state().printed, 10);
  station.pacer.setSpeed('instant');
  station.tick();
  assert.equal(tty.transcript(), readFileSync(`${FIXTURES}demo-tape.txt`, 'latin1'));
  assert.equal(station.tapePlaying(), false);
});

test('the demo tape can be stopped, and nothing more prints', () => {
  const { station, tty, run } = rig();
  station.playTape();
  run(500);
  const at = tty.state().printed;
  assert.equal(at, 5);
  station.stopTape();
  assert.equal(station.tapePlaying(), false);
  run(5000);
  assert.equal(tty.state().printed, at);
  assert.equal(station.active(), false);
});

test('stopping the tape keeps what the visitor typed meanwhile', () => {
  const { station, tty, run } = rig();
  station.playTape();
  run(200);
  station.type('ok');
  station.stopTape();
  run(2000);
  assert.ok(tty.transcript().endsWith('OK'), tty.transcript());
});

test('the tape can be started again after it ended or was stopped', () => {
  const { station, tty } = rig();
  station.pacer.setSpeed('instant');
  station.playTape();
  const once = tty.transcript();
  station.playTape();
  assert.equal(tty.transcript(), once + once);
});

test('typing during the tape does not reorder the tape', () => {
  const { station, tty, run } = rig();
  station.playTape();
  run(300);
  station.type('x');
  station.pacer.setSpeed('instant');
  station.tick();
  const printed = tty.transcript();
  assert.equal(printed.replace('X\n', ''), GOLDEN()); // the stray key has its own line; the tape is unbroken
});

test('typing left unfinished before Play stays on its own line', () => {
  const { station, tty, run } = rig();
  station.type('ab');
  run(100); // one character printed, one still queued
  station.playTape();
  station.pacer.setSpeed('instant');
  station.tick();
  assert.equal(tty.transcript(), `AB\n${GOLDEN()}`);
});

test('stopping mid-line and playing again starts the tape on a fresh line', () => {
  const { station, tty, run } = rig();
  station.playTape();
  run(500);
  station.stopTape();
  station.pacer.setSpeed('instant');
  station.playTape();
  assert.equal(tty.transcript(), `TELEP\n${GOLDEN()}`);
});

test('typing after a Stop mid-line starts on a fresh line, and Enter alone just ends the cut line', () => {
  for (const [send, expected] of [[(s) => s.type('ok'), 'TELEP\nOK'], [(s) => { s.enter(); s.type('ok'); }, 'TELEP\nOK']]) {
    const { station, tty, run } = rig();
    station.playTape();
    run(500);
    station.stopTape();
    station.pacer.setSpeed('instant');
    send(station);
    assert.equal(tty.transcript(), expected);
  }
});

test('a Stop between the Return and Line Feed of an inserted line break does not overstrike', () => {
  const { station, tty, run } = rig();
  station.type('ab');
  run(200);
  station.playTape();
  run(100); // only the Return that starts the break is out
  station.stopTape();
  station.pacer.setSpeed('instant');
  station.type('cd');
  assert.equal(tty.transcript(), 'AB\nCD');
});

test('unfinished all-space keys move the carriage, so the tape still starts a fresh line', () => {
  for (const count of [5, 50]) {
    const { station, tty } = rig();
    station.pacer.setSpeed('instant');
    station.type(' '.repeat(count));
    station.playTape();
    assert.equal(tty.state().pileups, 0);
    assert.equal(tty.transcript(), `\n${GOLDEN()}`);
  }
});

test('a lone typed Line Feed leaves the carriage out, and the tape returns it first', () => {
  const { station, tty } = rig();
  station.pacer.setSpeed('instant');
  station.type('ab\n');
  station.playTape();
  assert.equal(tty.transcript(), `AB\n${GOLDEN()}`);
});

test('more than ten keys typed before a long tape line add no pile-up', () => {
  const { station, tty, run } = rig();
  station.playTape();
  run(1000 * 9); // inside the long lines of the tape
  station.type('ABCDEFGHIJKL');
  station.pacer.setSpeed('instant');
  station.tick();
  assert.equal(tty.state().pileups, 0);
  assert.equal(tty.transcript().replace('ABCDEFGHIJKL\n', ''), GOLDEN());
});

for (const [fault, faultOptions, release] of [
  ['paper-out', { paperOut: true, rollLines: 8 }, (s) => s.reload()],
  ['jam', { jam: true, jamChance: 1 }, (s) => s.clearJam()],
]) {
  test(`Play/Stop follow the queued tape, not keys held by a ${fault} at the end of the tape`, () => {
    const { station, tty, run } = rig(faultOptions);
    station.playTape();
    // Type while the tape's last line is printing, then run on to the fault its line feed raises.
    let typed = false;
    for (let i = 0; i < 600 && tty.state().line < 8; i += 1) {
      if (station.faults.stopped()) release(station);
      if (!typed && tty.state().line === 7) { station.type('held'); typed = true; }
      run(100);
    }
    assert.equal(typed, true);
    assert.equal(station.faults.stopped(), fault);
    assert.equal(station.tapePlaying(), false);
    assert.ok(station.pacer.pending() > 0);
  });
}

test('the demo tape has a line of exactly 72 columns', () => {
  const widths = DEMO_TAPE.split('\n').map((l) => Math.max(...l.split('\r').map((p) => p.length)));
  assert.equal(Math.max(...widths), 72);
});

test('post-Stop raw codes: non-printing and non-byte codes emit no separator', () => {
  for (const code of [0, 7, 17, 18, 19, 20, 127, 255, 20013]) {
    const { station, tty, run } = rig({ paperOut: true, rollLines: 1 });
    station.playTape(); run(500); station.stopTape();
    station.pacer.setSpeed('instant');
    station.pacer.enqueue([code]);
    assert.equal(tty.transcript(), 'TELEP', `code ${code}`);
    assert.equal(tty.state().line, 0, `code ${code}`);
    assert.equal(station.faults.stopped(), null, `code ${code}`);
    assert.equal(station.pacer.pending(), 0, `code ${code}`);
    if (code === 7) assert.equal(tty.state().bells, 1);
  }
});

test('post-Stop raw codes: printable, LF and CR after a cut', () => {
  for (const [code, expected] of [
    [32, { transcript: 'TELEP\n', line: 1, pending: 1, stopped: 'paper-out' }],
    [65, { transcript: 'TELEP\n', line: 1, pending: 1, stopped: 'paper-out' }],
    [10, { transcript: 'TELEP\n', line: 1, pending: 0, stopped: 'paper-out' }],
    [13, { transcript: 'TELEP', line: 0, pending: 0, stopped: null }],
  ]) {
    const { station, tty, run } = rig({ paperOut: true, rollLines: 1 });
    station.playTape(); run(500); station.stopTape();
    station.pacer.setSpeed('instant');
    station.pacer.enqueue([code]);
    assert.equal(tty.transcript(), expected.transcript, `code ${code}`);
    assert.equal(tty.state().line, expected.line, `code ${code}`);
    assert.equal(station.pacer.pending(), expected.pending, `code ${code}`);
    assert.equal(station.faults.stopped(), expected.stopped, `code ${code}`);
  }
});

test('a station with no options has paper-out and jam off', () => {
  const { station } = rig();
  assert.equal(station.faults.state().paperOut, false);
  assert.equal(station.faults.state().jam, false);
});

test('the tape waits out a paper-out and carries on after the reload', () => {
  const clock = { t: 0 };
  const tty = createTeletype();
  const station = createStation({ now: () => clock.t, receive: (c) => tty.receive(c), faultOptions: { paperOut: true, rollLines: 2 } });
  station.pacer.setSpeed('instant');
  station.playTape();
  assert.equal(station.faults.stopped(), 'paper-out');
  assert.equal(station.tapePlaying(), true);
  let guard = 0;
  while (station.faults.stopped() === 'paper-out' && guard < 100) { station.reload(); guard += 1; }
  assert.equal(station.tapePlaying(), false);
  assert.equal(tty.transcript(), readFileSync(`${FIXTURES}demo-tape.txt`, 'latin1'));
});
