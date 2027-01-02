// Teleprinter sound (D14-D16): a pure event scheduler and a lazy, gesture-unlocked
// Web Audio synthesizer. This module touches no DOM and reads no clock: the caller
// injects `nowMs` and an AudioContext factory. All voices are synthesized with
// oscillators, filtered noise buffers and gain envelopes — no samples.
export const AUDIO_VOICES = Object.freeze(['motor', 'keyClack', 'printStrike', 'carriageReturn', 'lineFeed', 'bell', 'tapePunch']);
export const EVENT_TO_VOICE = Object.freeze({
  key: 'keyClack',
  strike: 'printStrike',
  cr: 'carriageReturn',
  lf: 'lineFeed',
  bell: 'bell',
  punch: 'tapePunch',
});

const INSTANT_COOLDOWN_MS = 40;
const NOISE_DURATIONS = { keyClack: 0.022, printStrike: 0.045, lineFeed: 0.055, tapePunch: 0.030 };
const NOISE_FILTERS = { keyClack: 3200, printStrike: 2400, lineFeed: 1800, tapePunch: 3600 };

export const DEFAULT_SOUND_SETTINGS = Object.freeze({
  unlocked: false, switchMode: 'local', keysSound: true, printerSound: true, volume: 70,
});

function clampVolume(v) {
  const n = typeof v === 'number' && Number.isFinite(v) ? Math.round(v) : 0;
  return Math.min(100, Math.max(0, n));
}

export function audioSettingsFromControls({ unlocked, switchMode, keysSoundChecked, printerSoundChecked, volume }) {
  return {
    unlocked: Boolean(unlocked),
    switchMode,
    keysSound: Boolean(keysSoundChecked),
    printerSound: Boolean(printerSoundChecked),
    volume: clampVolume(volume),
  };
}

export function audioSnapshot({ unlocked, keysSound, printerSound, volume, counts, motorActive, activeNodes }) {
  return {
    unlocked: Boolean(unlocked),
    keysSound: Boolean(keysSound),
    printerSound: Boolean(printerSound),
    volume: clampVolume(volume),
    counts: { ...counts },
    motorActive: Boolean(motorActive),
    activeNodes,
  };
}

function emptyCounts() {
  return { motor: 0, keyClack: 0, printStrike: 0, carriageReturn: 0, lineFeed: 0, bell: 0, tapePunch: 0 };
}

export function createAudioScheduler({ sink, nowMs }) {
  if (typeof sink !== 'function') throw new TypeError('sink must be a function');
  if (typeof nowMs !== 'function') throw new TypeError('nowMs must be a function');
  const counts = emptyCounts();
  const lastAt = new Map(); // voice -> last instant-mode delivery time
  let lastSpeedMode = null;
  let motorGain = null; // null = motor stopped; otherwise the normalized level it is running at

  function settingsGate(settings) {
    return Boolean(settings) && settings.unlocked === true && settings.switchMode !== 'off'
      && Number(settings.volume) > 0;
  }

  function schedule(event, speedMode, settings) {
    if (!event || typeof event !== 'object') return false;
    const voice = EVENT_TO_VOICE[event.type];
    if (!voice || !settingsGate(settings)) return false;
    const toggle = event.type === 'key' ? settings.keysSound : settings.printerSound;
    if (!toggle) return false;
    const atMs = nowMs();
    if (lastSpeedMode === 'instant' && speedMode !== 'instant') lastAt.clear();
    lastSpeedMode = speedMode;
    if (speedMode === 'instant') {
      const last = lastAt.get(voice);
      if (last !== undefined && atMs - last < INSTANT_COOLDOWN_MS) return false;
      lastAt.set(voice, atMs);
    }
    const gain = Number(settings.volume) / 100;
    sink(voice, atMs, gain);
    counts[voice] += 1;
    return true;
  }

  function syncMotor(settings) {
    const active = Boolean(settings) && settings.unlocked === true && settings.switchMode !== 'off'
      && Boolean(settings.printerSound) && Number(settings.volume) > 0;
    const level = active ? Number(settings.volume) / 100 : 0;
    if (motorGain !== null && motorGain === level) return false;
    if (!active && motorGain === null) return false;
    const atMs = nowMs();
    sink('motor', atMs, level);
    if (active) {
      if (motorGain === null) counts.motor += 1; // count real starts, not gain-only changes
      motorGain = level;
    } else motorGain = null;
    return true;
  }

  // Speed changed without any delivery: leaving instant must still clear
  // cooldowns, so the next instant burst is not muted by stale entries.
  function notifySpeedMode(mode) {
    if (lastSpeedMode === 'instant' && mode !== 'instant') lastAt.clear();
    lastSpeedMode = mode;
  }
  // External silence (pagehide): forget motor/cooldown state without emitting,
  // so a later syncMotor with unchanged settings restarts the motor.
  function reset() {
    lastAt.clear();
    lastSpeedMode = null;
    motorGain = null;
  }

  return {
    schedule,
    syncMotor,
    notifySpeedMode,
    reset,
    counts: () => ({ ...counts }),
    motorActive: () => motorGain !== null,
  };
}

