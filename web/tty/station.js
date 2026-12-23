// The station joins the pacer, the core (through a `receive` function) and the faults, with no DOM and
// no clock of its own: local echo, the demo tape, and the holds for paper-out and jam (D9, D19).
//
// Local echo: with nothing connected, every typed character goes into the pacer, then through the core,
// and prints at the selected pace. The LINE/OFF/LOCAL switch is not here (a later ticket).
import { createPacer } from './pacing.js';
import { createFaults } from './faults.js';
import { DEMO_TAPE_LINES } from './tape.js';

const TAPE = 'tape';

// options.now: () => ms. options.receive: (code) => events (the core, or the view that wraps it).
// options.faultOptions: see faults.js (paper-out and jam default to off).
export function createStation({ now, receive, faultOptions = {} }) {
  const faults = createFaults(faultOptions);
  const pacer = createPacer({
    now,
    send: (code) => { faults.observe(receive(code)); },
    hold: () => faults.stopped() !== null,
  });
  let tapeLines = [];   // lines of the tape not yet handed to the pacer
  let playing = false;

  // The tape goes to the pacer one line at a time, only when nothing else is waiting, so that
  // stopping it is prompt and what the visitor typed meanwhile is never mixed into a line.
  function pump() {
    while (playing && pacer.pending() === 0 && !faults.stopped()) {
      if (!tapeLines.length) { playing = false; return; }
      pacer.enqueue(tapeLines.shift(), TAPE);
    }
    if (playing && !tapeLines.length && pacer.pending() === 0) playing = false;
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
    stopTape() { tapeLines = []; playing = false; pacer.remove(TAPE); },
    tapePlaying: () => playing,
    reload() { faults.reload(); tick(); },
    clearJam() { faults.clearJam(); tick(); },
    blocked: () => pacer.blocked(),
    // True while the frame loop has work: characters waiting that are not held, or a tape still to feed.
    active: () => (pacer.pending() > 0 && !pacer.blocked()) || (playing && !faults.stopped()),
  };
}
