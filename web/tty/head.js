// Print head plan (D3). Given a core event, say where the head goes and how long the move takes.
// DOM-free: the view turns this into a CSS transition. No motion preference or slot length is read here;
// both are passed in, so tests set them.
import { COLUMNS } from './device.js';

export const MIN_SWEEP_MS = 120;  // a carriage return never snaps faster than this (unless motion is off)
export const MAX_SWEEP_MS = 450;  // ... nor takes longer than this, whatever the line length
// Not verified: the sweep speed is the room's own choice, a fast return that reads as a sweep.

// options.slotMs: time one character takes now (0 at instant speed).
// options.reducedMotion: true when the user asked for less motion; the head then jumps.
export function headMove(event, { slotMs, reducedMotion }) {
  const still = reducedMotion || slotMs <= 0;
  switch (event.type) {
    case 'print':
    case 'space': {
      const column = Math.min(event.column + 1, COLUMNS);
      // A pile-up strikes the cell the head already stands over, so there is nothing to move through.
      const stays = event.type === 'print' && event.pileup;
      return { column, durationMs: still || stays ? 0 : slotMs };
    }
    case 'carriage_return': {
      if (event.from === 0) return { column: 0, durationMs: 0 };
      const sweep = MIN_SWEEP_MS + (MAX_SWEEP_MS - MIN_SWEEP_MS) * (event.from / COLUMNS);
      return { column: 0, durationMs: still ? 0 : Math.round(sweep) };
    }
    default:
      return null;
  }
}
