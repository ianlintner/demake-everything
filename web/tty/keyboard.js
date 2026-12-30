export const DEFAULT_ANSWERBACK = "DMK-ASR33\r\n";

const SHIFT_MAP = {
  "1": "!", "2": '"', "3": "#", "4": "$", "5": "%", "6": "&", "7": "'",
  "8": "(", "9": ")", "0": "0", ":": "*", ";": "+", ",": "<", "-": "=",
  ".": ">", "/": "?", "@": "@", "[": "[", "\\": "\\", "]": "]", "^": "^", "_": "_",
};
const CTRL_MAP = {
  "@": 0x00, "[": 0x1b, "\\": 0x1c, "]": 0x1d, "^": 0x1e, "_": 0x1f,
};
const DEDICATED = { RETURN: 0x0d, LINE_FEED: 0x0a, RUB_OUT: 0x7f };
const MODIFIERS = new Set(["SHIFT", "CTRL", "REPT"]);
const CHAR_IDS = new Set([
  ...Array.from({ length: 26 }, (_, i) => String.fromCharCode(65 + i)),
  ...Array.from({ length: 10 }, (_, i) => String(i)),
  ",", ".", "/", ";", ":", "-", "@", "[", "\\", "]", "^", "_",
]);

function isCharacterId(id) {
  return id === "SPACE" || CHAR_IDS.has(id);
}

export function keyByte(id, { shift = false, ctrl = false } = {}) {
  if (typeof id !== "string") return null;
  if (Object.hasOwn(DEDICATED, id)) return DEDICATED[id];
  if (!isCharacterId(id)) return null;
  if (ctrl) {
    if (Object.hasOwn(CTRL_MAP, id)) return CTRL_MAP[id];
    if (id.length === 1 && id >= "A" && id <= "Z") return id.charCodeAt(0) - 64;
    return null;
  }
  if (shift) {
    if (id === "SPACE") return 0x20;
    if (Object.hasOwn(SHIFT_MAP, id)) return SHIFT_MAP[id].charCodeAt(0);
    return id.charCodeAt(0); // letters
  }
  return id === "SPACE" ? 0x20 : id.charCodeAt(0);
}

function intervalFor(speed) {
  return speed === "1x" ? 100 : speed === "3x" ? 100 / 3 : null;
}

function validateAnswerback(answerback) {
  if (typeof answerback !== "string" || answerback.length === 0) {
    throw new TypeError("answerback must be a nonempty string");
  }
  for (const ch of answerback) {
    const code = ch.codePointAt(0);
    if (!((code >= 0x20 && code <= 0x5f) || code === 0x0d || code === 0x0a)) {
      throw new TypeError("answerback contains an unsupported character");
    }
  }
}

