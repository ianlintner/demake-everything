// The station joins the pacer, the core (through a `receive` function) and the faults, with no DOM and
// no clock of its own: local echo, the demo tape, and the holds for paper-out and jam (D9, D19).
//
// Local echo: with nothing connected, every typed character goes into the pacer, then through the core,
// and prints at the selected pace. The LINE/OFF/LOCAL switch is not here (a later ticket).
import { createPacer } from './pacing.js';
import { createFaults } from './faults.js';
import { DEMO_TAPE_LINES } from './tape.js';
import { foldCode, isPrintable, CR, LF } from './charset.js';

const TAPE = 'tape';
const TYPED = 'typed'; // typed characters carry no pacer tag; this names them as a line's owner
const CUT = 'cut'; // owner of a line the tape was stopped in the middle of

// options.now: () => ms. options.receive: (code) => events (the core, or the view that wraps it).
// options.faultOptions: see faults.js (paper-out and jam default to off).
export function createStation({ now, receive, faultOptions = {} }) {
  const faults = createFaults(faultOptions);
  // Whose text is on the open line: null (nobody's), TAPE, TYPED or CUT. Typed text and tape text
  // never share a line: whichever comes second starts a new one.
  let owner = null;
  let carriageOut = false; // the carriage is past column 1: a Line Feed alone does not bring it back

  // Ownership and the carriage follow what the device did, so spaces count like any strike.
  function follow(events, tag) {
    const source = tag ?? TYPED;
    for (const { type } of events) {
      if (type === 'line_feed') owner = null;
      else if (type === 'print' || type === 'space') { owner = source; carriageOut = true; }
      else if (type === 'carriage_return') {
        carriageOut = false;
        // A Return over someone else's line leaves it open to overstrike until the Line Feed is out.
        if (owner !== null && owner !== source) owner = CUT;
      }
    }
  }

  const pacer = createPacer({
    now,
    send: (code, tag) => {
      const events = receive(code);
      follow(events, tag);
      faults.observe(events);
    },
    hold: () => faults.stopped() !== null,
    lead: (code, tag) => {
      // Validate the raw byte before any parity masking: non-byte codes get no separator.
      if (!Number.isInteger(code) || code < 0 || code > 0xff) return [];
      const plain = foldCode(code & 0x7f); // the eighth bit is parity
      const returns = plain === CR || plain === LF;
      if (returns) return owner !== null && owner !== (tag ?? TYPED) && tag === TAPE ? [CR, LF] : [];
      if (!isPrintable(plain)) return [];
      if (owner !== null && owner !== (tag ?? TYPED)) return [CR, LF];
      return tag === TAPE && owner === null && carriageOut ? [CR] : [];
    },
  });
  let tapeLines = [];   // lines of the tape not yet handed to the pacer
  let playing = false;

  // The tape goes to the pacer one line at a time, only when nothing else is waiting, so that
  // stopping it is prompt. It is playing until its own last character is out; typed keys that a fault
  // still holds do not count.
  function pump() {
    while (playing && tapeLines.length && pacer.pending() === 0 && !faults.stopped()) {
      pacer.enqueue(tapeLines.shift(), TAPE);
    }
    if (playing && !tapeLines.length && pacer.pending(TAPE) === 0) playing = false;
  }

  function tick() { pacer.tick(); pump(); }

  return {
    pacer,
    faults,
    tick,
    kick: tick,
    type(text) { pacer.enqueue(text); },
    enter() { pacer.enqueue('\r\n'); },
    playTape() { tapeLines = [...DEMO_TAPE_LINES]; playing = true; pump(); },
    stopTape() { tapeLines = []; playing = false; pacer.remove(TAPE); if (owner === TAPE) owner = CUT; },
    tapePlaying: () => playing,
    reload() { faults.reload(); tick(); },
    clearJam() { faults.clearJam(); tick(); },
    blocked: () => pacer.blocked(),
    // True while the frame loop has work: characters waiting that are not held, or a tape still to feed.
    active: () => (pacer.pending() > 0 && !pacer.blocked()) || (playing && !faults.stopped()),
  };
}
