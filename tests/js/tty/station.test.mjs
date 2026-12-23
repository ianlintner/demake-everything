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

function rig() {
  const clock = { t: 0 };
  const tty = createTeletype();
  const station = createStation({ now: () => clock.t, receive: (code) => tty.receive(code) });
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
  const golden = readFileSync(`${FIXTURES}demo-tape.txt`, 'latin1');
  assert.equal(printed.replace('X', ''), golden); // one stray key, the tape's own text unbroken otherwise
  assert.ok(printed.includes('X'));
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
