// Page bootstrap for the teleprinter room: wires the core, pacer, ink and view to the page's controls.
// This file owns the clock (performance.now) and the frame loop; the modules it wires never read time.
import { createTeletype } from './device.js';
import { createStation } from './station.js';
import { ROLL_LINES } from './faults.js';
import { createRibbon } from './ink.js';
import { createRoom, VISIBLE_LINES } from './room.js';
import { createKeyboard } from './keyboard.js';
import { keyRows, keyForEvent, keyState } from './keys-ui.js';

const $ = (id) => document.getElementById(id);
const motion = window.matchMedia('(prefers-reduced-motion: reduce)');

const tty = createTeletype();
const ribbon = createRibbon();
const els = {
  viewport: $('paper'), lines: $('paper-lines'), head: $('head'), meter: $('ribbon-meter'), meterText: $('ribbon-pct'),
};
els.viewport.style.setProperty('--visible-lines', String(VISIBLE_LINES));

// Frozen clock: while OFF, time supplied to the station (and keyboard) stands still.
let offSince = null; let accumulatedOff = 0;
const frozenNow = () => performance.now() - accumulatedOff - (offSince === null ? 0 : performance.now() - offSince);

let station;
const room = createRoom({
  els, tty, ribbon,
  slotMs: () => station.pacer.slotMs(),
  reducedMotion: () => motion.matches,
  seed: 1974,
});
// Local echo (D19): with nothing connected, typed characters go through the pacer and the core, so they
// print at the selected pace. Paper-out and jam (D9) start off; the station holds characters while one is on.
station = createStation({ now: frozenNow, receive: (code) => room.receive(code), faultOptions: { seed: 1974 } });
const keyboard = createKeyboard({
  nowMs: frozenNow,
  onLocalByte: (byte) => station.pacer.enqueue([byte]),
  onLineByte: () => {},
  onBreak: () => {},
  onCoreEvent: () => {},
  lineLoopback: true,
});
function setMode(mode) {
  const wasOff = keyboard.state().switchMode === 'off';
  if (mode === 'off' && !wasOff) offSince = performance.now();
  if (mode !== 'off' && wasOff && offSince !== null) { accumulatedOff += performance.now() - offSince; offSince = null; }
  if (mode === 'off') station.stopTape();
  keyboard.setSwitch(mode);
  sync(); kick();
}

// The tape and fault controls, and the state the browser check reads back.
const ui = {
  tapePlay: $('tape-play'), tapeStop: $('tape-stop'), paperOut: $('fault-paper-out'), jam: $('fault-jam'),
  status: $('fault-status'), reload: $('reload-roll'), clearJam: $('clear-jam'),
};
function sync() {
  const off = keyboard.state().switchMode === 'off';
  const stopped = station.faults.stopped();
  const s = station.faults.state();
  els.viewport.dataset.fault = stopped ?? 'none';
  els.viewport.dataset.tape = station.tapePlaying() ? 'playing' : 'idle';
  ui.tapePlay.disabled = off || station.tapePlaying();
  ui.tapeStop.disabled = off || !station.tapePlaying();
  ui.paperOut.disabled = off; ui.jam.disabled = off;
  ui.reload.disabled = off || stopped !== 'paper-out';
  ui.clearJam.disabled = off || stopped !== 'jam';
  for (const radio of document.querySelectorAll('input[name="speed"]')) radio.disabled = off;
  $('ribbon-replace').disabled = off;
  const power = $('tty-power'); if (power) { power.dataset.off = String(off); power.textContent = off ? 'POWER OFF' : 'POWER ON'; }
  for (const radio of document.querySelectorAll('input[name="tty-mode"]')) radio.checked = radio.value === keyboard.state().switchMode;
  const snap = keyboard.state();
  for (const btn of document.querySelectorAll('[data-tty-key]')) {
    const st = keyState(btn.dataset.ttyKey, snap);
    btn.disabled = st.disabled; btn.classList.toggle('tty-key--down', st.down);
  }
  if (stopped === 'paper-out') ui.status.textContent = 'Out of paper. Input is held; load a new roll to go on.';
  else if (stopped === 'jam') ui.status.textContent = 'The paper feed is jammed. Input is held; clear the jam to go on.';
  else if (s.paperOut) ui.status.textContent = `Paper roll: ${Math.max(0, s.rollLines - s.linesFed)} lines left.`;
  else ui.status.textContent = 'No fault.';
}

