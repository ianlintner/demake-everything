// Teleprinter pacing (D2). DOM-free: it is handed a clock function and a send callback and never reads
// real time itself, so tests drive it with a fake clock and the view drives it from a frame loop.
//
// One character occupies one slot of 1000 / 10 ms at 1x. A character is sent when its slot has passed,
// so 20 characters at 1x are all out 2.0 s after they were queued. 3x divides the slot by three;
// instant sends everything at once, with no tick needed.
//
// options.hold (D9): () => boolean. While it is true nothing is sent and nothing is dropped; the queue
// waits. When it turns false the pacer starts a fresh slot, so it never bursts to catch up.

export const CHARS_PER_SECOND = 10; // figure cited in SOURCES.md
export const SPEEDS = Object.freeze({ '1x': 1, '3x': 3, instant: Infinity });

const EPSILON = 1e-9;

// options.now: () => milliseconds. options.send: (code, tag) => void, called once per character, in order.
// options.lead: (code, tag) => codes that must go out just before this character. They join the queue
// ahead of it under its tag, so they are paced, held and removed like any other character.
export function createPacer({ now, send, hold = () => false, lead = () => [] }) {
  let queue = []; // { code, tag, led }
  let speedName = '1x';
  let due = null; // clock time at which the head of the queue is sent; null when the queue is empty or held

  const slotMs = () => (SPEEDS[speedName] === Infinity ? 0 : 1000 / CHARS_PER_SECOND / SPEEDS[speedName]);

  function sendNext() {
    const head = queue[0];
    if (!head.led) { // asked once per character
      head.led = true;
      const before = lead(head.code, head.tag);
      queue.unshift(...before.map((code) => ({ code, tag: head.tag, led: true })));
    }
    const { code, tag } = queue.shift();
    send(code, tag);
  }

  function drain() {
    while (queue.length && !hold()) sendNext();
    due = null;
  }

  function tick() {
    if (SPEEDS[speedName] === Infinity) { drain(); return; }
    if (hold()) { due = null; return; }
    if (queue.length && due === null) due = now() + slotMs();
    while (queue.length && now() >= due - EPSILON) {
      sendNext();
      due += slotMs();
      if (hold()) { due = null; break; }
    }
    if (!queue.length) due = null;
  }

  // `tag` marks the characters so `remove` can take them back out of the queue.
  function enqueue(input, tag = null) {
    const codes = typeof input === 'string' ? [...input].map((c) => c.codePointAt(0)) : [...input];
    if (!codes.length) return;
    const wasIdle = queue.length === 0;
    for (const code of codes) queue.push({ code, tag });
    if (SPEEDS[speedName] === Infinity) { drain(); return; }
    if (wasIdle) due = now() + slotMs(); // an idle pacer starts a fresh slot; it never bursts to catch up
  }

  // Drop every waiting character carrying this tag (the demo tape being stopped).
  function remove(tag) {
    queue = queue.filter((entry) => entry.tag !== tag);
    if (!queue.length) due = null;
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
    remove,
    tick,
    setSpeed,
    nextDelay,
    slotMs,
    speed: () => speedName,
    pending: (tag) => (tag === undefined ? queue.length : queue.filter((entry) => entry.tag === tag).length),
    blocked: () => queue.length > 0 && hold(),
  };
}
