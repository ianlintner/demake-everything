// Ink (D5): a drawing parameter, not a physics model. Every glyph gets an impression strength and a
// slight vertical offset, drawn from a seeded generator keyed by where the glyph sits, so the same input
// and seed draw the same paper, and a rebuild of the paper redraws every glyph the same way.
// DOM-free: the view applies the numbers.

// Strikes a fresh ribbon lasts before it is spent. The room's own choice (not verified, see SOURCES.md).
export const RIBBON_CAPACITY = 6000;
// A spent ribbon still leaves a ghost of an impression; it never goes fully invisible.
const MIN_INK = 0.25;

// 32-bit integer mix (a murmur-style finaliser) of the glyph's position into one number.
function mix(...parts) {
  let h = 0x9e3779b9;
  for (const p of parts) {
    h = Math.imul(h ^ (p | 0), 0x85ebca6b);
    h ^= h >>> 13;
    h = Math.imul(h, 0xc2b2ae35);
    h ^= h >>> 16;
  }
  return h >>> 0;
}

// Seeded generator (mulberry32).
export function createRandom(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// level: ribbon level 0..1. Returns { opacity in (0, 1], dy in [-1, 1] pixels }.
export function glyphStyle({ seed, line, column, depth, level }) {
  const random = createRandom(mix(seed, line, column, depth));
  const unevenness = 0.75 + 0.25 * random();
  const dy = (random() - 0.5) * 2;
  const ink = MIN_INK + (1 - MIN_INK) * Math.min(1, Math.max(0, level));
  return { opacity: Number((ink * unevenness).toFixed(3)), dy: Number(dy.toFixed(2)) };
}

export function createRibbon() {
  let used = 0;
  return {
    strike() { used += 1; },
    level: () => Math.max(0, 1 - used / RIBBON_CAPACITY),
    strikes: () => used,
    replace() { used = 0; },
  };
}
