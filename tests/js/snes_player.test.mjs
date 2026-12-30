// Unit tests for web/snes.js against a fake core and a minimal DOM (no browser needed).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';

const SRC = readFileSync(fileURLToPath(new URL('../../web/snes.js', import.meta.url)), 'utf8');

function makeEnv(createLakeSnes, opts = {}) {
  const listeners = { window: {}, document: {} };
  const reg = (bag) => (type, fn) => { (bag[type] ??= new Set()).add(fn); };
  const unreg = (bag) => (type, fn) => { bag[type]?.delete(fn); };
  const window = {
    addEventListener: reg(listeners.window), removeEventListener: unreg(listeners.window),
    localStorage: { getItem: () => null, setItem() {} }, devicePixelRatio: opts.dpr ?? 1,
    innerWidth: opts.innerWidth ?? 1280,
  };
  const document = { hidden: false, addEventListener: reg(listeners.document), removeEventListener: unreg(listeners.document) };
  const buttons = [];
  const mod = {
    HEAPU8: new Uint8Array(1 << 20), HEAP16: new Int16Array(1 << 19),
    _ls_create: () => 1, _malloc: () => 1024, _free() {}, _ls_load_rom: () => 1,
    _ls_battery_read: () => 0, _ls_battery_write() {}, _ls_video: () => 0, _ls_destroy() {}, _ls_reset() {},
    _ls_frame() {}, _ls_button: (p, bit, v) => buttons.push([bit, v]),
  };
  const ctx = { createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }), putImageData() {} };
  const parent = opts.parentWidth === undefined ? null : { clientWidth: opts.parentWidth };
  const canvas = { getContext: () => ctx, style: {}, parentElement: parent };
  const sandbox = { window, document, navigator: {}, console, atob, btoa,
    requestAnimationFrame: () => 1, cancelAnimationFrame() {}, createLakeSnes: createLakeSnes(mod) };
  vm.runInNewContext(SRC, sandbox);
  const fire = (type, ev) => { for (const fn of [...(listeners.window[type] ?? [])]) fn(ev); };
  const fireDoc = (type, ev) => { for (const fn of [...(listeners.document[type] ?? [])]) fn(ev); };
  return { Snes: window.DmkSnes, window, document, canvas, buttons, mod, fire, fireDoc, listeners };
}

const keyEv = (code, extra = {}) => ({ code, preventDefault() {}, target: { tagName: 'CANVAS' }, ...extra });

test('a rejected core load can be retried', async () => {
  let calls = 0;
  const { Snes, canvas } = makeEnv((mod) => () => (++calls === 1 ? Promise.reject(new Error('wasm fetch failed')) : Promise.resolve(mod)));
  await assert.rejects(Snes.start({ canvas, slug: 'x' }, new ArrayBuffer(8)), /wasm fetch failed/);
  const player = await Snes.start({ canvas, slug: 'x' }, new ArrayBuffer(8));
  assert.equal(calls, 2);
  player.destroy();
});

test('releasing a key while Ctrl is held still clears the latched input', async () => {
  const { Snes, canvas, buttons, fire } = makeEnv((mod) => () => Promise.resolve(mod));
  const player = await Snes.start({ canvas, slug: 'x' }, new ArrayBuffer(8));
  fire('keydown', keyEv('ArrowRight'));
  player.applyInput();
  assert.deepEqual(buttons.filter(([bit]) => bit === 7).at(-1), [7, 1]);
  fire('keyup', keyEv('ArrowRight', { ctrlKey: true }));
  player.applyInput();
  assert.deepEqual(buttons.filter(([bit]) => bit === 7).at(-1), [7, 0]);
  player.destroy();
});

test('a modified key press does not press the button', async () => {
  const { Snes, canvas, buttons, fire } = makeEnv((mod) => () => Promise.resolve(mod));
  const player = await Snes.start({ canvas, slug: 'x' }, new ArrayBuffer(8));
  fire('keydown', keyEv('ArrowRight', { ctrlKey: true }));
  player.applyInput();
  assert.equal(buttons.some(([bit, v]) => bit === 7 && v === 1), false);
  player.destroy();
});

