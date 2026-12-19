// Scroll model (D7): offset limits, wheel and drag, snap-back on output. No DOM, no clock.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createScroll } from '../../../web/tty/scroll.js';

const make = (total) => {
  const scroll = createScroll({ visibleLines: 14, lineHeight: 20 });
  scroll.setTotal(total);
  return scroll;
};

test('a roll that fits the window cannot be scrolled back', () => {
  const s = make(14);
  assert.equal(s.max(), 0);
  s.scrollBy(500);
  assert.equal(s.offset(), 0);
});

test('the limit is the lines above the window, in pixels', () => {
  const s = make(34);
  assert.equal(s.max(), 20 * 20);
  s.scrollBy(10000);
  assert.equal(s.offset(), 400);
  s.scrollBy(-10000);
  assert.equal(s.offset(), 0);
});

test('wheel up (negative deltaY) reads back; wheel down returns', () => {
  const s = make(50);
  s.wheel(-60);
  assert.equal(s.offset(), 60);
  s.wheel(20);
  assert.equal(s.offset(), 40);
});

test('wheel in line and page units is converted to pixels', () => {
  const s = make(100);
  s.wheel(-3, 1);
  assert.equal(s.offset(), 60);
  s.wheel(-1, 2);
  assert.equal(s.offset(), 60 + 14 * 20);
});

test('dragging the paper down reads back older lines', () => {
  const s = make(50);
  s.dragStart(100);
  s.dragMove(160);
  assert.equal(s.offset(), 60);
  s.dragMove(130);
  assert.equal(s.offset(), 30);
  s.dragEnd();
  s.dragMove(500); // no drag in progress: ignored
  assert.equal(s.offset(), 30);
});

test('a drag cannot pull the paper past either limit', () => {
  const s = make(20);
  s.dragStart(0);
  s.dragMove(10000);
  assert.equal(s.offset(), 120);
  s.dragMove(-10000);
  assert.equal(s.offset(), 0);
});

test('any new output snaps the view back to the print line', () => {
  const s = make(50);
  s.wheel(-200);
  assert.equal(s.atPrintLine(), false);
  assert.equal(s.snap(), true);
  assert.equal(s.offset(), 0);
  assert.equal(s.atPrintLine(), true);
});

test('snap reports no change when already at the print line', () => {
  assert.equal(make(50).snap(), false);
});

test('output during a drag snaps back and the drag carries on from there', () => {
  const s = make(50);
  s.dragStart(0);
  s.dragMove(100);
  s.snap();
  s.dragMove(130);
  assert.equal(s.offset(), 30);
});

test('a shorter roll (after a tear) pulls the offset back inside the limit', () => {
  const s = make(50);
  s.scrollBy(500);
  s.setTotal(20);
  assert.equal(s.offset(), 120);
  s.setTotal(5);
  assert.equal(s.offset(), 0);
});
