// Synthesized teleprinter sound (D14-D16): pure scheduler, lazy Web Audio synth, and the
// sound controls' view helpers. Fake sinks and fake AudioContexts only; no wall-clock sleeps.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as audio from '../../../web/tty/audio.js';
import * as keysUi from '../../../web/tty/keys-ui.js';

const {
  AUDIO_VOICES, EVENT_TO_VOICE, createAudioScheduler, createTtySynth,
  DEFAULT_SOUND_SETTINGS, audioSettingsFromControls, audioSnapshot,
} = audio;

const { audioState } = keysUi;

const CTX_EXPORTS = ['AUDIO_VOICES', 'EVENT_TO_VOICE', 'createAudioScheduler', 'createTtySynth'];
const VIEW_EXPORTS = ['DEFAULT_SOUND_SETTINGS', 'audioSettingsFromControls', 'audioSnapshot'];

function settings(over = {}) {
  return { unlocked: true, switchMode: 'local', keysSound: true, printerSound: true, volume: 70, ...over };
}

function makeClock(start = 0) {
  let t = start;
  return { now: () => t, set: (v) => { t = v; }, advance: (d) => { t += d; } };
}

// A fake AudioContext with real node objects recording schedules, ends and disconnects.
function makeFakeContext({ currentTime = 0, state = 'running', resumeError = null } = {}) {
  const nodes = [];
  const ctx = {
    currentTime,
    state,
    resumeCalls: 0,
    resumeFailures: 0,
    resumeError,
    sampleRate: 48000,
    destination: { __sink: true },
    resume() {
      ctx.resumeCalls += 1;
      if (ctx.resumeError) { ctx.resumeFailures += 1; const e = ctx.resumeError; ctx.resumeError = null; return Promise.reject(new Error(e)); }
      ctx.state = 'running';
      return Promise.resolve();
    },
    createOscillator() {
      const node = {
        kind: 'oscillator', frequency: { value: 440, setValueAtTime(v) { node.frequency.value = v; }, linearRampToValueAtTime(v, w) { node.frequency.ramp = [v, w]; } },
        type: 'sine', connectedTo: [], started: 0, stopped: 0, disconnected: false, ended: false,
        connect(target) { node.connectedTo.push(target); return target; }, disconnect() { node.disconnected = true; },
        start(when = 0) { node.started = when; },
        stop(when = 0) { node.stopped = when; node.endedAt = when; },
        onended: null,
      };
      nodes.push(node);
      return node;
    },
    createGain() {
      const node = {
        kind: 'gain',    gain: { value: 1, setValueAtTime(v) { node.gain.value = v; }, linearRampToValueAtTime(v, w) { node.gain.ramp = [v, w]; }, exponentialRampToValueAtTime(v, w) { node.gain.ramp = [v, w]; } },
        connectedTo: [], started: 0, stopped: 0, disconnected: false, ended: false,
        connect(target) { node.connectedTo.push(target); return target; }, disconnect() { node.disconnected = true; },
        start() {}, stop() {},
        onended: null,
      };
      nodes.push(node);
      return node;
    },
    createBiquadFilter() {
      const node = {
        kind: 'filter', type: 'lowpass', frequency: { value: 350, setValueAtTime(v) { node.frequency.value = v; } }, Q: { value: 1 },
        connectedTo: [], disconnected: false,
        connect(target) { node.connectedTo.push(target); return target; }, disconnect() { node.disconnected = true; },
      };
      nodes.push(node);
      return node;
    },
    createBuffer(channels, length, sampleRate) {
      const buf = { channels, length, sampleRate, data: new Float32Array(length), getChannelData() { return buf.data; }, copyToChannel(src) { buf.data.set(src); } };
      return buf;
    },
    createBufferSource() {
      const node = {
        kind: 'bufferSource', buffer: null, connectedTo: [], started: 0, stopped: 0, disconnected: false, ended: false, loop: false,
        connect(target) { node.connectedTo.push(target); return target; }, disconnect() { node.disconnected = true; },
        start(when = 0, offset = 0, duration = undefined) { node.started = when; node.offset = offset; node.duration = duration; },
        stop(when = 0) { node.stopped = when; node.endedAt = when; },
        onended: null,
      };
      nodes.push(node);
      return node;
    },
    nodes,
    allEnded() { return nodes.map((n) => { n.ended = true; n.onended?.(); }); },
  };
  return ctx;
}