test('an abandoned start never touches the shared SNES core, canvas or listeners', async () => {
  let release, current = true, creates = 0;
  const { Snes, canvas, mod, listeners } = makeEnv((core) => {
    const delayed = new Promise(resolve => { release = () => resolve(core); });
    return () => delayed;
  });
  mod._ls_create = () => ++creates;
  const pending = Snes.start({ canvas, slug: 'old', isCurrent: () => current }, new ArrayBuffer(8));
  current = false;
  release();
  const abandoned = await pending;
  assert.equal(creates, 0);
  assert.equal(abandoned, null);
  assert.deepEqual(canvas.style, {});
  assert.deepEqual(listeners, { window: {}, document: {} });
  const player = await Snes.start({ canvas, slug: 'new', isCurrent: () => true }, new ArrayBuffer(8));
  assert.equal(creates, 1);
  player.destroy();
});

test('touch setButton drives bits and releaseAllButtons clears masks', async () => {
  const { Snes, canvas, buttons } = makeEnv((mod) => () => Promise.resolve(mod));
  const player = await Snes.start({ canvas, slug: 'x' }, new ArrayBuffer(8));
  player.setButton('a', true); player.setButton('left', true); player.applyInput();
  assert.deepEqual(buttons.filter(([b]) => b === 8).at(-1), [8, 1]);
  assert.deepEqual(buttons.filter(([b]) => b === 6).at(-1), [6, 1]);
  player.keyMask = 1; player.releaseAllButtons();
  assert.equal(player.touchMask, 0); assert.equal(player.keyMask, 0);
  player.destroy();
});

test('key and touch masks are independent in both release orders', async () => {
  const { Snes, canvas, buttons, fire } = makeEnv((mod) => () => Promise.resolve(mod));
  const player = await Snes.start({ canvas, slug: 'x' }, new ArrayBuffer(8));
  fire('keydown', keyEv('ArrowRight')); player.setButton('right', true); player.applyInput();
  player.setButton('right', false); player.applyInput();
  assert.deepEqual(buttons.filter(([b]) => b === 7).at(-1), [7, 1]);
  fire('keyup', keyEv('ArrowRight')); player.applyInput();
  assert.deepEqual(buttons.filter(([b]) => b === 7).at(-1), [7, 0]);
  player.setButton('right', true); fire('keydown', keyEv('ArrowRight')); fire('keyup', keyEv('ArrowRight')); player.applyInput();
  assert.deepEqual(buttons.filter(([b]) => b === 7).at(-1), [7, 1]);
  player.setButton('right', false); player.applyInput();
  assert.deepEqual(buttons.filter(([b]) => b === 7).at(-1), [7, 0]);
  // Both shifts map to Select: releasing one shift keeps the other.
  fire('keydown', keyEv('ShiftLeft')); fire('keydown', keyEv('ShiftRight')); fire('keyup', keyEv('ShiftLeft')); player.applyInput();
  assert.deepEqual(buttons.filter(([b]) => b === 2).at(-1), [2, 1]);
  fire('keyup', keyEv('ShiftRight')); player.applyInput();
  assert.deepEqual(buttons.filter(([b]) => b === 2).at(-1), [2, 0]);
  player.destroy();
});

test('blur, hide and Escape push zeroed input to the core', async () => {
  const env = makeEnv((mod) => () => Promise.resolve(mod));
  const { Snes, canvas, fire, fireDoc, buttons } = env;
  env.document.hidden = false;
  const player = await Snes.start({ canvas, slug: 'x' }, new ArrayBuffer(8));
  const last = (bit) => buttons.filter(([b]) => b === bit).at(-1);
  const hold = () => { fire('keydown', keyEv('ArrowRight')); player.setButton('right', true); player.applyInput(); assert.deepEqual(last(7), [7, 1]); };
  hold();
  fire('blur'); assert.equal(player.keyMask, 0); assert.equal(player.touchMask, 0);
  assert.deepEqual(last(7), [7, 0], 'blur must write 0 to the core, not just clear the mask');
  hold();
  env.document.hidden = true; fireDoc('visibilitychange');
  assert.equal(player.keyMask, 0); assert.equal(player.touchMask, 0);
  assert.deepEqual(last(7), [7, 0], 'hide must write 0 to the core');
  env.document.hidden = false;
  hold();
  env.document.activeElement = canvas; canvas.blur = () => {};
  fire('keydown', keyEv('Escape')); assert.equal(player.keyMask, 0); assert.equal(player.touchMask, 0);
  assert.deepEqual(last(7), [7, 0], 'Escape must write 0 to the core');
  player.destroy();
});