export function createKeyboard(options = {}) {
  if (options === null || typeof options !== "object") {
    throw new TypeError("options must be an object");
  }
  const {
    nowMs, onLocalByte, onLineByte, onBreak, onCoreEvent,
    answerback = DEFAULT_ANSWERBACK, lineLoopback = true,
  } = options;
  for (const [name, fn] of [["nowMs", nowMs], ["onLocalByte", onLocalByte], ["onLineByte", onLineByte], ["onBreak", onBreak], ["onCoreEvent", onCoreEvent]]) {
    if (typeof fn !== "function") throw new TypeError(`${name} must be a function`);
  }
  if (typeof lineLoopback !== "boolean") throw new TypeError("lineLoopback must be a boolean");
  validateAnswerback(answerback);

  let switchMode = "local";
  let speed = "1x";
  let loopback = lineLoopback;
  let lineByteCount = 0;
  let localByteCount = 0;
  let latchedKey = null;
  let latchedByte = null; // resolved byte for REPT
  const modifiers = { shift: false, ctrl: false, rept: false };
  let repeatDeadline = null; // null = not armed
  let answerbackQueue = []; // remaining byte codes
  let answerbackDeadline = null;

  // Depth counter, not a flag: routeByte/pressKey/step may nest (e.g.
  // step() -> routeByte() -> sink -> step()). A nested delivery frame
  // must not clear the outer frame's guard when it unwinds.
  let frameDepth = 0;
  const enterFrame = () => { frameDepth += 1; };
  const exitFrame = () => { frameDepth -= 1; };
  const inFrame = () => frameDepth > 0;

  function routeByte(byte) {
    if (typeof byte !== "number" || !Number.isInteger(byte)) {
      throw new TypeError("byte must be an integer");
    }
    if (byte < 0 || byte > 255) throw new RangeError("byte must be in 0..255");
    if (switchMode === "off") return false;
    // Hold a delivery frame over both sinks so a sink calling step()
    // reentrantly is a no-op, whether routeByte was called directly or
    // from pressKey/step.
    enterFrame();
    try {
      if (switchMode === "local") {
        localByteCount += 1;
        onLocalByte(byte);
        return true;
      }
      lineByteCount += 1;
      onLineByte(byte);
      // Re-check live state: a synchronous callback may have switched away
      // from LINE or disabled loopback before the echo is emitted.
      if (switchMode === "line" && loopback) {
        localByteCount += 1;
        onLocalByte(byte);
      }
      return true;
    } finally {
      exitFrame();
    }
  }

  function clearHold() {
    latchedKey = null;
    latchedByte = null;
    repeatDeadline = null;
    modifiers.shift = false;
    modifiers.ctrl = false;
    modifiers.rept = false;
  }

  function armRepeatIfNeeded() {
    // Only arm when no deadline is already pending: pressing a modifier
    // while a repeat is already scheduled must not postpone it.
    if (repeatDeadline !== null) return;
    if (modifiers.rept && latchedKey !== null && latchedByte !== null &&
        latchedByte >= 0x20 && latchedByte <= 0x5f) {
      const interval = intervalFor(speed);
      repeatDeadline = interval === null ? null : nowMs() + interval;
    }
  }
  function repeatEligible() {
    return modifiers.rept && latchedKey !== null && latchedByte !== null &&
      latchedByte >= 0x20 && latchedByte <= 0x5f;
  }

  function pressKey(id) {
    if (switchMode === "off") return false;
    if (MODIFIERS.has(id)) {
      const key = id === "SHIFT" ? "shift" : id === "CTRL" ? "ctrl" : "rept";
      if (modifiers[key]) return false;
      modifiers[key] = true;
      armRepeatIfNeeded();
      return true;
    }
    if (latchedKey !== null || answerbackQueue.length > 0) {
      // 1-key lockout: a second non-modifier press (including a repeat of the
      // latched key, or any press while an answerback stream is pending) is
      // rejected without touching latch or counters.
      return false;
    }
    if (id === "BREAK") {
      latchedKey = "BREAK";
      latchedByte = null;
      enterFrame();
      try {
        onBreak();
        onCoreEvent({ type: "key", code: "BREAK" });
      } finally {
        exitFrame();
      }
      return true;
    }
    if (id === "HERE_IS") {
      latchedKey = "HERE_IS";
      latchedByte = null;
      const bytes = Array.from(answerback, (ch) => ch.charCodeAt(0));
      // Install queue/deadline BEFORE any callback so reentrant releases,
      // presses and switch changes observe (and can cancel) the stream.
      answerbackQueue = bytes.slice(1);
      const interval = intervalFor(speed);
      answerbackDeadline = answerbackQueue.length > 0 ? (interval === null ? null : nowMs() + interval) : null;
      // Frame covers onCoreEvent too: a sink calling step() there must be
      // a no-op, not consume the first queued answerback byte early.
      enterFrame();
      try {
        onCoreEvent({ type: "key", code: "HERE_IS" });
        // routeByte itself checks the live switch; a callback that switched
        // OFF has already cancelled the queue above.
        routeByte(bytes[0]);
      } finally {
        exitFrame();
      }
      return true;
    }
    const byte = keyByte(id, { shift: modifiers.shift, ctrl: modifiers.ctrl });
    if (byte === null) return false;
    latchedKey = id;
    latchedByte = byte;
    // Frame covers onCoreEvent and routeByte alike.
    enterFrame();
    try {
      onCoreEvent({ type: "key", code: id });
      routeByte(byte);
    } finally {
      exitFrame();
    }
    if (latchedKey === id && latchedByte === byte) armRepeatIfNeeded();
    return true;
  }

  function releaseKey(id) {
    if (MODIFIERS.has(id)) {
      const key = id === "SHIFT" ? "shift" : id === "CTRL" ? "ctrl" : "rept";
      if (!modifiers[key]) return false;
      modifiers[key] = false;
      if (key === "rept") repeatDeadline = null;
      return true;
    }
    if (latchedKey === null || latchedKey !== id) return false;
    latchedKey = null;
    latchedByte = null;
    repeatDeadline = null;
    return true;
  }

  function releaseAll() {
    clearHold();
  }

  function setSwitch(mode) {
    if (mode !== "local" && mode !== "off" && mode !== "line") {
      throw new TypeError("switchMode must be 'local', 'off' or 'line'");
    }
    switchMode = mode;
    clearHold();
    answerbackQueue = [];
    answerbackDeadline = null;
  }

  function setLineLoopback(value) {
    if (typeof value !== "boolean") throw new TypeError("lineLoopback must be a boolean");
    loopback = value;
  }

  function setSpeed(mode) {
    if (mode !== "1x" && mode !== "3x" && mode !== "instant") {
      throw new TypeError("speed must be '1x', '3x' or 'instant'");
    }
    speed = mode;
    const now = nowMs();
    if (repeatEligible()) {
      const interval = intervalFor(speed);
      repeatDeadline = interval === null ? null : now + interval;
    } else {
      repeatDeadline = null;
    }
    if (answerbackQueue.length > 0) {
      const interval = intervalFor(speed);
      answerbackDeadline = interval === null ? null : now + interval;
    }
  }

  function step() {
    // Reentrant calls (any sink calling step() while a delivery frame is
    // active) are a no-op: return 0 and deliver nothing. Only one byte
    // per frame.
    if (inFrame()) return 0;
    enterFrame();
    try {
      if (answerbackQueue.length > 0) {
        if (speed !== "instant" && (answerbackDeadline === null || nowMs() < answerbackDeadline)) return 0;
        const byte = answerbackQueue.shift();
        // Consume the slot before routing so nested callbacks cannot reuse it.
        const now = nowMs();
        if (answerbackQueue.length > 0) {
          const interval = intervalFor(speed);
          answerbackDeadline = interval === null ? null : now + interval;
        } else {
          answerbackDeadline = null;
        }
        routeByte(byte);
        return 1;
      }
      if (repeatEligible()) {
        if (speed === "instant") {
          routeByte(latchedByte);
          return 1;
        }
        if (repeatDeadline === null || nowMs() < repeatDeadline) return 0;
        repeatDeadline = nowMs() + intervalFor(speed);
        routeByte(latchedByte);
        return 1;
      }
      return 0;
    } finally {
      exitFrame();
    }
  }

  function active() {
    if (answerbackQueue.length > 0) return true;
    return Boolean(modifiers.rept && latchedKey !== null && latchedByte !== null &&
      latchedByte >= 0x20 && latchedByte <= 0x5f);
  }

  function state() {
    return {
      switchMode,
      lineLoopback: loopback,
      lineByteCount,
      localByteCount,
      latchedKey,
      modifiers: { shift: modifiers.shift, ctrl: modifiers.ctrl, rept: modifiers.rept },
    };
  }

  return { pressKey, releaseKey, releaseAll, setSwitch, setLineLoopback, setSpeed, step, active, routeByte, state };
}
