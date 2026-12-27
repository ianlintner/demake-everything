// Page bootstrap for the teleprinter room: wires the core, pacer, ink and view to the page's controls.
// This file owns the clock (performance.now) and the frame loop; the modules it wires never read time.
import { createTeletype } from './device.js';
import { createStation } from './station.js';
import { ROLL_LINES } from './faults.js';
import { createRibbon } from './ink.js';
import { createRoom, VISIBLE_LINES } from './room.js';

const $ = (id) => document.getElementById(id);
const motion = window.matchMedia('(prefers-reduced-motion: reduce)');

const tty = createTeletype();
const ribbon = createRibbon();
const els = {
  viewport: $('paper'), lines: $('paper-lines'), head: $('head'), meter: $('ribbon-meter'), meterText: $('ribbon-pct'),
};
els.viewport.style.setProperty('--visible-lines', String(VISIBLE_LINES));

let station;
const room = createRoom({
  els, tty, ribbon,
  slotMs: () => station.pacer.slotMs(),
  reducedMotion: () => motion.matches,
  seed: 1974,
});
// Local echo (D19): with nothing connected, typed characters go through the pacer and the core, so they
// print at the selected pace. Paper-out and jam (D9) start off; the station holds characters while one is on.
station = createStation({ now: () => performance.now(), receive: (code) => room.receive(code), faultOptions: { seed: 1974 } });

// The tape and fault controls, and the state the browser check reads back.
const ui = {
  tapePlay: $('tape-play'), tapeStop: $('tape-stop'), paperOut: $('fault-paper-out'), jam: $('fault-jam'),
  status: $('fault-status'), reload: $('reload-roll'), clearJam: $('clear-jam'),
};
function sync() {
  const stopped = station.faults.stopped();
  const s = station.faults.state();
  els.viewport.dataset.fault = stopped ?? 'none';
  els.viewport.dataset.tape = station.tapePlaying() ? 'playing' : 'idle';
  ui.tapePlay.disabled = station.tapePlaying();
  ui.tapeStop.disabled = !station.tapePlaying();
  ui.reload.disabled = stopped !== 'paper-out';
  ui.clearJam.disabled = stopped !== 'jam';
  if (stopped === 'paper-out') ui.status.textContent = 'Out of paper. Input is held; load a new roll to go on.';
  else if (stopped === 'jam') ui.status.textContent = 'The paper feed is jammed. Input is held; clear the jam to go on.';
  else if (s.paperOut) ui.status.textContent = `Paper roll: ${Math.max(0, s.rollLines - s.linesFed)} lines left.`;
  else ui.status.textContent = 'No fault.';
}

// Frame loop: runs only while characters are waiting and not held.
let looping = false;
function loop() {
  station.tick();
  sync();
  if (station.active()) requestAnimationFrame(loop); else looping = false;
}
function kick() {
  station.tick();
  sync();
  if (station.active() && !looping) { looping = true; requestAnimationFrame(loop); }
}
function send(text) { station.type(text); kick(); }

// Keys go to the printer through the pacer (local echo); the line is the printer's own copy.
const keys = $('keys');
keys.addEventListener('input', (e) => {
  if (e.data) send(e.data);
  keys.value = '';
});
keys.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); send('\r\n'); }
});

ui.tapePlay.addEventListener('click', () => { station.playTape(); kick(); });
ui.tapeStop.addEventListener('click', () => { station.stopTape(); kick(); });
ui.paperOut.addEventListener('change', () => { station.faults.setPaperOut(ui.paperOut.checked); kick(); });
ui.jam.addEventListener('change', () => { station.faults.setJam(ui.jam.checked); kick(); });
ui.reload.addEventListener('click', () => { station.reload(); kick(); });
ui.clearJam.addEventListener('click', () => { station.clearJam(); kick(); });
$('roll-length').textContent = String(ROLL_LINES);

for (const radio of document.querySelectorAll('input[name="speed"]')) {
  radio.addEventListener('change', () => { if (radio.checked) { station.pacer.setSpeed(radio.value); kick(); } });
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
window.dmkTty = { tty, pacer: station.pacer, station, room, send };
sync();