export function createTtySynth(getAudioContext) {
  if (typeof getAudioContext !== 'function') throw new TypeError('getAudioContext must be a function');
  let ctx = null;
  let unlocked = false;
  let active = new Set(); // tracked nodes, removed on onended
  let motorNodes = []; // osc/filter/gain nodes of the running motor loop
  let motorGainNode = null;
  const counts = emptyCounts();
  let unlocking = null;
  let master = null; // sole destination bus; every voice connects through it
  let masterGain = 0;

  function ensureMaster() {
    if (!master) {
      master = ctx.createGain();
      master.gain.setValueAtTime(masterGain, ctx.currentTime);
      master.connect(ctx.destination);
      track(master);
    }
    return master;
  }
  function setVolume(level) {
    const v = Math.min(1, Math.max(0, Number(level) || 0));
    masterGain = v;
    if (!ctx || !unlocked) return;
    const bus = ensureMaster();
    const now = ctx.currentTime;
    try { bus.gain.setValueAtTime(bus.gain.value, now); } catch {}
    try { bus.gain.linearRampToValueAtTime(v, now + 0.02); } catch { bus.gain.setValueAtTime(v, now); }
  }

  const burstGroups = new WeakMap(); // source node -> chain nodes created with it
  function track(node, group) {
    active.add(node);
    if (group) burstGroups.set(node, group);
    if (node) node.onended = () => {
      active.delete(node);
      try { node.disconnect(); } catch {}
      const chain = burstGroups.get(node);
      if (chain) { for (const n of chain) { active.delete(n); try { n.disconnect(); } catch {} } }
    };
    return node;
  }
  function release(node) {
    if (!node) return;
    active.delete(node);
    try { node.disconnect(); } catch {}
  }
  function silence(node) {
    if (!node) return;
    release(node);
    try { if (node.stop) node.stop(ctx.currentTime); } catch {}
    if (node.onended) node.onended();
  }

  function startMotor(gain) {
    if (motorNodes.length) return;
    const start = ctx.currentTime;
    const filter = ctx.createBiquadFilter();
    filter.type = 'lowpass';
    filter.frequency.value = 240;
    const out = ctx.createGain();
    out.gain.value = 0.45;
    out.gain.setValueAtTime(0.45, start);
    filter.connect(out);
    out.connect(ensureMaster());
    const oscs = [];
    for (const freq of [60, 120]) {
      const osc = ctx.createOscillator();
      osc.type = 'sine';
      osc.frequency.value = freq;
      osc.connect(filter);
      osc.start(start);
      track(osc);
      oscs.push(osc);
    }
    motorNodes = [...oscs, filter, out];
    motorGainNode = out;
    counts.motor += 1;
  }
  function updateMotorGain(gain) {
    // Volume lives on the master bus, so transients already playing follow it.
    setVolume(gain);
  }
  function stopMotor() {
    if (!motorNodes.length) return;
    for (const node of motorNodes) silence(node);
    motorNodes = [];
    motorGainNode = null;
  }

  function noiseBurst(voice, gain) {
    const duration = NOISE_DURATIONS[voice];
    const filterHz = NOISE_FILTERS[voice];
    const start = ctx.currentTime;
    const buffer = ctx.createBuffer(1, Math.max(1, Math.round(duration * ctx.sampleRate)), ctx.sampleRate);
    const data = typeof buffer.getChannelData === 'function' ? buffer.getChannelData(0) : buffer.data;
    if (data) for (let i = 0; i < data.length; i += 1) data[i] = Math.random() * 2 - 1;
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    const filter = ctx.createBiquadFilter();
    filter.type = 'lowpass';
    filter.frequency.value = filterHz;
    const out = ctx.createGain();
    out.gain.setValueAtTime(0, start);
    out.gain.linearRampToValueAtTime(gain * 0.8, start + 0.002);
    out.gain.linearRampToValueAtTime(0, start + duration);
    source.connect(filter);
    filter.connect(out);
    out.connect(ensureMaster());
    source.start(start);
    source.stop(start + duration);
    track(source, [filter, out]);
    track(filter);
    track(out);
  }

  function bell(gain) {
    const start = ctx.currentTime;
    const duration = 0.35;
    for (const freq of [1180, 2360]) {
      const osc = ctx.createOscillator();
      osc.type = 'sine';
      osc.frequency.value = freq;
      const out = ctx.createGain();
      out.gain.setValueAtTime(0, start);
      out.gain.linearRampToValueAtTime(gain * 0.45, start + 0.003);
      out.gain.exponentialRampToValueAtTime(0.001, start + duration);
      osc.connect(out);
      out.connect(ensureMaster());
      osc.start(start);
      osc.stop(start + duration);
      track(osc, [out]);
      track(out);
    }
  }

  function carriageReturn(gain, opts) {
    const start = ctx.currentTime;
    const duration = Math.min(0.45, Math.max(0, (opts?.sweepMs ?? 120) / 1000));
    const osc = ctx.createOscillator();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(200, start);
    osc.frequency.linearRampToValueAtTime(70, start + duration);
    const out = ctx.createGain();
    out.gain.setValueAtTime(0, start);
    out.gain.linearRampToValueAtTime(gain * 0.8, start + 0.01);
    out.gain.linearRampToValueAtTime(0, start + duration);
    osc.connect(out);
    out.connect(ensureMaster());
    osc.start(start);
    osc.stop(start + duration);
    track(osc, [out]);
    // Short margin-stop thump: a low, brief pulse after the sweep.
    const thump = ctx.createOscillator();
    thump.type = 'sine';
    thump.frequency.value = 55;
    const thumpGain = ctx.createGain();
    const thumpAt = start + duration;
    thumpGain.gain.setValueAtTime(0, thumpAt);
    thumpGain.gain.linearRampToValueAtTime(gain * 0.64, thumpAt + 0.005);
    thumpGain.gain.linearRampToValueAtTime(0, thumpAt + 0.045);
    thump.connect(thumpGain);
    thumpGain.connect(ensureMaster());
    thump.start(thumpAt);
    thump.stop(thumpAt + 0.045);
    track(thump, [thumpGain]);
  }

  function unlock() {
    if (unlocking) return unlocking;
    if (ctx && ctx.state === 'closed') ctx = null;
    if (ctx && ctx.state === 'running') { unlocked = true; return Promise.resolve(true); }
    if (!ctx) {
      let candidate = null;
      try { candidate = getAudioContext(); } catch { candidate = null; }
      if (!candidate || candidate.state === 'closed') { unlocked = false; return Promise.resolve(false); }
      ctx = candidate;
    }
    // Optimistic: a gesture has been trusted, so schedule immediately (a
    // suspended context plays the scheduled nodes when it resumes). On
    // failure the flag drops and the SAME context is kept for the next retry.
    unlocked = true;
    const step = async () => {
      try {
        if (ctx.state !== 'running') await ctx.resume();
      } catch { unlocked = false; return false; }
      if (ctx.state === 'running') { unlocked = true; return true; }
      unlocked = false;
      return false;
    };
    const pending = step().then((ok) => { unlocking = null; return ok; }, () => { unlocking = null; unlocked = false; return false; });
    unlocking = pending;
    return pending;
  }

  function trigger(voice, _atMs, gain, opts) {
    if (!unlocked || !ctx || ctx.state === 'closed' || !AUDIO_VOICES.includes(voice)) return;
    const level = Math.min(1, Math.max(0, Number(gain) || 0));
    if (voice === 'motor') {
      if (level <= 0) { setVolume(0); stopMotor(); return; }
      setVolume(level);
      if (!motorNodes.length) startMotor(level);
      else updateMotorGain(level);
      return;
    }
    counts[voice] += 1;
    if (voice === 'bell') bell(level);
    else if (voice === 'carriageReturn') carriageReturn(level, opts);
    else if (Object.hasOwn(NOISE_DURATIONS, voice)) noiseBurst(voice, level);
  }

  function stop() {
    stopMotor();
    if (master) { try { master.gain.setValueAtTime(0, ctx ? ctx.currentTime : 0); } catch {} }
    for (const node of [...active]) silence(node);
    active.clear();
    master = null;
    masterGain = 0;
    // The unlock flag is kept: the context is reusable and the caller gates
    // all scheduling on visibility/mode, so a pageshow sync can restart it.
  }

  function state() {
    return {
      unlocked: Boolean(unlocked && ctx && ctx.state !== 'closed'),
      motorActive: motorNodes.length > 0,
      activeNodes: active.size,
      counts: { ...counts },
    };
  }

  return { unlock, trigger, stop, setVolume, state };
}
