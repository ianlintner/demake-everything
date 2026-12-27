// The tty-asr33 data-only VM (targets/tty-asr33/vm.mjs): assembler bounds and device-backed sessions.
// Inputs and expectations here are deliberately different from the conformance fixture.
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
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

const VM = fileURLToPath(new URL('../../../targets/tty-asr33/vm.mjs', import.meta.url));

function host(files, mode = 'build', input = '') {
  const dir = mkdtempSync(join(tmpdir(), 'tty-vm-'));
  const all = { 'program.tty': PROGRAM, 'input.json': '{"sessions": [["A", "B"]]}', ...files };
  for (const [name, data] of Object.entries(all)) {
    if (typeof data === 'object') symlinkSync(data.link, join(dir, name));
    else writeFileSync(join(dir, name), data);
  }
  const last = mode === 'build' ? join(dir, 'out.txt') : join(dir, 'session.tape');
  return spawnSync(process.execPath, [VM, mode, dir, last], { input, encoding: 'utf8', timeout: 20000 });
}

test('the reader takes the last record punched', () => {
  const source = 'IFTAPE SAVED\nINPUT\nPUNCH\nINPUT\nPUNCH\nHALT\n:SAVED\nTAPE HELD\nHALT\n';
  assert.match(build([['ONE', 'TWO'], []], source).transcript, /HELD TWO\n$/);
});

test('oversized and linked sources are refused before they are parsed', () => {
  assert.equal(host({}).status, 0);
  for (const [files, what] of [
    [{ 'program.tty': `;${'x'.repeat(100000)}\nHALT\n` }, /program\.tty is longer/],
    [{ 'input.json': `{"sessions": []}${' '.repeat(100000)}` }, /input\.json is longer/],
    [{ 'program.tty': { link: '/etc/hostname' } }, /program\.tty/],
    [{ 'input.json': { link: '/etc/hostname' } }, /input\.json/],
  ]) {
    const result = host(files);
    assert.equal(result.status, 1);
    assert.match(result.stderr, what);
  }
});

test('a linked source directory is refused', () => {
  const real = mkdtempSync(join(tmpdir(), 'tty-src-'));
  writeFileSync(join(real, 'program.tty'), 'HALT\n');
  writeFileSync(join(real, 'input.json'), '{"sessions": [[]]}');
  const link = join(mkdtempSync(join(tmpdir(), 'tty-link-')), 'src');
  symlinkSync(real, link);
  const result = spawnSync(process.execPath, [VM, 'build', link, join(real, 'out.txt')], { encoding: 'utf8' });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /source directory is a link/);
});

test('an oversized tape and an oversized or malformed command are reported errors', () => {
  const full = host({ 'session.tape': 'A'.repeat(100000), 'program.tty': 'IFTAPE S\nHALT\n:S\nHALT\n' }, 'serve');
  assert.match(full.stdout, /"ev":"error","message":"session\.tape is longer/);
  for (const input of ['x'.repeat(100000), 'null\n', '{"type": 3}\n', 'nonsense\n']) {
    const result = host({ 'program.tty': 'INPUT\nHALT\n' }, 'serve', input);
    assert.equal(result.status, 1, input.slice(0, 20));
    assert.match(result.stdout, /"ev":"error"/);
  }
});
