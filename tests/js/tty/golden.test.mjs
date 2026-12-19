// Golden tests: every tests/fixtures/tty/*.in is fed to the device core and must produce the
// byte-exact transcript in NAME.txt and the final state in NAME.json. See fixtures/tty/README.md.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { createTeletype } from '../../../web/tty/device.js';

const DIR = fileURLToPath(new URL('../../fixtures/tty/', import.meta.url));

// Decode the .in format: '#' lines are comments, real line breaks are ignored, and the escapes
// \r \n \a \\ and \xNN stand for the bytes sent to the printer.
export function decodeInput(source) {
  const body = source.split('\n').filter((l) => !l.startsWith('#')).join('');
  return body.replace(/\\(x[0-9A-Fa-f]{2}|r|n|a|\\)/g, (_, e) => {
    if (e === 'r') return '\r';
    if (e === 'n') return '\n';
    if (e === 'a') return '\x07';
    if (e === '\\') return '\\';
    return String.fromCharCode(parseInt(e.slice(1), 16));
  });
}

const names = readdirSync(DIR).filter((f) => f.endsWith('.in')).map((f) => f.slice(0, -3)).sort();

test('there are at least three golden fixtures', () => {
  assert.ok(names.length >= 3, `found ${names.join(', ')}`);
});

for (const name of names) {
  test(`golden: ${name}`, () => {
    const tty = createTeletype();
    tty.receiveText(decodeInput(readFileSync(`${DIR}${name}.in`, 'utf8')));
    assert.equal(tty.transcript(), readFileSync(`${DIR}${name}.txt`, 'latin1'));
    assert.deepEqual(tty.state(), JSON.parse(readFileSync(`${DIR}${name}.json`, 'utf8')));
  });
}

test('the fixtures cover an overstrike line and a line past column 72', () => {
  const all = names.map((n) => readFileSync(`${DIR}${n}.txt`, 'latin1'));
  assert.ok(all.some((t) => /[^\r\n]\r[^\r\n]/.test(t) && !/ {71}\S/.test(t)), 'overstrike fixture');
  assert.ok(all.some((t) => / {71}\S/.test(t)), 'pile-up fixture');
});
