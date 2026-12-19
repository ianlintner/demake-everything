// Unit tests for the ink model (web/tty/ink.js): a drawing parameter, seeded and DOM-free.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRibbon, glyphStyle, RIBBON_CAPACITY } from '../../../web/tty/ink.js';

test('the same seed and position draw the same glyph', () => {
  const a = glyphStyle({ seed: 7, line: 3, column: 10, depth: 0, level: 1 });
  const b = glyphStyle({ seed: 7, line: 3, column: 10, depth: 0, level: 1 });
  assert.deepEqual(a, b);
});

test('another seed draws different paper', () => {
  const styles = (seed) => Array.from({ length: 30 }, (_, i) => glyphStyle({ seed, line: 0, column: i, depth: 0, level: 1 }));
  assert.notDeepEqual(styles(1), styles(2));
});

test('the impression is uneven: opacity varies between glyphs', () => {
  const alphas = new Set(Array.from({ length: 50 }, (_, i) => glyphStyle({ seed: 1, line: 0, column: i, depth: 0, level: 1 }).opacity));
  assert.ok(alphas.size > 10, `only ${alphas.size} distinct opacities`);
});

test('vertical jitter is slight: within one pixel either way', () => {
  for (let i = 0; i < 200; i += 1) {
    const { dy } = glyphStyle({ seed: 3, line: i, column: i % 72, depth: i % 3, level: 1 });
    assert.ok(Math.abs(dy) <= 1, `dy ${dy}`);
  }
});

test('a stacked glyph in the same cell is drawn independently of the first', () => {
  const first = glyphStyle({ seed: 5, line: 0, column: 4, depth: 0, level: 1 });
  const second = glyphStyle({ seed: 5, line: 0, column: 4, depth: 1, level: 1 });
  assert.notDeepEqual(first, second);
});

test('opacity stays inside (0, 1] and falls with the ribbon level', () => {
  const at = (level) => Array.from({ length: 100 }, (_, i) => glyphStyle({ seed: 9, line: 0, column: i % 72, depth: 0, level }).opacity);
  for (const level of [1, 0.5, 0]) for (const o of at(level)) assert.ok(o > 0 && o <= 1, `opacity ${o}`);
  const mean = (xs) => xs.reduce((s, x) => s + x, 0) / xs.length;
  assert.ok(mean(at(1)) > mean(at(0.5)));
  assert.ok(mean(at(0.5)) > mean(at(0)));
});

test('the ribbon starts fresh, fades with each strike and bottoms out at zero', () => {
  const ribbon = createRibbon();
  assert.equal(ribbon.level(), 1);
  ribbon.strike();
  const after1 = ribbon.level();
  assert.ok(after1 < 1);
  for (let i = 0; i < RIBBON_CAPACITY * 2; i += 1) ribbon.strike();
  assert.equal(ribbon.level(), 0);
  assert.equal(ribbon.strikes(), 1 + RIBBON_CAPACITY * 2);
});

test('replacing the ribbon restores the level', () => {
  const ribbon = createRibbon();
  for (let i = 0; i < 1000; i += 1) ribbon.strike();
  assert.ok(ribbon.level() < 1);
  ribbon.replace();
  assert.equal(ribbon.level(), 1);
  assert.equal(ribbon.strikes(), 0);
});

test('the ink module is DOM-free and uses no unseeded randomness', async () => {
  const { readFileSync } = await import('node:fs');
  const src = readFileSync(new URL('../../../web/tty/ink.js', import.meta.url), 'utf8');
  for (const banned of ['document.', 'window.', 'Date.now', 'Math.random', 'performance.']) {
    assert.ok(!src.includes(banned), banned);
  }
});