test('releaseAllButtons pushes zero to the core; releaseTouchButtons keeps keyboard input', async () => {
  const { Snes, canvas, buttons, fire } = makeEnv((mod) => () => Promise.resolve(mod));
  const player = await Snes.start({ canvas, slug: 'x' }, new ArrayBuffer(8));
  const last = (bit) => buttons.filter(([b]) => b === bit).at(-1);
  fire('keydown', keyEv('ArrowRight')); player.setButton('right', true); player.applyInput();
  assert.deepEqual(last(7), [7, 1]);
  player.releaseTouchButtons();
  assert.equal(player.touchMask, 0); assert.equal(player.keyMask, 1 << 7);
  assert.deepEqual(last(7), [7, 1], 'touch release must keep a held keyboard key down in the core');
  player.setButton('right', true); player.applyInput();
  player.releaseAllButtons();
  assert.equal(player.touchMask, 0); assert.equal(player.keyMask, 0);
  assert.deepEqual(last(7), [7, 0], 'releaseAllButtons must write 0 to the core immediately');
  player.destroy();
});

test('autorepeat never re-acquires cleared ownership but suppresses defaults while held', async () => {
  const { Snes, canvas, buttons, fire } = makeEnv((mod) => () => Promise.resolve(mod));
  const player = await Snes.start({ canvas, slug: 'x' }, new ArrayBuffer(8));
  const last = (bit) => buttons.filter(([b]) => b === bit).at(-1);
  let prevented = 0;
  const pd = () => { prevented += 1; };
  fire('keydown', keyEv('ArrowDown', { preventDefault: pd }));
  fire('keydown', keyEv('ArrowDown', { repeat: true, preventDefault: pd }));
  assert.equal(prevented, 2, 'repeat of a held key must still suppress the browser default');
  player.applyInput(); assert.deepEqual(last(5), [5, 1]);
  fire('blur');
  assert.deepEqual(last(5), [5, 0]);
  prevented = 0;
  fire('keydown', keyEv('ArrowDown', { repeat: true, preventDefault: pd }));
  player.applyInput();
  assert.deepEqual(last(5), [5, 0], 'stale autorepeat after blur must not press the button');
  assert.equal(player.heldCodes.has('ArrowDown'), false);
  player.destroy();
});

test('integerScale honours dpr, maxScale and requestedScale', () => {
  const { Snes } = makeEnv((mod) => () => Promise.resolve(mod));
  for (const dpr of [1, 1.25, 1.5, 2]) {
    const fit = Snes.integerScale(300, dpr);
    assert.equal(fit.scale, Math.max(1, Math.floor((300 * dpr) / Snes.WIDTH)));
    assert.equal(fit.cssWidth, (Snes.WIDTH * fit.scale) / dpr);
    assert.equal(fit.cssHeight, (Snes.HEIGHT * fit.scale) / dpr);
    assert.ok(fit.cssWidth <= 300);
    const native = Snes.integerScale(768, dpr, 1);
    assert.equal(native.scale, Math.floor(dpr));
    assert.ok(native.cssWidth <= Snes.WIDTH);
  }
  assert.equal(Snes.integerScale(300, 1, 1).scale, 1);
  assert.equal(Snes.integerScale(300, 1, 1).cssWidth, Snes.WIDTH);
  assert.equal(Snes.integerScale(300, 1, 1).cssHeight, Snes.HEIGHT);
  assert.equal(Snes.integerScale(532, 1, 3).scale, 2);
  assert.equal(Snes.integerScale(532, 1, 3, 3).scale, 2);
  assert.equal(Snes.integerScale(532, 1, 3, 99).scale, 2);
  assert.equal(Snes.integerScale(768, 1, 3, 3).scale, 3);
  assert.equal(Snes.integerScale(200, 1, 3, 2).scale, 1);
  // The request and cap are CSS factors, but scale counts whole device pixels.
  const hiDpi = Snes.integerScale(1024, 2, 3, 3);
  assert.equal(hiDpi.scale, 6);
  assert.equal(hiDpi.cssWidth, Snes.WIDTH * 3);
  assert.equal(hiDpi.cssHeight, Snes.HEIGHT * 3);
  assert.equal(Snes.integerScale(1024, 2, 3, 99).scale, 6);
  assert.equal(Snes.integerScale(768, 2, 2, 3).scale, 4);
});

