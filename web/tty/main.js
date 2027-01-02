// Page bootstrap for the teleprinter room: wires the core, pacer, ink and view to the page's controls.
// This file owns the clock (performance.now) and the frame loop; the modules it wires never read time.
import { createTeletype } from './device.js';
import { createStation } from './station.js';
import { ROLL_LINES } from './faults.js';
import { createRibbon } from './ink.js';
import { createRoom, VISIBLE_LINES } from './room.js';
import { createKeyboard } from './keyboard.js';
import { keyRows, keyForEvent, keyState, createKeyOwners, audioState } from './keys-ui.js';
import { createAudioScheduler, createTtySynth } from './audio.js';
function clampVolume(v) {
  const n = typeof v === 'number' && Number.isFinite(v) ? Math.round(v) : 0;
  return Math.min(100, Math.max(0, n));
}
function soundSettingsFromControls({ unlocked, switchMode, keysSoundChecked, printerSoundChecked, volume }) {
  return { unlocked: Boolean(unlocked), switchMode, keysSound: Boolean(keysSoundChecked), printerSound: Boolean(printerSoundChecked), volume: clampVolume(volume) };
}
function makeAudioSnap({ unlocked, keysSound, printerSound, volume, counts, motorActive, activeNodes }) {
  return { unlocked: Boolean(unlocked), keysSound: Boolean(keysSound), printerSound: Boolean(printerSound), volume: clampVolume(volume), counts: { ...counts }, motorActive: Boolean(motorActive), activeNodes };
}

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

let currentSpeed = '1x';
let station;
const room = createRoom({
  els, tty, ribbon,
  slotMs: () => station.pacer.slotMs(),
  reducedMotion: () => motion.matches,
  seed: 1974,
});

// Sound (D14-D16): pure scheduler + lazily gesture-unlocked Web Audio synth.
// The AudioContext factory is lazy; nothing is created until a trusted gesture unlocks it.
let audioUnlocked = false;
let pendingCrSweepMs = null;
const synth = createTtySynth(() => {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  return Ctx ? new Ctx() : null;
});
const scheduler = createAudioScheduler({
  sink: (voice, atMs, gain) => synth.trigger(voice, atMs, gain, voice === 'carriageReturn' ? { sweepMs: pendingCrSweepMs } : undefined),
  nowMs: frozenNow,
});
const soundEls = { keysSound: $('tty-keys-sound'), printerSound: $('tty-printer-sound'), volume: $('tty-volume') };
function soundSettings() {
  return soundSettingsFromControls({
    unlocked: audioUnlocked,
    switchMode: keyboard.state().switchMode,
    keysSoundChecked: soundEls.keysSound ? soundEls.keysSound.checked : true,
    printerSoundChecked: soundEls.printerSound ? soundEls.printerSound.checked : true,
    volume: soundEls.volume ? Number(soundEls.volume.value) : 70,
  });
}
// Reconcile the motor loop against the current settings (start, gain update, or stop).
function syncSound() { scheduler.syncMotor(soundSettings()); }
// Schedule one sound event at delivery; the scheduler applies toggles, OFF/volume mute and instant cooldowns.
function soundEvent(event, speedMode = currentSpeed) {
  return scheduler.schedule(event, speedMode, soundSettings());
}
// Map room.receive(code)'s returned events onto voices; no sound on space/DEL/ignored/fault-held.
function soundForRoomEvent(event) {
  if (event.type === 'print') soundEvent({ type: 'strike' });
  else if (event.type === 'carriage_return') {
    // Match the visual head sweep (head.js): 120..450 ms by column, 0 if still.
    const still = motion.matches || station.pacer.slotMs() <= 0;
    pendingCrSweepMs = still || !event.from ? 0 : Math.round(120 + 330 * (event.from / 72));
    soundEvent({ type: 'cr' });
    pendingCrSweepMs = null;
  }
  else if (event.type === 'line_feed') soundEvent({ type: 'lf' });
  else if (event.type === 'bell') soundEvent({ type: 'bell' });
}
// Unlock only from a trusted user gesture (pointerdown/keydown), never on load.
// The flag is set optimistically so the very first press clacks; a failed
// unlock drops it again. Hidden pages never start the motor.
function gestureUnlock(e) {
  if (e && typeof e.isTrusted === 'boolean' && !e.isTrusted) return;
  audioUnlocked = true;
  const wasHidden = document.hidden;
  synth.unlock().then((ok) => {
    if (document.hidden && !wasHidden) { audioUnlocked = false; synth.stop(); scheduler.reset(); return; }
    audioUnlocked = Boolean(ok);
    if (audioUnlocked) { synth.setVolume(soundEls.volume ? Number(soundEls.volume.value) / 100 : 0.7); syncSound(); }
    sync();
  });
}
window.addEventListener('pointerdown', gestureUnlock, { passive: true, capture: true });
window.addEventListener('keydown', gestureUnlock, { capture: true });