const held = () => keyboard.state().switchMode === 'off' || station.blocked() || station.faults.stopped() !== null;
function work() { return station.active() || keyboard.active(); }
// Frame loop: runs only while characters are waiting and not held.
let looping = false;
function loop() {
  if (keyboard.state().switchMode === 'off') { looping = false; return; }
  station.tick();
  if (!held()) keyboard.step();
  sync();
  if (work() && !held() && !looping) { looping = true; requestAnimationFrame(loop); }
  else if (work() && !held()) requestAnimationFrame(loop); else looping = false;
}
function kick() {
  if (keyboard.state().switchMode === 'off') { sync(); looping = false; return; }
  station.tick();
  if (!held()) keyboard.step();
  sync();
  if (work() && !held() && !looping) { looping = true; requestAnimationFrame(loop); }
}
function send(text) { if (keyboard.state().switchMode === 'off') return; station.type(text); kick(); }

// #keys routes through the same keyboard switch boundary.
const keys = $('keys');
function routeKeysText(data) {
  for (const ch of data) {
    let code = ch.codePointAt(0);
    if (code >= 97 && code <= 122) code -= 32;
    if (code < 0 || code > 0xff) continue;
    keyboard.routeByte(code);
  }
  kick();
}
keys.addEventListener('input', (e) => {
  if (e.data) routeKeysText(e.data);
  keys.value = '';
});
keys.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); keyboard.routeByte(13); keyboard.routeByte(10); kick(); }
});

// Period keyboard: build rows, pointer and physical handling.
const keyButtons = new Map();
const kbRoot = $('tty-keyboard');
for (const row of keyRows()) {
  const rowEl = document.createElement('div'); rowEl.className = 'tty-key-row';
  for (const id of row) {
    const btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'tty-key'; btn.dataset.ttyKey = id;
    btn.textContent = id.replaceAll('_', ' '); btn.setAttribute('aria-label', id.replaceAll('_', ' '));
    keyButtons.set(id, btn); rowEl.append(btn);
  }
  kbRoot.append(rowEl);
}
const owners = new Map(); // ownerKey -> keyId
let pointerPress = false;
function pressOwner(ownerKey, id) {
  if (owners.has(ownerKey) || keyboard.state().switchMode === 'off') { owners.set(ownerKey, id); return; }
  if ([...owners.values()].includes(id) && !['SHIFT','CTRL','REPT'].includes(id)) return;
  owners.set(ownerKey, id);
  if (keyboard.pressKey(id)) { btnFollow(id); sync(); kick(); }
}
function releaseOwner(ownerKey) {
  if (!owners.has(ownerKey)) return;
  const id = owners.get(ownerKey); owners.delete(ownerKey);
  if (![...owners.values()].includes(id)) { keyboard.releaseKey(id); sync(); }
}
function btnFollow(id) { keyButtons.get(id)?.scrollIntoView({ inline: 'nearest', block: 'nearest' }); }
for (const [id, btn] of keyButtons) {
  btn.addEventListener('pointerdown', (e) => {
    if (e.button !== undefined && e.button !== 0) return;
    pointerPress = true;
    try { btn.setPointerCapture(e.pointerId); } catch { /* capture is best-effort */ }
    btn.focus(); pressOwner(`pointer:${e.pointerId}`, id);
  });
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    btn.addEventListener(type, (e) => { releaseOwner(`pointer:${e.pointerId}`); });
  }
  btn.addEventListener('click', () => {
    if (pointerPress) { pointerPress = false; return; }
    // Keyboard / assistive activation: press and release.
    pressOwner(`click:${id}`, id); releaseOwner(`click:${id}`);
  });
}
function isEditable(target) {
  return target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable);
}
window.addEventListener('keydown', (e) => {
  if (e.repeat || e.metaKey || e.altKey) return;
  if (e.key === 'F5' || e.key === 'F12') return;
  if (e.ctrlKey && typeof e.key === 'string' && e.key.toLowerCase() === 'r') return;
  const target = e.target;
  if (isEditable(target)) return;
  if (target && target.tagName === 'BUTTON' && (e.key === 'Enter' || e.key === ' ')) return;
  if (target && target.tagName === 'INPUT' && target.type === 'radio') return;
  const id = keyForEvent(e);
  if (!id) return;
  e.preventDefault();
  pressOwner(`key:${e.code}`, id);
});
window.addEventListener('keyup', (e) => {
  const id = keyForEvent(e);
  if (!id) return;
  releaseOwner(`key:${e.code}`);
  if (![...owners.values()].includes(id)) sync();
});
function clearHolds() { owners.clear(); keyboard.releaseAll(); sync(); }
window.addEventListener('blur', clearHolds);
document.addEventListener('visibilitychange', () => { if (document.hidden) clearHolds(); });
for (const radio of document.querySelectorAll('input[name="tty-mode"]')) {
  radio.addEventListener('change', () => { if (radio.checked) setMode(radio.value); });
}
$('tty-loopback').addEventListener('change', (e) => keyboard.setLineLoopback(e.target.checked));

