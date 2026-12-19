// Teleprinter pacing (D2). DOM-free: it is handed a clock function and a send callback and never reads
// real time itself, so tests drive it with a fake clock and the view drives it from a frame loop.
//
// One character occupies one slot of 1000 / 10 ms at 1x. A character is sent when its slot has passed,
// so 20 characters at 1x are all out 2.0 s after they were queued. 3x divides the slot by three;
// instant sends everything at once, with no tick needed.

export const CHARS_PER_SECOND = 10; // figure cited in SOURCES.md
export const SPEEDS = Object.freeze({ '1x': 1, '3x': 3, instant: Infinity });

const EPSILON = 1e-9;

// options.now: () => milliseconds. options.send: (code) => void, called once per character, in order.
export function createPacer({ now, send }) {
  const queue = [];
  let speedName = '1x';
  let due = null; // clock time at which the head of the queue is sent; null when the queue is empty

  const slotMs = () => (SPEEDS[speedName] === Infinity ? 0 : 1000 / CHARS_PER_SECOND / SPEEDS[speedName]);

  function drain() {
    while (queue.length) send(queue.shift());
    due = null;
  }

  function tick() {
    if (SPEEDS[speedName] === Infinity) { drain(); return; }
    while (queue.length && now() >= due - EPSILON) {
      send(queue.shift());
      due += slotMs();
    }
    if (!queue.length) due = null;
  }

  function enqueue(input) {
    const codes = typeof input === 'string' ? [...input].map((c) => c.codePointAt(0)) : [...input];
    if (!codes.length) return;
    const wasIdle = queue.length === 0;
    queue.push(...codes);
    if (SPEEDS[speedName] === Infinity) { drain(); return; }
    if (wasIdle) due = now() + slotMs(); // an idle pacer starts a fresh slot; it never bursts to catch up
  }

  function setSpeed(name) {
    if (!Object.hasOwn(SPEEDS, name)) throw new Error(`unknown speed: ${name}`);
    const before = slotMs();
    speedName = name;
    if (SPEEDS[name] === Infinity) { drain(); return; }
    if (queue.length && due !== null && before > 0) {
      // Keep the share of the current slot that is already used, so a switch neither stalls nor skips.
      const remaining = Math.max(0, due - now()) / before;
      due = now() + remaining * slotMs();
    } else if (queue.length) {
      due = now() + slotMs();
    }
  }

  function nextDelay() {
    if (!queue.length || due === null) return null;
    return Math.max(0, due - now());
  }

  return {
    enqueue,
    tick,
    setSpeed,
    nextDelay,
    slotMs,
    speed: () => speedName,
    pending: () => queue.length,
  };
}