// Local echo (D19): with nothing connected, typed characters go through the pacer and the core, so they
// print at the selected pace. Paper-out and jam (D9) start off; the station holds characters while one is on.
station = createStation({
  now: frozenNow,
  receive: (code) => {
    const events = room.receive(code);
    for (const event of events) soundForRoomEvent(event);
    return events;
  },
  faultOptions: { seed: 1974 },
});
const keyboard = createKeyboard({
  nowMs: frozenNow,
  onLocalByte: (byte) => station.pacer.enqueue([byte]),
  onLineByte: () => {},
  onBreak: () => {},
  onCoreEvent: (coreEvent) => { if (coreEvent?.type === 'key') soundEvent({ type: 'key' }); },
  lineLoopback: true,
});
function setMode(mode) {
  const wasOff = keyboard.state().switchMode === 'off';
  if (mode === 'off' && !wasOff) offSince = performance.now();
  if (mode !== 'off' && wasOff && offSince !== null) { accumulatedOff += performance.now() - offSince; offSince = null; }
  if (mode === 'off') { cancelPending(); clearHolds(); station.stopTape(); audioUnlocked = false; synth.stop(); scheduler.reset(); }
  keyboard.setSwitch(mode);
  clearHolds();
  sync();
  if (mode !== 'off') {
    // The context survives OFF (synth.stop keeps the unlock flag), so
    // returning from OFF must restore the flag before reconciling the motor.
    if (synth.state().unlocked) audioUnlocked = true;
    syncSound();
  }
  kick();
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
  const sound = audioState({
    unlocked: audioUnlocked,
    keysSoundChecked: soundEls.keysSound?.checked ?? true,
    printerSoundChecked: soundEls.printerSound?.checked ?? true,
    volume: soundEls.volume ? Number(soundEls.volume.value) : 70,
  }, keyboard.state());
  if (soundEls.keysSound) soundEls.keysSound.disabled = sound.disabled;
  if (soundEls.printerSound) soundEls.printerSound.disabled = sound.disabled;
  if (soundEls.volume) soundEls.volume.disabled = sound.disabled;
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
// Exactly one pending frame at a time: schedule() is the only requester and
// cancelPending() (on OFF / clearHolds) removes a pending callback.
let frameId = null;
function schedule() {
  if (frameId !== null || keyboard.state().switchMode === 'off') return;
  frameId = requestAnimationFrame(loop);
}
function cancelPending() {
  if (frameId !== null) cancelAnimationFrame(frameId);
  frameId = null;
}
function loop() {
  frameId = null;
  if (keyboard.state().switchMode === 'off') return;
  station.tick();
  if (!held()) keyboard.step();
  sync();
  if (work() && !held()) schedule();
}
function kick() {
  if (keyboard.state().switchMode === 'off') { sync(); return; }
  station.tick();
  if (!held()) keyboard.step();
  sync();
  if (work() && !held()) schedule();
}
function send(text) { if (keyboard.state().switchMode === 'off') return; station.type(text); kick(); }

// #keys routes through the same keyboard switch boundary.
const keys = $('keys');
function routeKeysText(data) {
  for (const ch of data) {
    let code = ch.codePointAt(0);
    if (code >= 97 && code <= 122) code -= 32;
    // Text input accepts only period-printable bytes (0x20..0x5f). Anything
    // else (controls, DEL, parity-tagged bytes, non-ASCII) is ignored here
    // rather than masked into machine input.
    if (code < 0x20 || code > 0x5f) continue;
    if (keyboard.routeByte(code)) soundEvent({ type: 'key' });
  }
  kick();
}
keys.addEventListener('input', (e) => {
  if (e.data) routeKeysText(e.data);
  keys.value = '';
});
keys.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    if (keyboard.routeByte(13)) soundEvent({ type: 'key' });
    if (keyboard.routeByte(10)) soundEvent({ type: 'key' });
    kick();
  }
});

