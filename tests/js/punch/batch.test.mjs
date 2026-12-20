// Tests for batch splitting, JCL framing, run outcome and fanfold resolution.
import test from 'node:test';
import assert from 'node:assert/strict';
import { runJob, splitDeck, resolveCarriageControl } from '../../../web/punch/batch.js';
import { SAMPLES, sampleDeckText } from '../../../web/punch/samples.js';
import { parseDeckText } from '../../../web/punch/carddeck.js';
import { encodeCard, decodeCard } from '../../../web/punch/hollerith.js';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const HERE = dirname(fileURLToPath(import.meta.url));
const FIXTURES = join(HERE, '..', '..', 'fixtures', 'punch');

test('splitDeck separates program cards, data cards and JCL framing', () => {
  const text = [
    '//JOB DEMO',
    '//EXEC FORTRAN',
    '      WRITE(6,100)',
    '  100 FORMAT(\' HI\')',
    '      END',
    '$DATA',
    ' input data ',
    '/*',
  ].join('\n');
  const split = splitDeck(text);
  assert.equal(split.program.length, 3);
  assert.deepEqual(split.data, [' input data ']);
  assert.equal(split.jobName, 'DEMO');
});

test('splitDeck also accepts //SYSIN DD * and no JCL at all', () => {
  const a = splitDeck(['//JOB X', '      END', '//SYSIN DD *', '42'].join('\n'));
  assert.equal(a.program.length, 1);
  assert.deepEqual(a.data, ['42']);
  const b = splitDeck('      END');
  assert.equal(b.program.length, 1);
  assert.deepEqual(b.data, []);
});

test('runJob reports RC=0000, card count and a printout banner', () => {
  const res = runJob([
    '//JOB SAMPLE',
    '      WRITE(6,100)',
    '  100 FORMAT(\' HELLO\')',
    '      END',
  ].join('\n'));
  assert.equal(res.returnCode, 0);
  assert.equal(res.status, 'done');
  assert.match(res.text, /JOB SAMPLE/);
  assert.match(res.text, /RC=0000/);
  assert.match(res.text, /HELLO/);
  assert.ok(res.cardsRead > 0);
  assert.ok(res.linesPrinted > 0);
});

test('runJob returns RC=0008 on compile error and prints diagnostics', () => {
  const res = runJob(['//JOB BAD', '      X=(', '      END'].join('\n'));
  assert.equal(res.returnCode, 8);
  assert.match(res.text, /RC=0008/);
  assert.match(res.text, /ERROR/i);
});

test('all sample decks are valid 80-column cards and round-trip through Hollerith', () => {
  assert.equal(SAMPLES.length, 5);
  for (const s of SAMPLES) {
    const text = sampleDeckText(s);
    const lines = text.split('\n').filter((l) => l.length > 0);
    assert.ok(lines.length > 2, s.name);
    for (const line of lines) {
      assert.equal(line.length, 80, `${s.name}: ${line.length} columns`);
      assert.equal(decodeCard(encodeCard(line)), line);
    }
    const cards = parseDeckText(text);
    assert.equal(cards.length, lines.length, s.name);
    for (const card of cards) {
      assert.match(card.text.slice(72, 80), /^\d{8}$/, `${s.name}: sequence field`);
    }
  }
});

test('golden printouts: every sample deck runs RC=0000 and matches its fixture byte for byte', () => {
  for (const s of SAMPLES) {
    const result = runJob(sampleDeckText(s));
    assert.equal(result.returnCode, 0, `${s.name}: ${result.text}`);
    const golden = readFileSync(join(FIXTURES, `${s.name.toLowerCase()}.txt`), 'utf8');
    assert.equal(result.text, golden, `${s.name}: printout mismatch`);
  }
});

test('runtime errors print their diagnostic in the fanfold and return RC=0008', () => {
  const res = runJob(['//JOB R', '      I=I/0', '      END'].join('\n'));
  assert.equal(res.returnCode, 8);
  assert.equal(res.status, 'error');
  assert.match(res.text, /ERROR:.*non-finite value assigned to I/);
  assert.match(res.text, /RC=0008/);
  assert.match(res.text, /CARD 1/);
});

test('/* before any data card is framing, and an empty deck is a hard error', () => {
  const split = splitDeck('/*\n      END');
  assert.equal(split.program.length, 1);
  assert.equal(split.program[0].trim(), 'END');
  const empty = runJob('');
  assert.equal(empty.returnCode, 8);
  assert.match(empty.text, /ERROR:.*no program cards/);
  const blank = runJob('   \n\n');
  assert.equal(blank.returnCode, 8);
  // Non-object options must not crash the batch path.
  assert.equal(runJob('      END', null).status, 'done');
});

test('resolveCarriageControl builds pages, line grid and plain text', () => {
  const records = [
    { text: ' A', control: ' ' },
    { text: 'B', control: '0' },
    { text: 'C', control: '1' },
    { text: 'D', control: '+' },
  ];
  const out = resolveCarriageControl(records, { columns: 8, linesPerPage: 3 });
  assert.equal(out.lines[0].page, 1);
  assert.equal(out.lines[0].row, 1);
  assert.equal(out.lines[1].row, 3);
  assert.equal(out.lines[2].page, 2);
  assert.ok(out.pages.length >= 2);
  assert.equal(typeof out.text, 'string');
});

test('JCL framing is recognised beyond column 80 and rejected FORMATs return RC=0008', () => {
  const split = splitDeck('//JOB AVERYVERYVERYLONGJOBNAME THAT IS TRUNCATED AT COLUMN 80\n      END');
  assert.equal(split.jobName, 'AVERYVERYVERYLONGJOBNAME');
  assert.equal(split.program.length, 1);
  assert.equal(split.cardsRead, 2);
  const res = runJob(['      WRITE(6,100)', "  100 FORMAT(10000000('AB'))", '      END'].join('\n'));
  assert.equal(res.returnCode, 8);
  assert.match(res.text, /CARD 2/);
});
