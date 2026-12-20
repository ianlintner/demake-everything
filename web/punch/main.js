// Page bootstrap for the punch room. Together with room.js this is the only
// module allowed to touch the DOM or the window object. It owns the physical
// keyboard bridge; the core and renderer stay clockless and DOM-free.

import { createDeck } from './carddeck.js';
import { createRoom } from './room.js';

const deck = createDeck();
const room = createRoom({ deck, now: () => performance.now() });

// The printer pacer is clocked by the page; the core itself reads no clock.
// requestAnimationFrame keeps 1x at the chosen 600 LPM and drains instantly at that speed.
function frame() {
  if (room.nextDelay() !== null) room.tick();
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

// Physical typing goes straight to the active card. Typing in the source
// editor or any form control belongs to that control, not to the keypunch.
const isTypingTarget = (target) => target instanceof HTMLElement
  && (target.isContentEditable || /^(TEXTAREA|INPUT|SELECT)$/.test(target.tagName));

document.addEventListener('keydown', (event) => {
  if (isTypingTarget(event.target) || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.key.length !== 1) return;
  if (!/[\x20-\x7e]/.test(event.key)) return;
  event.preventDefault();
  room.pressKey(event.key);
});

// Read-only test hook, matching the __dmkTty.state convention: every read
// returns a fresh snapshot so page scripts cannot mutate the core by accident.
Object.defineProperty(window, '__dmkPunch', {
  value: Object.freeze({
    get state() { return room.state(); },
  }),
  writable: false,
  configurable: false,
});