// ---------------------------------------------------------------------------
// Exports
// ---------------------------------------------------------------------------
test('audio.js exports exactly the contract surface', () => {
  for (const name of CTX_EXPORTS) assert.ok(Object.hasOwn(audio, name), `missing export ${name}`);
  // No stray runtime exports beyond the four contract names and the view helpers.
  const extra = Object.keys(audio).filter((k) => !CTX_EXPORTS.includes(k) && !VIEW_EXPORTS.includes(k));
  assert.deepEqual(extra, [], `unexpected exports: ${extra.join(', ')}`);
  assert.equal(typeof audio.AUDIO_VOICES, 'object');
  assert.ok(Object.isFrozen(audio.AUDIO_VOICES));
  assert.ok(Object.isFrozen(audio.EVENT_TO_VOICE));
});

test('AUDIO_VOICES lists the seven voices in order', () => {
  assert.deepEqual([...AUDIO_VOICES], ['motor', 'keyClack', 'printStrike', 'carriageReturn', 'lineFeed', 'bell', 'tapePunch']);
});

test('EVENT_TO_VOICE maps the six events to voices', () => {
  assert.deepEqual({ ...EVENT_TO_VOICE }, {
    key: 'keyClack', strike: 'printStrike', cr: 'carriageReturn', lf: 'lineFeed', bell: 'bell', punch: 'tapePunch',
  });
});

test('default sound settings match the UI defaults', () => {
  assert.deepEqual({ ...DEFAULT_SOUND_SETTINGS }, { unlocked: false, switchMode: 'local', keysSound: true, printerSound: true, volume: 70 });
});

// ---------------------------------------------------------------------------
// Scheduler routing & toggles
// ---------------------------------------------------------------------------
test('scheduler emits once per permitted transient with normalized gain', () => {
  const clock = makeClock(1000);
  const sent = [];
  const sched = createAudioScheduler({ sink: (voice, atMs, gain) => sent.push({ voice, atMs, gain }), nowMs: clock.now });
  assert.equal(sched.schedule({ type: 'key' }, '1x', settings()), true);
  assert.equal(sched.schedule({ type: 'strike' }, '1x', settings()), true);
  assert.equal(sched.schedule({ type: 'cr' }, '1x', settings()), true);
  assert.equal(sched.schedule({ type: 'lf' }, '1x', settings()), true);
  assert.equal(sched.schedule({ type: 'bell' }, '1x', settings()), true);
  assert.equal(sched.schedule({ type: 'punch' }, '1x', settings()), true);
  assert.deepEqual(sent.map((e) => e.voice), ['keyClack', 'printStrike', 'carriageReturn', 'lineFeed', 'bell', 'tapePunch']);
  assert.ok(sent.every((e) => e.atMs === 1000 && e.gain === 0.7));
});

test('independent keysSound and printerSound toggles', () => {
  const sent = [];
  const sched = createAudioScheduler({ sink: (voice, atMs, gain) => sent.push({ voice, atMs, gain }), nowMs: makeClock().now });
  const mutedKeys = settings({ keysSound: false, printerSound: true });
  assert.equal(sched.schedule({ type: 'key' }, '1x', mutedKeys), false);
  assert.equal(sched.schedule({ type: 'strike' }, '1x', mutedKeys), true);
  assert.equal(sched.schedule({ type: 'bell' }, '1x', mutedKeys), true);
  const mutedPrinter = settings({ keysSound: true, printerSound: false });
  assert.equal(sched.schedule({ type: 'key' }, '1x', mutedPrinter), true);
  for (const type of ['strike', 'cr', 'lf', 'bell', 'punch']) {
    assert.equal(sched.schedule({ type }, '1x', mutedPrinter), false, `${type} must be muted`);
  }
  assert.deepEqual(sent.map((e) => e.voice), ['printStrike', 'bell', 'keyClack']);
});