// Period keyboard: build rows, pointer and physical handling.
const keyButtons = new Map();
const kbRoot = $('tty-keyboard');
function keyLabel(id) {
  if (id === '_') return '_';
  if (id === '\\') return '\\';
  return id.replaceAll('_', ' ');
}
function keyAria(id) {
  return keyLabel(id).replaceAll('_', 'underscore');
}
for (const row of keyRows()) {
  const rowEl = document.createElement('div'); rowEl.className = 'tty-key-row';
  for (const id of row) {
    const btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'tty-key'; btn.dataset.ttyKey = id;
    btn.textContent = keyLabel(id); btn.setAttribute('aria-label', keyAria(id));
    keyButtons.set(id, btn); rowEl.append(btn);
  }
  kbRoot.append(rowEl);
}
const owners = createKeyOwners({ pressKey: (id) => keyboard.pressKey(id), releaseKey: (id) => keyboard.releaseKey(id) });
const suppressNextClick = new Set(); // key ids with a pointer-driven click pending
const pointerDowns = new Set(); // `${pointerId}:${id}` presses currently down
function pressOwner(ownerKey, id) {
  const result = owners.press(ownerKey, id);
  if (result === 'first') { btnFollow(id); sync(); kick(); }
  else if (result === 'coalesced') sync();
}
function releaseOwner(ownerKey) {
  if (owners.release(ownerKey) !== null) sync();
}
function btnFollow(id) { keyButtons.get(id)?.scrollIntoView({ inline: 'nearest', block: 'nearest' }); }
for (const [id, btn] of keyButtons) {
  btn.addEventListener('pointerdown', (e) => {
    if (e.button !== undefined && e.button !== 0) return;
    pointerDowns.add(`${e.pointerId}:${id}`);
    try { btn.setPointerCapture(e.pointerId); } catch { /* capture is best-effort */ }
    btn.focus(); pressOwner(`pointer:${e.pointerId}:${id}`, id);
  });
  btn.addEventListener('pointerup', (e) => {
    const key = `${e.pointerId}:${id}`;
    if (!pointerDowns.has(key)) return;
    pointerDowns.delete(key);
    suppressNextClick.add(id); // suppress only the click this pointer press generates
    releaseOwner(`pointer:${e.pointerId}:${id}`);
  });
  btn.addEventListener('pointercancel', (e) => {
    pointerDowns.delete(`${e.pointerId}:${id}`);
    suppressNextClick.delete(id); // cancelled press must not swallow a later activation
    releaseOwner(`pointer:${e.pointerId}:${id}`);
  });
  btn.addEventListener('lostpointercapture', (e) => {
    // May fire after pointerup: keep suppressNextClick so the pending click
    // is still suppressed; only release the hold.
    pointerDowns.delete(`${e.pointerId}:${id}`);
    releaseOwner(`pointer:${e.pointerId}:${id}`);
  });
  btn.addEventListener('click', () => {
    if (suppressNextClick.has(id)) { suppressNextClick.delete(id); return; }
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
  // Physical-key handling is scoped to the keyboard surface: either the
  // focus target itself or a key button inside #tty-keyboard.
  const inKeyboard = target === $('tty-keyboard-target') || (kbRoot && kbRoot.contains(target));
  if (!inKeyboard) return;
  if (isEditable(target)) return;
  if (target && target.tagName === 'BUTTON' && (e.key === 'Enter' || e.key === ' ')) return;
  const id = keyForEvent(e);
  if (!id) return;
  e.preventDefault();
  pressOwner(`key:${e.code}`, id);
});
window.addEventListener('keyup', (e) => {
  // Release by recorded owner (e.code), never re-derive the id: a shifted
  // key value on keyup must not release a different (or no) key.
  releaseOwner(`key:${e.code}`);
});
function clearHolds() {
  owners.clear(); suppressNextClick.clear(); pointerDowns.clear();
  cancelPending(); sync();
}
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
  radio.addEventListener('change', () => {
    if (radio.checked) { currentSpeed = radio.value; scheduler.notifySpeedMode(radio.value); station.pacer.setSpeed(radio.value); keyboard.setSpeed(radio.value); syncSound(); kick(); }
  });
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

// Sound controls (D14-D16): toggles and master volume reconcile the motor; no unlocking here.
if (soundEls.keysSound) soundEls.keysSound.addEventListener('change', () => { syncSound(); });
if (soundEls.printerSound) soundEls.printerSound.addEventListener('change', () => { syncSound(); });
if (soundEls.volume) soundEls.volume.addEventListener('input', () => { synth.setVolume(Number(soundEls.volume.value) / 100); syncSound(); });
window.addEventListener('pagehide', () => { audioUnlocked = false; synth.stop(); scheduler.reset(); });
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { audioUnlocked = false; synth.stop(); scheduler.reset(); }
  else if (synth.state().unlocked) { audioUnlocked = true; syncSound(); } // pageshow path: restart a motor silenced by hiding
});
window.addEventListener('pageshow', () => { if (!document.hidden && synth.state().unlocked) { audioUnlocked = true; syncSound(); } });

function audioSnap() {
  return makeAudioSnap({
    unlocked: audioUnlocked,
    keysSound: soundEls.keysSound?.checked ?? true,
    printerSound: soundEls.printerSound?.checked ?? true,
    volume: soundEls.volume ? Number(soundEls.volume.value) : 70,
    counts: scheduler.counts(),
    motorActive: synth.state().motorActive,
    activeNodes: synth.state().activeNodes,
  });
}

// A hook for the page's later features and for the browser check.
window.dmkTty = { tty, pacer: station.pacer, station, room, send, keyboard, get audio() { return audioSnap(); } };
window.__dmkTty = {
  get state() {
    const s = keyboard.state();
    return {
      switchMode: s.switchMode, lineLoopback: s.lineLoopback, lineByteCount: s.lineByteCount,
      localByteCount: s.localByteCount, latchedKey: s.latchedKey, modifiers: { ...s.modifiers },
      audio: audioSnap(),
    };
  },
};
sync();
