// Unit tests for the DOM-free teleprinter device core (web/tty/device.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import { createTeletype, COLUMNS, foldCode } from '../../../web/tty/device.js';

const feed = (tty, text) => { tty.receiveText(text); return tty; };

test('prints text and ends paper lines with LF', () => {
  const tty = feed(createTeletype(), 'HELLO\r\nWORLD');
  assert.equal(tty.transcript(), 'HELLO\nWORLD');
  assert.equal(feed(createTeletype(), 'A\r\n').transcript(), 'A\n');
});

test('the paper is 72 columns wide', () => {
  assert.equal(COLUMNS, 72);
  assert.equal(createTeletype().state().columns, 72);
});

test('line feed alone does not move the carriage', () => {
  const tty = feed(createTeletype(), 'AB\nCD\r\n');
  assert.equal(tty.transcript(), 'AB\n  CD\n');
});

test('carriage return without a feed overstrikes the line', () => {
  const tty = feed(createTeletype(), 'HELLO\r_____\r\n');
  assert.equal(tty.transcript(), 'HELLO\r_____\n');
  const cells = tty.paper()[0].cells;
  assert.deepEqual(cells[0], ['H', '_']);
  assert.deepEqual(cells[4], ['O', '_']);
});

test('a space prints nothing, so an overstrike pass keeps its gaps', () => {
  const tty = feed(createTeletype(), 'ABC\r  /\r\n');
  assert.equal(tty.transcript(), 'ABC\r  /\n');
  assert.deepEqual(tty.paper()[0].cells.map((c) => c.length), [1, 1, 2]);
});

test('lower-case codes print as their upper-case glyphs', () => {
  assert.equal(foldCode(0x61), 0x41);
  assert.equal(foldCode(0x7a), 0x5a);
  assert.equal(foldCode(0x60), 0x40);
  assert.equal(foldCode(0x7b), 0x5b);
  assert.equal(foldCode(0x7e), 0x5e);
  assert.equal(foldCode(0x41), 0x41);
  assert.equal(feed(createTeletype(), 'hello `{|}~').transcript(), 'HELLO @[\\]^');
});

test('the parity bit is ignored', () => {
  const tty = createTeletype();
  tty.receive(0x80 | 0x41);
  assert.equal(tty.transcript(), 'A');
});

test('the 72nd character prints, later ones pile up in column 72', () => {
  const row = '0123456789'.repeat(7) + '01';
  const tty = feed(createTeletype(), row);
  assert.equal(tty.transcript(), row);
  assert.equal(tty.state().column, 72);
  feed(tty, 'XY');
  assert.deepEqual(tty.paper()[0].cells[71], ['1', 'X', 'Y']);
  assert.equal(tty.state().column, 72);
  assert.equal(tty.state().pileups, 2);
  assert.equal(tty.transcript(), `${row}\r${' '.repeat(71)}X\r${' '.repeat(71)}Y`);
});

test('no CR-separated segment of the transcript is longer than 72', () => {
  const tty = feed(createTeletype(), 'X'.repeat(200) + '\r\n' + 'Y'.repeat(75));
  for (const segment of tty.transcript().split(/[\r\n]/)) {
    assert.ok(segment.length <= 72, `segment of ${segment.length}`);
  }
});

test('a space at the margin prints nothing and records no pass', () => {
  const tty = feed(createTeletype(), 'A'.repeat(72) + '   ');
  assert.equal(tty.transcript(), 'A'.repeat(72));
  assert.equal(tty.state().pileups, 0);
});

test('carriage return clears the pile-up', () => {
  const tty = feed(createTeletype(), 'B'.repeat(80) + '\rC\r\n');
  assert.equal(tty.paper()[0].cells[0].join(''), 'BC');
  assert.equal(tty.state().column, 0);
});