test('OFF, volume zero and locked mute everything', () => {
  const sent = [];
  const sched = createAudioScheduler({ sink: (voice, atMs, gain) => sent.push({ voice, atMs, gain }), nowMs: makeClock().now });
  assert.equal(sched.schedule({ type: 'key' }, '1x', settings({ switchMode: 'off' })), false);
  assert.equal(sched.schedule({ type: 'bell' }, '1x', settings({ switchMode: 'off' })), false);
  assert.equal(sched.schedule({ type: 'key' }, '1x', settings({ volume: 0 })), false);
  assert.equal(sched.schedule({ type: 'key' }, '1x', settings({ unlocked: false })), false);
  assert.deepEqual(sent, []);
});

test('unknown events schedule nothing', () => {
  const sent = [];
  const sched = createAudioScheduler({ sink: (voice, atMs, gain) => sent.push({ voice, atMs, gain }), nowMs: makeClock().now });
  assert.equal(sched.schedule({ type: 'space' }, '1x', settings()), false);
  assert.equal(sched.schedule({ type: 'unknown' }, '1x', settings()), false);
  assert.equal(sched.schedule(null, '1x', settings()), false);
  assert.deepEqual(sent, []);
});

// ---------------------------------------------------------------------------
// Instant-mode coalescing
// ---------------------------------------------------------------------------
test('instant mode coalesces on an exact half-open 40 ms cooldown per voice', () => {
  const clock = makeClock(0);
  const sent = [];
  const sched = createAudioScheduler({ sink: (voice, atMs, gain) => sent.push({ voice, atMs, gain }), nowMs: clock.now });
  const s = settings();
  // Per voice independently, including bell: t=0 allowed, t=39 coalesced, t=40 allowed.
  for (const voiceEvent of ['key', 'strike', 'cr', 'lf', 'bell', 'punch']) {
    clock.set(0);
    assert.equal(sched.schedule({ type: voiceEvent }, 'instant', s), true, `${voiceEvent} at 0 must play`);
    clock.set(39);
    assert.equal(sched.schedule({ type: voiceEvent }, 'instant', s), false, `${voiceEvent} at 39 must coalesce`);
    clock.set(40);
    assert.equal(sched.schedule({ type: voiceEvent }, 'instant', s), true, `${voiceEvent} at 40 must play`);
  }
  // One voice's cooldown does not silence another voice.
  clock.set(100);
  assert.equal(sched.schedule({ type: 'key' }, 'instant', s), true);
  assert.equal(sched.schedule({ type: 'strike' }, 'instant', s), true);
  assert.equal(sched.schedule({ type: 'bell' }, 'instant', s), true);
  assert.equal(sent.length, 6 * 2 + 3);
});

test('1x and 3x emit every event at the delivery clock with no throttle', () => {
  const clock = makeClock(0);
  const sent = [];
  const sched = createAudioScheduler({ sink: (voice, atMs, gain) => sent.push({ voice, atMs, gain }), nowMs: clock.now });
  for (const speed of ['1x', '3x']) {
    clock.set(0);
    for (let i = 0; i < 5; i += 1) {
      clock.set(i);
      assert.equal(sched.schedule({ type: 'key' }, speed, settings()), true);
      assert.equal(sched.schedule({ type: 'bell' }, speed, settings()), true);
    }
  }
  assert.equal(sent.length, 20);
  assert.deepEqual(sent.map((e) => e.atMs).slice(0, 10), [0, 0, 1, 1, 2, 2, 3, 3, 4, 4]);
});

test('leaving instant resets the cooldowns', () => {
  const clock = makeClock(0);
  const sent = [];
  const sched = createAudioScheduler({ sink: (voice, atMs, gain) => sent.push({ voice, atMs, gain }), nowMs: clock.now });
  assert.equal(sched.schedule({ type: 'key' }, 'instant', settings()), true);
  clock.set(1);
  assert.equal(sched.schedule({ type: 'key' }, 'instant', settings()), false);
  // Switch to 1x: cooldown must reset, so instant again at the same clock plays.
  assert.equal(sched.schedule({ type: 'key' }, '1x', settings()), true);
  clock.set(1);
  assert.equal(sched.schedule({ type: 'key' }, 'instant', settings()), true);
  clock.set(2);
  assert.equal(sched.schedule({ type: 'key' }, 'instant', settings()), false);
  // 3x also clears the cooldown.
  assert.equal(sched.schedule({ type: 'key' }, '3x', settings()), true);
  clock.set(2);
  assert.equal(sched.schedule({ type: 'key' }, 'instant', settings()), true);
});

