// Unit tests for web/snes.js against a fake core and a minimal DOM (no browser needed).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';

const SRC = readFileSync(fileURLToPath(new URL('../../web/snes.js', import.meta.url)), 'utf8');

function makeEnv(createLakeSnes) {
  const listeners = { window: {}, document: {} };
  const reg = (bag) => (type, fn) => { (bag[type] ??= new Set()).add(fn); };
  const unreg = (bag) => (type, fn) => { bag[type]?.delete(fn); };
  const window = {
    addEventListener: reg(listeners.window), removeEventListener: unreg(listeners.window),
    localStorage: { getItem: () => null, setItem() {} }, devicePixelRatio: 1,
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
  const canvas = { getContext: () => ctx, style: {}, parentElement: null };
  const sandbox = { window, document, navigator: {}, console, atob, btoa,
    requestAnimationFrame: () => 1, cancelAnimationFrame() {}, createLakeSnes: createLakeSnes(mod) };
  vm.runInNewContext(SRC, sandbox);
  const fire = (type, ev) => { for (const fn of [...(listeners.window[type] ?? [])]) fn(ev); };
  return { Snes: window.DmkSnes, canvas, buttons, fire };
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