ui.tapePlay.addEventListener('click', () => { station.playTape(); kick(); });
ui.tapeStop.addEventListener('click', () => { station.stopTape(); kick(); });
ui.paperOut.addEventListener('change', () => { station.faults.setPaperOut(ui.paperOut.checked); kick(); });
ui.jam.addEventListener('change', () => { station.faults.setJam(ui.jam.checked); kick(); });
ui.reload.addEventListener('click', () => { station.reload(); kick(); });
ui.clearJam.addEventListener('click', () => { station.clearJam(); kick(); });
$('roll-length').textContent = String(ROLL_LINES);

for (const radio of document.querySelectorAll('input[name="speed"]')) {
  radio.addEventListener('change', () => { if (radio.checked) { station.pacer.setSpeed(radio.value); keyboard.setSpeed(radio.value); kick(); } });
}
$('ribbon-replace').addEventListener('click', () => room.replaceRibbon());

// Scrollback (D7): wheel and drag on the paper read the roll back; any new output snaps it to the print line.
els.viewport.addEventListener('wheel', (e) => { e.preventDefault(); room.wheel(e.deltaY, e.deltaMode); }, { passive: false });
els.viewport.addEventListener('pointerdown', (e) => {
  if (e.button !== 0 || e.target.closest('.tear-bar')) return;
  els.viewport.setPointerCapture(e.pointerId);
  room.dragStart(e.clientY);
});
els.viewport.addEventListener('pointermove', (e) => room.dragMove(e.clientY));
for (const type of ['pointerup', 'pointercancel']) els.viewport.addEventListener(type, () => room.dragEnd());

// Tear-off (D8): the part printed since the last tear is offered as text, PNG and PDF, made in the page.
const torn = $('torn');
const tornLinks = $('torn-links');
let tornCount = 0;
let tornUrls = [];
function offer(piece) {
  for (const url of tornUrls) URL.revokeObjectURL(url);
  tornUrls = [];
  tornCount += 1;
  tornLinks.replaceChildren();
  const files = [
    ['Text', 'txt', 'text/plain', piece.text],
    ['PNG picture', 'png', 'image/png', piece.png],
    ['PDF', 'pdf', 'application/pdf', piece.pdf],
  ];
  for (const [label, ext, type, data] of files) {
    const url = URL.createObjectURL(new Blob([data], { type }));
    tornUrls.push(url);
    const a = document.createElement('a');
    a.href = url;
    a.download = `teleprinter-roll-${tornCount}.${ext}`;
    a.textContent = `${label} (${a.download})`;
    a.dataset.kind = ext;
    const li = document.createElement('li');
    li.append(a);
    tornLinks.append(li);
  }
  $('torn-count').textContent = `${piece.to - piece.from} line${piece.to - piece.from === 1 ? '' : 's'}`;
  torn.hidden = false;
}
function tearOff() {
  const piece = room.tear();
  if (piece) offer(piece);
}
$('tear-off').addEventListener('click', tearOff);
$('tear-bar').addEventListener('click', tearOff);

// A hook for the page's later features and for the browser check.
window.dmkTty = { tty, pacer: station.pacer, station, room, send, keyboard };
window.__dmkTty = {
  get state() {
    const s = keyboard.state();
    return { switchMode: s.switchMode, lineLoopback: s.lineLoopback, lineByteCount: s.lineByteCount, localByteCount: s.localByteCount, latchedKey: s.latchedKey, modifiers: { ...s.modifiers } };
  },
};
sync();