test('integerScale keeps a one-device-pixel floor below DPR 1', () => {
  const { Snes } = makeEnv((mod) => () => Promise.resolve(mod));
  // The floor is max(1, floor(scale * dpr)), not floor(scale * dpr):
  // floor(1 * 0.9) is 0, but a canvas cannot draw zero whole device pixels.
  // The 1x request therefore stays at one device pixel, which in CSS terms
  // exceeds the nominal 256x224 cap (~284.44x248.89 at DPR 0.9). This is
  // the documented exception to CSS-only limits; the aspect ratio holds
  // and the host (ample here) fits it. It is not a DPR >= 1 regression.
  for (const [dpr, cssW, cssH] of [[0.75, 256 / 0.75, 224 / 0.75], [0.9, 256 / 0.9, 224 / 0.9]]) {
    const native = Snes.integerScale(768, dpr, 1);
    assert.equal(native.scale, 1, `DPR ${dpr}: floor(1 * dpr) is 0, floor must keep 1`);
    assert.notEqual(native.scale, Math.floor(dpr), 'negative control: zero device pixels would fail');
    assert.ok(Math.abs(native.cssWidth - cssW) < 1e-9, `DPR ${dpr}: ${native.cssWidth} != ${cssW}`);
    assert.ok(Math.abs(native.cssHeight - cssH) < 1e-9, `DPR ${dpr}: ${native.cssHeight} != ${cssH}`);
    assert.ok(native.cssWidth > Snes.WIDTH, `DPR ${dpr}: CSS width must exceed the nominal native cap`);
    assert.ok(Math.abs(native.cssWidth * Snes.HEIGHT - native.cssHeight * Snes.WIDTH) < 1e-6, 'aspect ratio must hold');
    // A larger request still lands on whole device pixels.
    const two = Snes.integerScale(768, dpr, 3, 2);
    assert.equal(two.scale, 1, `DPR ${dpr}: floor(2 * dpr) caps at 1 device pixel`);
    assert.equal(two.cssWidth, native.cssWidth);
    // A request above maxScale is capped by maxScale, not by the DPR floor.
    assert.equal(Snes.integerScale(768, dpr, 2, 3).scale, 1);
  }
  // The same floor applies to the unconstrained Auto path when the host fits.
  const auto = Snes.integerScale(768, 0.9);
  assert.equal(auto.scale, 2, 'host fits floor(768 * 0.9 / 256) = 2 device pixels');
  // DPR >= 1 limits are unchanged: the cap is the largest whole device
  // multiple that fits, and 1x at DPR 2 still draws 2 device pixels.
  assert.equal(Snes.integerScale(768, 1, 1).scale, 1);
  assert.equal(Snes.integerScale(768, 2, 1).scale, 2);
  assert.equal(Snes.integerScale(768, 1.25, 1).scale, 1);
  assert.equal(Snes.integerScale(768, 1.5, 1).scale, 1);
  assert.equal(Snes.integerScale(300, 1.5, 1).scale, 1, 'narrow host must not upscale 1x');
});

