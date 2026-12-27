// Paper-out and jam (D9). DOM-free and clockless; both are OFF by default.
//
// The module watches the events the core emits. Each line feed uses up one line of roll; when the roll
// is spent (paper-out) or a seeded draw says so (jam), the machine stops. While stopped, `stopped()`
// names the fault and the pacer holds every queued character, so nothing is lost: the characters wait
// in the pacer's queue and print, in order, once the fault is cleared.
//
// Reloading the roll clears paper-out only; clearing the jam clears the jam only.

export const ROLL_LINES = 100;    // lines of paper on a roll when paper-out is switched on
export const JAM_CHANCE = 0.03;   // chance, at each line feed, that the feed jams when jams are switched on
export const DEFAULT_SEED = 1974;

// A small seeded generator (mulberry32): the same seed always gives the same jams.
function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// options: { paperOut, jam, rollLines, jamChance, seed }
export function createFaults({
  paperOut = false, jam = false, rollLines = ROLL_LINES, jamChance = JAM_CHANCE, seed = DEFAULT_SEED,
} = {}) {
  const rng = mulberry32(seed);
  let paperOutOn = Boolean(paperOut);
  let jamOn = Boolean(jam);
  let fed = 0;
  let stop = null; // null | 'paper-out' | 'jam'

  function checkRoll() {
    if (paperOutOn && stop === null && fed >= rollLines) stop = 'paper-out';
  }

  // Feed it the events of one received code. Returns the fault that began, or null.
  function observe(events) {
    for (const event of events) {
      if (event.type !== 'line_feed') continue;
      fed += 1;
      checkRoll();
      if (stop === null && jamOn && rng() < jamChance) stop = 'jam';
    }
    return stop;
  }

  // A released jam can uncover a spent roll (paper-out switched on while jammed), so look again.
  function releaseJam() {
    if (stop !== 'jam') return;
    stop = null;
    checkRoll();
  }

  return {
    observe,
    stopped: () => stop,
    reload() { fed = 0; if (stop === 'paper-out') stop = null; },
    clearJam: releaseJam,
    setPaperOut(on) { paperOutOn = Boolean(on); if (!paperOutOn && stop === 'paper-out') stop = null; checkRoll(); },
    setJam(on) { jamOn = Boolean(on); if (!jamOn) releaseJam(); },
    state: () => ({ paperOut: paperOutOn, jam: jamOn, stopped: stop, linesFed: fed, rollLines }),
  };
}
