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

// A hook for the page's later features and for the browser check.
window.dmkTty = { tty, pacer, room, send };