test('fit uses responsive sizing only with a host and a fitting trigger', async () => {
  const noHost = makeEnv((mod) => () => Promise.resolve(mod));
  await noHost.Snes.start({ canvas: noHost.canvas, slug: 'x' }, new ArrayBuffer(8));
  assert.equal(noHost.canvas.style.width, SnesWidth(noHost) + 'px');

  for (const [dpr, avail] of [[1, 220], [2, 220]]) {
    const env = makeEnv((mod) => () => Promise.resolve(mod), { dpr, parentWidth: avail, innerWidth: 1280 });
    await env.Snes.start({ canvas: env.canvas, slug: 'x', maxScale: 4 }, new ArrayBuffer(8));
    assert.equal(env.canvas.style.width, '100%');
    assert.equal(env.canvas.style.aspectRatio, '256 / 224');
  }
  for (const [dpr, avail, expected] of [[1, 532, 2], [2, 532, 4]]) {
    const env = makeEnv((mod) => () => Promise.resolve(mod), { dpr, parentWidth: avail, innerWidth: 1280 });
    await env.Snes.start({ canvas: env.canvas, slug: 'x', maxScale: 4 }, new ArrayBuffer(8));
    assert.equal(env.canvas.style.width, (env.Snes.WIDTH * expected) / dpr + 'px');
    assert.equal(env.canvas.style.height, (env.Snes.HEIGHT * expected) / dpr + 'px');
  }

  const narrow = makeEnv((mod) => () => Promise.resolve(mod), { parentWidth: 532, innerWidth: 390, dpr: 2 });
  await narrow.Snes.start({ canvas: narrow.canvas, slug: 'x' }, new ArrayBuffer(8));
  assert.equal(narrow.canvas.style.width, '100%');
  assert.equal(narrow.canvas.style.aspectRatio, '256 / 224');

  const zeroHost = makeEnv((mod) => () => Promise.resolve(mod), { parentWidth: 0 });
  await zeroHost.Snes.start({ canvas: zeroHost.canvas, slug: 'x' }, new ArrayBuffer(8));
  assert.equal(zeroHost.canvas.style.width, '256px');
  assert.equal(zeroHost.canvas.style.height, '224px');
  assert.equal(zeroHost.canvas.style.aspectRatio, '');
});

function SnesWidth(env) {
  return env.Snes.WIDTH;
}

test('setScaleMode applies native and integer caps, fit responds to orientationchange', async () => {
  const env = makeEnv((mod) => () => Promise.resolve(mod), { parentWidth: 532, innerWidth: 1280, dpr: 1 });
  const player = await env.Snes.start({ canvas: env.canvas, slug: 'x' }, new ArrayBuffer(8));
  assert.equal(env.canvas.style.width, '512px');
  player.setScaleMode(1, 4);
  assert.equal(env.canvas.style.width, '256px');
  player.setScaleMode('fit', 4);
  assert.equal(env.canvas.style.width, '100%');
  player.setScaleMode(3, 1);
  assert.equal(env.canvas.style.width, '256px');
  // Native cap disables responsive auto even when the viewport is narrow.
  env.window.innerWidth = 390;
  env.fire('orientationchange');
  assert.equal(env.canvas.style.width, '256px');
  player.setScaleMode('auto', 3);
  env.fire('orientationchange');
  assert.equal(env.canvas.style.width, '100%');
  env.window.innerWidth = 1280;
  player.setScaleMode(3, 3);
  env.fire('resize');
  assert.equal(env.canvas.style.width, '512px');
  player.destroy();
  // Native-only can shrink to avoid overflow, but cannot expand past 1x.
  for (const parentWidth of [120, 220, 300, 390]) {
    const view = makeEnv((mod) => () => Promise.resolve(mod), { parentWidth, innerWidth: 390, dpr: 2 });
    const native = await view.Snes.start({ canvas: view.canvas, slug: 'x', maxScale: 1 }, new ArrayBuffer(8));
    assert.equal(view.canvas.style.width, parentWidth < 256 ? '100%' : '256px');
    assert.equal(view.canvas.style.height, parentWidth < 256 ? 'auto' : '224px');
    assert.equal(view.canvas.style.aspectRatio, parentWidth < 256 ? '256 / 224' : '');
    native.destroy();
  }
});
