// Page bootstrap for the teleprinter room: wires the core, pacer, ink and view to the page's controls.
// This file owns the clock (performance.now) and the frame loop; the modules it wires never read time.
import { createTeletype } from './device.js';
import { createPacer } from './pacing.js';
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

let pacer;
const room = createRoom({
  els, tty, ribbon,
  slotMs: () => pacer.slotMs(),
  reducedMotion: () => motion.matches,
  seed: 1974,
});
pacer = createPacer({ now: () => performance.now(), send: (code) => room.receive(code) });

// Frame loop: runs only while characters are waiting.
let looping = false;
function loop() {
  pacer.tick();
  if (pacer.pending()) requestAnimationFrame(loop); else looping = false;
}
function send(text) {
  pacer.enqueue(text);
  if (pacer.pending() && !looping) { looping = true; requestAnimationFrame(loop); }
}

// Keys go straight to the printer (the line is the printer's own copy; local echo is a later ticket).
const keys = $('keys');
keys.addEventListener('input', (e) => {
  if (e.data) send(e.data);
  keys.value = '';
});
keys.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); send('\r\n'); }
});

for (const radio of document.querySelectorAll('input[name="speed"]')) {
  radio.addEventListener('change', () => { if (radio.checked) { pacer.setSpeed(radio.value); loop(); } });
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
window.dmkTty = { tty, pacer, room, send };