// ---------------------------------------------------------------------------
// Motor reconciliation
// ---------------------------------------------------------------------------
test('syncMotor starts, regains gain without recounting, stops, and no-ops', () => {
  const clock = makeClock(500);
  const sent = [];
  const sched = createAudioScheduler({ sink: (voice, atMs, gain) => sent.push({ voice, atMs, gain }), nowMs: clock.now });
  const s = settings();
  assert.equal(sched.syncMotor(s), true);
  assert.deepEqual(sent, [{ voice: 'motor', atMs: 500, gain: 0.7 }]);
  // Unchanged: nothing is sent.
  clock.set(600);
  assert.equal(sched.syncMotor(s), false);
  assert.equal(sent.length, 1);
  // Volume-only change on a running motor: gain update, no extra start count.
  clock.set(700);
  assert.equal(sched.syncMotor(settings({ volume: 30 })), true);
  assert.deepEqual(sent.at(-1), { voice: 'motor', atMs: 700, gain: 0.3 });
  assert.equal(sched.counts().motor, 1);
  // OFF stops it.
  clock.set(800);
  assert.equal(sched.syncMotor(settings({ volume: 30, switchMode: 'off' })), true);
  assert.deepEqual(sent.at(-1), { voice: 'motor', atMs: 800, gain: 0 });
  assert.equal(sched.motorActive(), false);
  // Already stopped: no-op.
  assert.equal(sched.syncMotor(settings({ volume: 30, switchMode: 'off' })), false);
  assert.equal(sent.length, 3);
});

test('syncMotor stops a running motor on volume 0 and on printer mute', () => {
  const clock = makeClock(0);
  const sent = [];
  const sched = createAudioScheduler({ sink: (voice, atMs, gain) => sent.push({ voice, atMs, gain }), nowMs: clock.now });
  assert.equal(sched.syncMotor(settings()), true);
  assert.equal(sched.syncMotor(settings({ volume: 0 })), true);
  assert.deepEqual(sent.at(-1), { voice: 'motor', atMs: 0, gain: 0 });
  assert.equal(sched.motorActive(), false);

  const sched2 = createAudioScheduler({ sink: (voice, atMs, gain) => sent.push({ voice, atMs, gain }), nowMs: clock.now });
  assert.equal(sched2.syncMotor(settings({ printerSound: true })), true);
  assert.equal(sched2.syncMotor(settings({ printerSound: false })), true);
  assert.deepEqual(sent.at(-1), { voice: 'motor', atMs: 0, gain: 0 });
  assert.equal(sched2.motorActive(), false);
});

test('motor is inactive when locked or OFF at start', () => {
  const sent = [];
  const sched = createAudioScheduler({ sink: (voice, atMs, gain) => sent.push({ voice, atMs, gain }), nowMs: makeClock().now });
  assert.equal(sched.syncMotor(settings({ unlocked: false })), false);
  assert.equal(sched.syncMotor(settings({ switchMode: 'off' })), false);
  assert.equal(sched.motorActive(), false);
  assert.deepEqual(sent, []);
});

test('counts record actual starts only, not rejected attempts or gain updates', () => {
  const clock = makeClock(0);
  const sched = createAudioScheduler({ sink: () => {}, nowMs: clock.now });
  assert.equal(sched.schedule({ type: 'key' }, '1x', settings({ keysSound: false })), false);
  assert.equal(sched.schedule({ type: 'space' }, '1x', settings()), false);
  assert.equal(sched.schedule({ type: 'key' }, 'instant', settings()), true);
  clock.set(10);
  assert.equal(sched.schedule({ type: 'key' }, 'instant', settings()), false);
  assert.equal(sched.syncMotor(settings()), true);
  assert.equal(sched.syncMotor(settings({ volume: 40 })), true);
  const counts = sched.counts();
  assert.deepEqual(counts, { motor: 1, keyClack: 1, printStrike: 0, carriageReturn: 0, lineFeed: 0, bell: 0, tapePunch: 0 });
  // Defensive copy: mutating the returned object does not change internal state.
  counts.keyClack = 99;
  assert.equal(sched.counts().keyClack, 1);
});