test('bell is an event and a counter', () => {
  const tty = createTeletype();
  const events = tty.receive(7);
  assert.deepEqual(events, [{ type: 'bell' }]);
  tty.receive(7);
  assert.equal(tty.state().bells, 2);
  assert.equal(tty.transcript(), '');
});

test('receive reports what each code did', () => {
  const tty = createTeletype();
  assert.deepEqual(tty.receive(0x68), [{ type: 'print', line: 0, column: 0, char: 'H', pileup: false }]);
  assert.deepEqual(tty.receive(13), [{ type: 'carriage_return', line: 0, from: 1 }]);
  assert.deepEqual(tty.receive(10), [{ type: 'line_feed', line: 1 }]);
  assert.deepEqual(tty.receive(0x20), [{ type: 'space', line: 1, column: 0 }]);
});

test('other control codes are accepted and print nothing', () => {
  const tty = createTeletype();
  for (const code of [0, 1, 8, 9, 11, 12, 14, 27, 127]) tty.receive(code);
  assert.equal(tty.transcript(), '');
  assert.equal(tty.state().column, 0);
});

test('paper() gives per-line cell stacks and the open line is flagged', () => {
  const tty = feed(createTeletype(), 'AB\r\nC');
  const paper = tty.paper();
  assert.equal(paper.length, 2);
  assert.equal(paper[0].open, false);
  assert.equal(paper[1].open, true);
  assert.deepEqual(paper[0].cells, [['A'], ['B']]);
  assert.deepEqual(paper[1].cells, [['C']]);
});

test('paper() is a copy: editing it does not touch the device', () => {
  const tty = feed(createTeletype(), 'A');
  tty.paper()[0].cells[0].push('Z');
  assert.equal(tty.transcript(), 'A');
});

test('shift is state, set by the keyboard side, and does not alter printing', () => {
  const tty = createTeletype();
  assert.equal(tty.state().shift, false);
  tty.setShift(true);
  assert.equal(tty.state().shift, true);
  feed(tty, 'a');
  assert.equal(tty.transcript(), 'A');
});

test('tape hooks: DC2 starts the punch, DC4 stops it, DC1 and DC3 drive the reader', () => {
  const calls = [];
  const tape = {
    punch: (code) => calls.push(['punch', code]),
    readerStart: () => calls.push(['start']),
    readerStop: () => calls.push(['stop']),
  };
  const tty = createTeletype({ tape });
  tty.receive(0x41);          // punch is off
  tty.receive(0x12);          // DC2 punch on
  tty.receive(0x42);
  tty.receive(0x14);          // DC4 punch off (the code itself is not punched)
  tty.receive(0x43);
  tty.receive(0x11);          // DC1 reader start
  tty.receive(0x13);          // DC3 reader stop
  assert.deepEqual(calls, [['punch', 0x42], ['start'], ['stop']]);
  assert.equal(tty.state().punch, false);
  assert.equal(tty.state().reader, false);
  assert.equal(tty.transcript(), 'ABC');
});

test('tape hooks are optional', () => {
  const tty = createTeletype();
  tty.receive(0x12);
  tty.receive(0x41);
  tty.receive(0x11);
  assert.equal(tty.state().punch, true);
  assert.equal(tty.state().reader, true);
});

test('state() is plain data a golden file can hold', () => {
  const tty = feed(createTeletype(), 'AB\r\n\x07');
  assert.deepEqual(tty.state(), {
    columns: 72, column: 0, line: 1, shift: false, punch: false, reader: false,
    bells: 1, printed: 2, pileups: 0,
  });
});

test('reset clears paper and state but keeps the tape hooks', () => {
  const punched = [];
  const tty = createTeletype({ tape: { punch: (c) => punched.push(c) } });
  feed(tty, 'AB');
  tty.reset();
  assert.equal(tty.transcript(), '');
  assert.equal(tty.state().printed, 0);
  tty.receive(0x12);
  tty.receive(0x43);
  assert.deepEqual(punched, [0x43]);
});
