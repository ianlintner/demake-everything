// The tty-asr33 data-only VM (targets/tty-asr33/vm.mjs): assembler bounds and device-backed sessions.
// Inputs and expectations here are deliberately different from the conformance fixture.
import test from 'node:test';
import assert from 'node:assert/strict';
import { assemble, runBuild } from '../../../targets/tty-asr33/vm.mjs';

const PROGRAM = [
  'STRIKE TITLE', 'PRINT _____', 'IFTAPE SAVED', 'INPUT', 'PRINTREV BACK', 'BELL',
  'INPUT', 'PUNCH', 'HALT', ':SAVED', 'TAPE HELD', 'HALT', '',
].join('\n');

const build = (sessions, program = PROGRAM) => runBuild(assemble(program), sessions);
const tapeText = (result) => Buffer.from(result.tape).toString('latin1');

test('typed input changes the output, goes to tape and is read back after a cold reset', () => {
  const result = build([['ZQ1', 'W8'], []]);
  assert.equal(result.transcript,
    'TITLE\r_____\nZQ1\nBACK 1QZ\nW8\nW8\nTITLE\r_____\nHELD W8\n');
  assert.equal(tapeText(result), 'W8\r');
});

test('lower-case keys fold onto the upper-case set, as the device prints them', () => {
  assert.match(build([['abc', 'x']]).transcript, /BACK CBA\n/);
});

test('a line past column 72 piles up on the last column instead of wrapping', () => {
  const { transcript } = build([[]], `PRINT ${'A'.repeat(75)}\nHALT\n`);
  assert.equal(transcript, `${'A'.repeat(72)}${`\r${' '.repeat(71)}A`.repeat(3)}\n`);
});

test('input the script does not provide is an error, not a silent default', () => {
  assert.throws(() => build([['ONLY ONE']]), /input/i);
  assert.throws(() => build([['A', 'B', 'EXTRA']]), /input/i);
});

test('keys outside the device set and over-long lines are refused', () => {
  assert.throws(() => build([['A\tB', 'C']]), /key/i);
  assert.throws(() => build([['A'.repeat(41), 'C']]), /long/i);
});

test('the assembler refuses everything outside the small bounded instruction set', () => {
  for (const source of [
    'EVAL 1+1\n', 'SHELL ls\n', 'PRINT lower case\n', 'PRINT\n', 'BELL NOW\n', 'IFTAPE NOWHERE\n',
    ':A\nIFTAPE A\nHALT\n', `PRINT ${'A'.repeat(201)}\n`, 'HALT\n'.repeat(65), ':A\n:A\nHALT\n',
    'constructor\n', '',
  ]) {
    assert.throws(() => assemble(source), Error, JSON.stringify(source.slice(0, 20)));
  }
});