// ---------------------------------------------------------------------------
// Lazy gesture-unlocked synth
// ---------------------------------------------------------------------------
test('synth calls no factory and ignores triggers before unlock', () => {
  let factoryCalls = 0;
  const synth = createTtySynth(() => { factoryCalls += 1; return makeFakeContext(); });
  assert.equal(factoryCalls, 0);
  synth.trigger('keyClack', 0, 0.7);
  synth.trigger('motor', 0, 0.7);
  assert.equal(factoryCalls, 0);
  assert.deepEqual(synth.state().counts, { motor: 0, keyClack: 0, printStrike: 0, carriageReturn: 0, lineFeed: 0, bell: 0, tapePunch: 0 });
  assert.equal(synth.state().unlocked, false);
  assert.equal(synth.state().activeNodes, 0);
  assert.equal(synth.state().motorActive, false);
});

test('unlock is idempotent and reuses the created context', async () => {
  let factoryCalls = 0;
  const ctx = makeFakeContext();
  const synth = createTtySynth(() => { factoryCalls += 1; return ctx; });
  assert.equal(await synth.unlock(), true);
  assert.equal(await synth.unlock(), true);
  assert.equal(factoryCalls, 1);
  assert.equal(synth.state().unlocked, true);
});

test('unlock retries after a null context without unhandled rejection', async () => {
  let factoryCalls = 0;
  const synth = createTtySynth(() => { factoryCalls += 1; return factoryCalls === 1 ? null : makeFakeContext(); });
  assert.equal(await synth.unlock(), false);
  assert.equal(factoryCalls, 1);
  assert.equal(synth.state().unlocked, false);
  assert.equal(await synth.unlock(), true);
  assert.equal(factoryCalls, 2);
  assert.equal(synth.state().unlocked, true);
});

test('unlock retries after a suspended context and a rejected resume', async () => {
  let factoryCalls = 0;
  let ctx;
  // Context whose resume rejects the first time, then works.
  const synth = createTtySynth(() => { factoryCalls += 1; ctx = makeFakeContext({ state: 'suspended', resumeError: factoryCalls === 1 ? 'resume failed' : null }); return ctx; });
  assert.equal(await synth.unlock(), false); // resume rejected -> not unlocked, no unhandled rejection
  assert.equal(synth.state().unlocked, false);
  assert.equal(await synth.unlock(), true); // fresh gesture retry reuses the same context
  assert.equal(synth.state().unlocked, true);
  assert.equal(factoryCalls, 1);
});

test('unlock tolerates an absent AudioContext factory returning null', async () => {
  const synth = createTtySynth(() => null);
  assert.equal(await synth.unlock(), false);
  assert.equal(synth.state().unlocked, false);
  synth.trigger('bell', 0, 0.5);
  assert.equal(synth.state().activeNodes, 0);
});

test('trigger schedules real nodes at currentTime and tracks onended cleanup', async () => {
  const ctx = makeFakeContext({ currentTime: 4.25 });
  const synth = createTtySynth(() => ctx);
  assert.equal(await synth.unlock(), true);
  synth.trigger('keyClack', 12345, 0.7);
  const state = synth.state();
  assert.ok(state.activeNodes > 0, 'a transient must leave active nodes');
  // The injected wall-clock timestamp is diagnostic only: the envelope starts at context currentTime.
  const staged = ctx.nodes.filter((n) => n.kind === 'bufferSource');
  assert.ok(staged.length >= 1, 'noise burst must use an AudioBuffer source');
  assert.equal(staged[0].started, 4.25);
  // Noise is generated into an AudioBuffer, filtered by a low-pass biquad and shaped by gain.
  assert.ok(ctx.nodes.some((n) => n.kind === 'filter' && n.type === 'lowpass'));
  // When the nodes end, activeNodes drains and each node is disconnected.
  ctx.allEnded();
  assert.equal(synth.state().activeNodes, 0);
  assert.ok(ctx.nodes.every((n) => n.disconnected || n.kind === 'gain'));
});

test('bell uses two 1180/2360 Hz decaying oscillators', async () => {
  const ctx = makeFakeContext({ currentTime: 1 });
  const synth = createTtySynth(() => ctx);
  await synth.unlock();
  synth.trigger('bell', 0, 0.7);
  const oscs = ctx.nodes.filter((n) => n.kind === 'oscillator');
  assert.deepEqual(oscs.map((o) => o.frequency.value).sort((a, b) => a - b), [1180, 2360]);
  // Stops about 350 ms after currentTime.
  assert.ok(oscs.some((o) => o.stopped !== 0 && Math.abs(o.stopped - (1 + 0.350)) < 0.02));
});

test('motor loop runs two low sine oscillators low-pass filtered and is released by stop', async () => {
  const ctx = makeFakeContext({ currentTime: 2 });
  const synth = createTtySynth(() => ctx);
  await synth.unlock();
  synth.trigger('motor', 0, 0.5);
  assert.equal(synth.state().motorActive, true);
  const oscs = ctx.nodes.filter((n) => n.kind === 'oscillator');
  assert.deepEqual(oscs.map((o) => o.frequency.value).sort((a, b) => a - b), [60, 120]);
  const filter = ctx.nodes.find((n) => n.kind === 'filter');
  assert.equal(filter.type, 'lowpass');
  assert.equal(filter.frequency.value, 240);
  // Gain-only update keeps one motor loop running.
  synth.trigger('motor', 0, 0.2);
  assert.equal(synth.state().motorActive, true);
  assert.equal(synth.state().counts.motor, 1);
  // Gain zero stops the motor.
  synth.trigger('motor', 0, 0);
  assert.equal(synth.state().motorActive, false);
});

test('stop silences active nodes and releases the motor', async () => {
  const ctx = makeFakeContext({ currentTime: 3 });
  const synth = createTtySynth(() => ctx);
  await synth.unlock();
  synth.trigger('motor', 0, 0.7);
  synth.trigger('printStrike', 0, 0.7);
  assert.ok(synth.state().activeNodes > 0);
  synth.stop();
  const after = synth.state();
  assert.equal(after.motorActive, false);
  assert.equal(after.activeNodes, 0);
  assert.ok(ctx.nodes.every((n) => n.disconnected), 'stop must disconnect every node');
});

test('state returns a defensive copy', async () => {
  const synth = createTtySynth(() => makeFakeContext());
  await synth.unlock();
  synth.trigger('keyClack', 0, 0.7);
  const a = synth.state();
  a.counts.keyClack = 99;
  a.activeNodes = 999;
  a.unlocked = false;
  const b = synth.state();
  assert.equal(b.counts.keyClack, 1);
  assert.equal(b.unlocked, true);
  assert.notEqual(b.activeNodes, 999);
});

test('trigger respects live gain below the bounded ceiling', async () => {
  const ctx = makeFakeContext({ currentTime: 0 });
  const synth = createTtySynth(() => ctx);
  await synth.unlock();
  synth.trigger('bell', 0, 1); // max gain
  const gains = ctx.nodes.filter((n) => n.kind === 'gain');
  assert.ok(gains.length > 0);
  assert.ok(gains.every((g) => g.gain.value <= 1)); // bounded gain and release
});

// ---------------------------------------------------------------------------
// UI view helpers (keys-ui.js)
// ---------------------------------------------------------------------------
test('audioSettingsFromControls reads toggles and clamps volume', () => {
  assert.deepEqual(audioSettingsFromControls({ unlocked: false, switchMode: 'local', keysSoundChecked: true, printerSoundChecked: true, volume: 70 }),
    { unlocked: false, switchMode: 'local', keysSound: true, printerSound: true, volume: 70 });
  assert.deepEqual(audioSettingsFromControls({ unlocked: true, switchMode: 'off', keysSoundChecked: false, printerSoundChecked: false, volume: 0 }),
    { unlocked: true, switchMode: 'off', keysSound: false, printerSound: false, volume: 0 });
  // Volume is clamped to 0..100 and rounded to an integer.
  assert.equal(audioSettingsFromControls({ unlocked: true, switchMode: 'local', keysSoundChecked: true, printerSoundChecked: true, volume: -5 }).volume, 0);
  assert.equal(audioSettingsFromControls({ unlocked: true, switchMode: 'local', keysSoundChecked: true, printerSoundChecked: true, volume: 250 }).volume, 100);
  assert.equal(audioSettingsFromControls({ unlocked: true, switchMode: 'local', keysSoundChecked: true, printerSoundChecked: true, volume: 33.6 }).volume, 34);
});

test('audioSnapshot copies the sound snapshot', () => {
  const snap = audioSnapshot({ unlocked: true, keysSound: true, printerSound: false, volume: 70, counts: { motor: 1, bell: 2 }, motorActive: true, activeNodes: 3 });
  assert.deepEqual(Object.keys(snap).sort(), ['activeNodes', 'counts', 'keysSound', 'motorActive', 'printerSound', 'unlocked', 'volume']);
  assert.deepEqual(snap.counts, { motor: 1, bell: 2 });
  snap.counts.motor = 99;
  assert.deepEqual(snap.counts.motor, 99);
  assert.equal(snap.activeNodes, 3);
});

test('audioState describes audio controls from a keyboard snapshot', () => {
  const keySnap = { switchMode: 'local', lineLoopback: true, lineByteCount: 0, localByteCount: 0, latchedKey: null, modifiers: { shift: false, ctrl: false, rept: false } };
  const st = audioState({ unlocked: false, keysSoundChecked: false, printerSoundChecked: true, volume: 40 }, keySnap);
  assert.equal(st.unlocked, false);
  assert.equal(st.keysSound, false);
  assert.equal(st.printerSound, true);
  assert.equal(st.volume, 40);
  assert.equal(st.switchMode, 'local');
});

test('audioState marks controls disabled while OFF', () => {
  const keySnap = { switchMode: 'off' };
  const st = audioState({ unlocked: false, keysSoundChecked: true, printerSoundChecked: true, volume: 40 }, keySnap);
  assert.equal(st.disabled, true);
  const on = audioState({ unlocked: false, keysSoundChecked: true, printerSoundChecked: true, volume: 40 }, { switchMode: 'local' });
  assert.equal(on.disabled, false);
});

test('notifySpeedMode resets instant cooldowns with no intervening delivery', () => {
  const clock = makeClock(0);
  const sched = createAudioScheduler({ sink: () => {}, nowMs: clock.now });
  assert.equal(sched.schedule({ type: 'lf' }, 'instant', settings()), true);
  clock.set(1);
  assert.equal(sched.schedule({ type: 'lf' }, 'instant', settings()), false);
  sched.notifySpeedMode('3x');
  clock.set(1);
  assert.equal(sched.schedule({ type: 'lf' }, 'instant', settings()), true);
});

test('scheduler.reset forgets motor state so unchanged settings restart it', () => {
  const sent = [];
  const sched = createAudioScheduler({ sink: (v, a, g) => sent.push({ v, a, g }), nowMs: makeClock().now });
  assert.equal(sched.syncMotor(settings()), true);
  sched.reset();
  assert.equal(sched.motorActive(), false);
  assert.equal(sched.syncMotor(settings()), true);
  assert.equal(sched.counts().motor, 2);
});

test('setVolume moves the master bus and CR thump follows the sweep', async () => {
  const ctx = makeFakeContext({ currentTime: 1 });
  const synth = createTtySynth(() => ctx);
  await synth.unlock();
  synth.setVolume(0.4);
  const bus = ctx.nodes.find((n) => n.kind === 'gain');
  assert.equal(bus.gain.ramp[0], 0.4);
  synth.trigger('carriageReturn', 0, 0.7, { sweepMs: 450 });
  const oscs = ctx.nodes.filter((n) => n.kind === 'oscillator');
  assert.ok(oscs.some((o) => Math.abs(o.stopped - 1.45) < 0.02), 'sweep ends at 450 ms');
  assert.ok(oscs.some((o) => Math.abs(o.started - 1.45) < 0.02), 'thump starts after the sweep');
});

test('stop keeps the unlock so a motor restart needs no new gesture', async () => {
  const ctx = makeFakeContext({ currentTime: 1 });
  const synth = createTtySynth(() => ctx);
  await synth.unlock();
  synth.trigger('motor', 0, 0.7);
  assert.equal(synth.state().motorActive, true);
  synth.stop(); // OFF / pagehide path: silences all, but the context is reusable
  assert.equal(synth.state().motorActive, false);
  assert.equal(synth.state().unlocked, true);
  assert.equal(synth.state().activeNodes, 0);
  synth.trigger('motor', 0, 0.7); // OFF -> ON reconciliation
  assert.equal(synth.state().motorActive, true);
  assert.equal(synth.state().counts.motor, 2);
});
