import { test } from "node:test";
import assert from "node:assert/strict";
import { DEFAULT_ANSWERBACK, keyByte, createKeyboard } from "../../../web/tty/keyboard.js";
import { keyRows, keyForEvent, keyState, createKeyOwners } from "../../../web/tty/keys-ui.js";

const CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789,./:;-@[]\\^_";

function makeKeyboard(opts = {}) {
  let now = 0;
  const log = { local: [], line: [], breaks: 0, events: [] };
  const kb = createKeyboard({
    nowMs: () => now,
    onLocalByte: (b) => log.local.push(b),
    onLineByte: (b) => log.line.push(b),
    onBreak: () => { log.breaks += 1; },
    onCoreEvent: (e) => log.events.push({ ...e }),
    ...opts,
  });
  return { kb, log, setNow: (v) => { now = v; }, advance: (d) => { now += d; } };
}

test("DEFAULT_ANSWERBACK", () => {
  assert.equal(DEFAULT_ANSWERBACK, "DMK-ASR33\r\n");
});

test("keyByte unshifted characters", () => {
  for (const ch of CHARS) assert.equal(keyByte(ch), ch.charCodeAt(0), ch);
  assert.equal(keyByte("SPACE"), 0x20);
});

test("keyByte SHIFT mappings", () => {
  const expected = { "1": "!", "2": '"', "3": "#", "4": "$", "5": "%", "6": "&", "7": "'", "8": "(", "9": ")", "0": "0", ":": "*", ";": "+", ",": "<", "-": "=", ".": ">", "/": "?", "@": "@", "[": "[", "\\": "\\", "]": "]", "^": "^", "_": "_" };
  for (const [k, v] of Object.entries(expected)) assert.equal(keyByte(k, { shift: true }), v.charCodeAt(0), k);
  for (const ch of "ABCDEFGHIJKLMNOPQRSTUVWXYZ") assert.equal(keyByte(ch, { shift: true }), ch.charCodeAt(0));
  assert.equal(keyByte("SPACE", { shift: true }), 0x20);
});

test("keyByte CTRL mappings", () => {
  assert.equal(keyByte("@", { ctrl: true }), 0x00);
  for (let i = 0; i < 26; i++) assert.equal(keyByte(String.fromCharCode(65 + i), { ctrl: true }), i + 1);
  assert.equal(keyByte("G", { ctrl: true }), 0x07);
  assert.equal(keyByte("J", { ctrl: true }), 0x0a);
  assert.equal(keyByte("M", { ctrl: true }), 0x0d);
  assert.equal(keyByte("[", { ctrl: true }), 0x1b);
  assert.equal(keyByte("\\", { ctrl: true }), 0x1c);
  assert.equal(keyByte("]", { ctrl: true }), 0x1d);
  assert.equal(keyByte("^", { ctrl: true }), 0x1e);
  assert.equal(keyByte("_", { ctrl: true }), 0x1f);
  // CTRL wins over SHIFT
  assert.equal(keyByte("A", { ctrl: true, shift: true }), 0x01);
  assert.equal(keyByte("@", { ctrl: true, shift: true }), 0x00);
  // Unmapped CTRL -> null
  for (const k of ["1", "0", ",", ".", "/", ";", ":", "-", "SPACE"]) assert.equal(keyByte(k, { ctrl: true }), null, k);
});

test("keyByte dedicated keys ignore modifiers, unknown/modifiers null", () => {
  for (const m of [{}, { shift: true }, { ctrl: true }, { shift: true, ctrl: true }]) {
    assert.equal(keyByte("RETURN", m), 0x0d);
    assert.equal(keyByte("LINE_FEED", m), 0x0a);
    assert.equal(keyByte("RUB_OUT", m), 0x7f);
  }
  for (const k of ["SHIFT", "CTRL", "REPT", "BREAK", "HERE_IS", "FOO", "a", "", "SPACE ", "ENTER"]) assert.equal(keyByte(k), null, k);
  assert.equal(keyByte(), null);
});

test("constructor validation, zero callbacks during construction", () => {
  assert.throws(() => createKeyboard({}), TypeError);
  assert.throws(() => createKeyboard(), TypeError);
  const base = { nowMs: () => 0, onLocalByte: () => {}, onLineByte: () => {}, onBreak: () => {}, onCoreEvent: () => {} };
  assert.throws(() => createKeyboard({ ...base, nowMs: 1 }), TypeError);
  assert.throws(() => createKeyboard({ ...base, onBreak: null }), TypeError);
  assert.throws(() => createKeyboard({ ...base, lineLoopback: "yes" }), TypeError);
  for (const bad of ["", "lower", "a", "\t", "A~", "\x00", "A\x7f", 42, null]) {
    assert.throws(() => createKeyboard({ ...base, answerback: bad }), TypeError, String(bad));
  }
  assert.doesNotThrow(() => createKeyboard({ ...base, answerback: "OK\r\n" }));
  const { log } = makeKeyboard();
  assert.deepEqual(log.local, []); assert.deepEqual(log.line, []); assert.equal(log.breaks, 0); assert.deepEqual(log.events, []);
});

test("initial state and defensive copies", () => {
  const { kb } = makeKeyboard();
  assert.deepEqual(kb.state(), { switchMode: "local", lineLoopback: true, lineByteCount: 0, localByteCount: 0, latchedKey: null, modifiers: { shift: false, ctrl: false, rept: false } });
  const s = kb.state(); s.modifiers.shift = true; s.switchMode = "off";
  assert.equal(kb.state().modifiers.shift, false);
  assert.equal(kb.state().switchMode, "local");
});

test("routeByte routing and validation", () => {
  const { kb, log } = makeKeyboard();
  assert.equal(kb.routeByte(65), true); // local
  assert.deepEqual(log.local, [65]); assert.deepEqual(log.line, []);
  kb.setSwitch("line");
  assert.equal(kb.routeByte(66), true); // loopback on
  assert.deepEqual(log.line, [66]); assert.deepEqual(log.local, [65, 66]);
  kb.setLineLoopback(false);
  assert.equal(kb.routeByte(67), true);
  assert.deepEqual(log.line, [66, 67]); assert.deepEqual(log.local, [65, 66]);
  kb.setSwitch("off");
  assert.equal(kb.routeByte(68), false);
  assert.equal(kb.state().lineByteCount, 2); assert.equal(kb.state().localByteCount, 2);
  for (const bad of [-1, 256, 1.5, "A", null]) assert.throws(() => kb.routeByte(bad), Error, String(bad));
  assert.equal(kb.state().lineByteCount, 2);
  // zero is valid
  kb.setSwitch("local"); assert.equal(kb.routeByte(0), true); assert.deepEqual(log.local.at(-1), 0);
});

test("setters validate before mutation", () => {
  const { kb } = makeKeyboard();
  assert.throws(() => kb.setSwitch("LINE"), TypeError);
  assert.throws(() => kb.setSpeed("2x"), TypeError);
  assert.throws(() => kb.setLineLoopback(1), TypeError);
  assert.equal(kb.state().switchMode, "local");
  assert.equal(kb.setSwitch("line"), undefined);
  assert.equal(kb.setLineLoopback(false), undefined);
  assert.equal(kb.setSpeed("3x"), undefined);
});

test("press/release, 1-key lockout, modifiers non-locking", () => {
  const { kb, log } = makeKeyboard();
  assert.equal(kb.pressKey("A"), true);
  assert.deepEqual(log.local, [65]); assert.deepEqual(log.events, [{ type: "key", code: "A" }]);
  assert.equal(kb.pressKey("B"), false); // lockout
  assert.equal(kb.pressKey("A"), false); // repeated
  assert.equal(kb.pressKey("SHIFT"), true);
  assert.equal(kb.pressKey("SHIFT"), false);
  assert.equal(kb.pressKey("B"), false);
  assert.equal(kb.releaseKey("SHIFT"), true);
  assert.equal(kb.releaseKey("SHIFT"), false);
  assert.equal(kb.releaseKey("B"), false);
  assert.equal(kb.releaseKey("A"), true);
  assert.equal(kb.releaseKey("A"), false);
  assert.deepEqual(log.local, [65]);
  assert.equal(kb.state().latchedKey, null);
});

test("modifiers affect press byte; CTRL unmapped rejected without latch", () => {
  const { kb, log } = makeKeyboard();
  kb.pressKey("SHIFT"); assert.equal(kb.pressKey("1"), true); assert.deepEqual(log.local, [33]);
  kb.releaseKey("SHIFT"); kb.releaseKey("1");
  kb.pressKey("CTRL"); assert.equal(kb.pressKey("1"), false); assert.equal(kb.state().latchedKey, null);
  assert.equal(kb.pressKey("G"), true); assert.deepEqual(log.local.at(-1), 0x07);
  kb.releaseKey("CTRL"); kb.releaseKey("G");
  assert.equal(kb.pressKey("UNKNOWN"), false);
});

test("OFF rejects all presses, no side effects", () => {
  const { kb, log } = makeKeyboard();
  kb.setSwitch("off");
  for (const k of ["A", "SHIFT", "BREAK", "HERE_IS", "RETURN"]) assert.equal(kb.pressKey(k), false, k);
  assert.deepEqual(log.local, []); assert.deepEqual(log.events, []); assert.equal(log.breaks, 0);
  assert.deepEqual(kb.state().modifiers, { shift: false, ctrl: false, rept: false });
});

test("BREAK and RUB_OUT", () => {
  const { kb, log } = makeKeyboard();
  assert.equal(kb.pressKey("BREAK"), true);
  assert.equal(log.breaks, 1); assert.deepEqual(log.events, [{ type: "key", code: "BREAK" }]);
  assert.deepEqual(log.local, []); assert.equal(kb.state().localByteCount, 0);
  kb.releaseKey("BREAK");
  assert.equal(kb.pressKey("RUB_OUT"), true);
  assert.deepEqual(log.local, [0x7f]); assert.equal(kb.state().localByteCount, 1);
});

test("REPT only printable, timing boundaries 1x, modifier release independence", () => {
  const { kb, log, setNow, advance } = makeKeyboard();
  kb.pressKey("REPT"); kb.pressKey("A"); // press at t=0
  setNow(99); assert.equal(kb.step(), 0);
  setNow(100); assert.equal(kb.step(), 1);
  setNow(199); assert.equal(kb.step(), 0);
  setNow(200); assert.equal(kb.step(), 1);
  kb.releaseKey("REPT"); // latched byte independent; no more repeats
  setNow(300); assert.equal(kb.step(), 0);
  assert.deepEqual(log.local, [65, 65, 65]);
  kb.releaseKey("A");
  // non-printable latched key does not repeat
  kb.pressKey("REPT"); kb.pressKey("RETURN"); advance(1000); assert.equal(kb.step(), 0);
  kb.releaseAll(); assert.equal(kb.active(), false);
});

test("REPT 3x timing and suspended tick rebase (at most 1, no burst)", () => {
  const { kb, log, setNow } = makeKeyboard();
  kb.setSpeed("3x"); kb.pressKey("REPT"); kb.pressKey("A");
  setNow(33); assert.equal(kb.step(), 0);
  setNow(34); assert.equal(kb.step(), 1); // 100/3 = 33.33...
  setNow(10000); assert.equal(kb.step(), 1); // late: exactly one
  assert.equal(kb.step(), 0); // rebased from 10000
  setNow(10033); assert.equal(kb.step(), 0);
  setNow(10034); assert.equal(kb.step(), 1);
  assert.equal(log.local.length, 4);
});

test("REPT instant: one per step", () => {
  const { kb, log } = makeKeyboard();
  kb.setSpeed("instant"); kb.pressKey("REPT"); kb.pressKey("A");
  assert.equal(kb.active(), true);
  assert.equal(kb.step(), 1); assert.equal(kb.step(), 1);
  kb.releaseKey("A"); assert.equal(kb.step(), 0); assert.equal(kb.active(), false);
  assert.equal(log.local.length, 3);
});

test("REPT starts when REPT pressed after key, setSpeed rebases", () => {
  const { kb, setNow } = makeKeyboard();
  kb.pressKey("A"); setNow(50); kb.pressKey("REPT");
  setNow(149); assert.equal(kb.step(), 0); setNow(150); assert.equal(kb.step(), 1);
  setNow(160); kb.setSpeed("3x"); // rebase deadline 160+33.33
  setNow(193); assert.equal(kb.step(), 0); setNow(194); assert.equal(kb.step(), 1);
});

test("HERE_IS default paced, blocks overlap, non-repeating", () => {
  const { kb, log, setNow } = makeKeyboard();
  assert.equal(kb.pressKey("HERE_IS"), true);
  assert.deepEqual(log.local, [68]); // D immediately
  assert.equal(kb.active(), true);
  assert.equal(kb.pressKey("A"), false); // blocked
  kb.pressKey("REPT");
  setNow(100); assert.equal(kb.step(), 1);
  assert.equal(kb.pressKey("A"), false);
  setNow(10000); assert.equal(kb.step(), 1); // one, rebased
  assert.equal(kb.step(), 0);
  for (let i = 0; i < 20 && kb.active(); i++) { setNow(10000 + i * 100); kb.step(); }
  assert.equal(kb.active(), false);
  assert.equal(Buffer.from(log.local).toString("latin1"), "DMK-ASR33\r\n");
  kb.releaseKey("HERE_IS"); kb.releaseKey("REPT");
  assert.equal(kb.pressKey("A"), true);
});

test("HERE_IS custom answerback, instant one per step", () => {
  const { kb, log } = makeKeyboard({ answerback: "OK\r\n" });
  kb.setSpeed("instant"); kb.pressKey("HERE_IS");
  assert.deepEqual(log.local, [79]);
  assert.equal(kb.step(), 1); assert.equal(kb.step(), 1); assert.equal(kb.step(), 1); assert.equal(kb.step(), 0);
  assert.equal(Buffer.from(log.local).toString("latin1"), "OK\r\n");
});

test("HERE_IS routes via LINE/loopback", () => {
  const { kb, log, setNow } = makeKeyboard({ answerback: "AB" });
  kb.setSwitch("line"); kb.setLineLoopback(false);
  kb.pressKey("HERE_IS"); setNow(100); kb.step();
  assert.deepEqual(log.line, [65, 66]); assert.deepEqual(log.local, []);
});

test("releaseAll preserves accepted answerback", () => {
  const { kb, log, setNow } = makeKeyboard({ answerback: "AB" });
  kb.pressKey("HERE_IS"); kb.releaseAll();
  assert.equal(kb.state().latchedKey, null);
  setNow(100); assert.equal(kb.step(), 1);
  assert.deepEqual(log.local, [65, 66]);
});

test("setSwitch cancels holds/repeat/answerback, keeps counts", () => {
  const { kb, log, setNow } = makeKeyboard({ answerback: "AB" });
  kb.pressKey("HERE_IS"); kb.pressKey("REPT");
  kb.setSwitch("line");
  assert.equal(kb.active(), false);
  assert.deepEqual(kb.state().modifiers, { shift: false, ctrl: false, rept: false });
  setNow(10000); assert.equal(kb.step(), 0);
  assert.deepEqual(log.local, [65]);
  assert.equal(kb.state().localByteCount, 1);
  // return from OFF produces no backlog
  kb.pressKey("REPT"); kb.pressKey("A"); kb.setSwitch("off"); kb.setSwitch("local");
  setNow(20000); assert.equal(kb.step(), 0);
  assert.deepEqual(log.local, [65, 65]);
});

test("active idle initially and with latch but no REPT", () => {
  const { kb } = makeKeyboard();
  assert.equal(kb.active(), false);
  kb.pressKey("A"); assert.equal(kb.active(), false);
});

test("releaseKey(null/undefined) returns false in all modes", () => {
  const { kb } = makeKeyboard();
  for (const mode of ["local", "line", "off"]) {
    kb.setSwitch(mode);
    assert.equal(kb.releaseKey(null), false, mode);
    assert.equal(kb.releaseKey(undefined), false, mode);
  }
});

test("REPT deadline preserved when SHIFT/CTRL pressed while held (both orders)", () => {
  for (const mod of ["SHIFT", "CTRL"]) {
    const { kb, setNow } = makeKeyboard();
    kb.pressKey("REPT"); kb.pressKey("A"); setNow(50); kb.pressKey(mod);
    setNow(99); assert.equal(kb.step(), 0, mod); setNow(100); assert.equal(kb.step(), 1, mod);
    kb.releaseAll();
  }
  // key pressed first, then REPT, then modifier
  const { kb, setNow } = makeKeyboard();
  kb.pressKey("A"); setNow(10); kb.pressKey("REPT"); setNow(20); kb.pressKey("CTRL");
  setNow(109); assert.equal(kb.step(), 0); setNow(110); assert.equal(kb.step(), 1);
});

test("setSpeed instant to paced rebases repeat deadline", () => {
  for (const dest of ["1x", "3x"]) {
    const { kb, setNow } = makeKeyboard();
    kb.setSpeed("instant"); kb.pressKey("REPT"); kb.pressKey("A");
    setNow(10); kb.setSpeed(dest);
    assert.equal(kb.active(), true, dest);
    const interval = dest === "1x" ? 100 : 100 / 3;
    assert.equal(kb.step(), 0, dest);
    setNow(10 + Math.ceil(interval) - 1); assert.equal(kb.step(), 0, dest);
    setNow(10 + Math.ceil(interval)); assert.equal(kb.step(), 1, dest);
    kb.releaseAll();
  }
});

test("routing deltas individually: OFF (0,0) LOCAL (0,1) LINE loopback (1,1)/(1,0)", () => {
  const { kb } = makeKeyboard();
  kb.setSwitch("off");
  let before = [kb.state().lineByteCount, kb.state().localByteCount];
  kb.routeByte(1);
  assert.deepEqual([kb.state().lineByteCount - before[0], kb.state().localByteCount - before[1]], [0, 0]);
  kb.setSwitch("local"); before = [kb.state().lineByteCount, kb.state().localByteCount];
  kb.routeByte(2);
  assert.deepEqual([kb.state().lineByteCount - before[0], kb.state().localByteCount - before[1]], [0, 1]);
  kb.setSwitch("line"); kb.setLineLoopback(true); before = [kb.state().lineByteCount, kb.state().localByteCount];
  kb.routeByte(3);
  assert.deepEqual([kb.state().lineByteCount - before[0], kb.state().localByteCount - before[1]], [1, 1]);
  kb.setLineLoopback(false); before = [kb.state().lineByteCount, kb.state().localByteCount];
  kb.routeByte(4);
  assert.deepEqual([kb.state().lineByteCount - before[0], kb.state().localByteCount - before[1]], [1, 0]);
});

test("BREAK leaves both byte counters unchanged", () => {
  const { kb } = makeKeyboard();
  kb.routeByte(65); const before = [kb.state().lineByteCount, kb.state().localByteCount];
  kb.pressKey("BREAK");
  assert.deepEqual([kb.state().lineByteCount, kb.state().localByteCount], before);
});

test("HERE_IS released mid-stream still blocks until drain and does not repeat", () => {
  const { kb, log, setNow } = makeKeyboard({ answerback: "AB" });
  kb.pressKey("HERE_IS"); kb.releaseKey("HERE_IS"); kb.pressKey("REPT");
  assert.equal(kb.pressKey("A"), false);
  setNow(100); assert.equal(kb.step(), 1);
  assert.deepEqual(log.local, [65, 66]);
  assert.equal(kb.active(), false);
  setNow(1000); assert.equal(kb.step(), 0);
  assert.deepEqual(log.local, [65, 66]);
});

test("reentrant callbacks cannot bypass interlock, switch cancel, or pacing", () => {
  // HERE_IS onCoreEvent releases then tries another key: queue still blocks it.
  let now = 0; const seen = [];
  const kb1 = createKeyboard({
    nowMs: () => now,
    onLocalByte: (b) => seen.push(b),
    onLineByte: () => {}, onBreak: () => {},
    onCoreEvent: (e) => { if (e.code === "HERE_IS") { kb1.releaseKey("HERE_IS"); kb1.pressKey("A"); } },
    answerback: "AB",
  });
  kb1.pressKey("HERE_IS");
  assert.deepEqual(seen, [65]); // first byte only, A was blocked
  now = 100; assert.equal(kb1.step(), 1); assert.deepEqual(seen, [65, 66]);
  // Switching OFF inside onCoreEvent cancels the installed queue.
  let now2 = 0; const seen2 = [];
  const kb2 = createKeyboard({
    nowMs: () => now2,
    onLocalByte: (b) => seen2.push(b),
    onLineByte: () => {}, onBreak: () => {},
    onCoreEvent: (e) => { if (e.code === "HERE_IS") kb2.setSwitch("off"); },
    answerback: "AB",
  });
  kb2.pressKey("HERE_IS"); now2 = 100; assert.equal(kb2.step(), 0); assert.deepEqual(seen2, []);
  // LINE sink switching OFF suppresses loopback echo.
  const kb3 = createKeyboard({
    nowMs: () => 0,
    onLocalByte: (b) => seen2.push(b),
    onLineByte: () => kb3.setSwitch("off"),
    onBreak: () => {}, onCoreEvent: () => {},
  });
  kb3.setSwitch("line"); kb3.routeByte(7);
  assert.equal(kb3.state().localByteCount, 0);
  // Nested step() inside a sink returns 0 and does not reuse the slot.
  let nested = -1; let now4 = 0;
  const kb4 = createKeyboard({
    nowMs: () => now4,
    onLocalByte: () => { nested = kb4.step(); },
    onLineByte: () => {}, onBreak: () => {}, onCoreEvent: () => {},
    answerback: "AB",
  });
  kb4.pressKey("HERE_IS"); now4 = 100; assert.equal(kb4.step(), 1); assert.equal(nested, 0);
});

test("reentrant step() is a documented no-op: nested step returns 0 and delivers no byte", () => {
  // Instant REPT: sink calls step(); nested must not deliver an extra byte.
  let nested = -1;
  const seen = [];
  const kb = createKeyboard({
    nowMs: () => 0,
    onLocalByte: (b) => { seen.push(b); nested = kb.step(); },
    onLineByte: () => {}, onBreak: () => {}, onCoreEvent: () => {},
  });
  kb.setSpeed("instant");
  kb.pressKey("REPT"); kb.pressKey("A"); // press delivers one byte; sink calls step()
  assert.equal(seen.length, 1);
  assert.equal(nested, 0);
  // Nested instant REPT inside a plain press sink: outer step delivers 1, nested 0.
  let outer = kb.step();
  assert.equal(outer, 1);
  assert.equal(nested, 0);
  assert.equal(seen.length, 2);
});

test("reentrant step() nested from a paced answerback sink delivers no extra byte", () => {
  let nested = -1;
  const seen = [];
  const kb = createKeyboard({
    nowMs: () => 0,
    onLocalByte: (b) => { seen.push(b); nested = kb.step(); },
    onLineByte: () => {}, onBreak: () => {}, onCoreEvent: () => {},
    answerback: "AB",
  });
  kb.pressKey("HERE_IS"); // first byte
  assert.equal(nested, 0);
  assert.equal(seen.length, 1);
});

test("reentrant step() from onCoreEvent is a no-op (ordinary key, instant REPT)", () => {
  let nested = -1;
  const seen = [];
  const kb = createKeyboard({
    nowMs: () => 0,
    onLocalByte: (b) => seen.push(b),
    onLineByte: () => {}, onBreak: () => {},
    onCoreEvent: () => { nested = kb.step(); },
  });
  kb.setSpeed("instant");
  kb.pressKey("REPT");
  assert.equal(kb.pressKey("A"), true);
  assert.equal(nested, 0);
  assert.deepEqual(seen, [65]); // exactly one byte; nested step delivered none
  // Frame unwound: a top-level step still delivers the repeat.
  assert.equal(kb.step(), 1);
  assert.deepEqual(seen, [65, 65]);
});

test("reentrant step() from onCoreEvent is a no-op (HERE_IS, instant)", () => {
  let nested = -1;
  const seen = [];
  const kb = createKeyboard({
    nowMs: () => 0,
    onLocalByte: (b) => seen.push(b),
    onLineByte: () => {}, onBreak: () => {},
    onCoreEvent: () => { nested = kb.step(); },
    answerback: "AB",
  });
  kb.setSpeed("instant");
  assert.equal(kb.pressKey("HERE_IS"), true);
  assert.equal(nested, 0);
  assert.deepEqual(seen, [65]); // first byte only; nested step did not consume queue
  assert.equal(kb.step(), 1);
  assert.deepEqual(seen, [65, 66]);
});

test("reentrant step() from direct routeByte sink and onBreak is a no-op", () => {
  let nested = -1;
  const seen = [];
  const kb = createKeyboard({
    nowMs: () => 0,
    onLocalByte: (b) => { seen.push(b); nested = kb.step(); },
    onLineByte: () => {}, onBreak: () => { nested = kb.step(); }, onCoreEvent: () => {},
  });
  kb.setSpeed("instant");
  kb.pressKey("REPT"); kb.pressKey("A");
  assert.equal(nested, 0);
  // Direct routeByte call: sink's nested step must not deliver a repeat.
  kb.routeByte(66);
  assert.equal(nested, 0);
  assert.deepEqual(seen, [65, 66]);
  // BREAK callbacks are framed too.
  kb.releaseKey("A");
  assert.equal(kb.pressKey("BREAK"), true);
  assert.equal(nested, 0);
  assert.deepEqual(seen, [65, 66]);
  // Frame unwound after a throwing sink: no wedge.
  let thrown = false;
  const kb2 = createKeyboard({
    nowMs: () => 0,
    onLocalByte: () => { if (!thrown) { thrown = true; throw new Error("boom"); } },
    onLineByte: () => {}, onBreak: () => {}, onCoreEvent: () => {},
  });
  assert.throws(() => kb2.pressKey("A"), /boom/);
  kb2.releaseAll();
  kb2.setSpeed("instant"); kb2.pressKey("REPT"); kb2.pressKey("A");
  assert.equal(kb2.step(), 1);
});
test("keyRows exact order and freshness", () => {
  assert.deepEqual(keyRows(), [
    ['1','2','3','4','5','6','7','8','9','0','-',':','HERE_IS','RUB_OUT'],
    ['Q','W','E','R','T','Y','U','I','O','P','@','[',']'],
    ['CTRL','A','S','D','F','G','H','J','K','L',';','RETURN','LINE_FEED'],
    ['SHIFT','Z','X','C','V','B','N','M',',','.','/','\\','^','_','REPT','BREAK'],
    ['SPACE']]);
  keyRows()[0].push('X'); assert.equal(keyRows()[0].length, 14);
});
test("keyForEvent physical and punctuation", () => {
  assert.equal(keyForEvent({code:'Digit3'}), '3'); assert.equal(keyForEvent({code:'KeyQ'}), 'Q');
  assert.equal(keyForEvent({code:'ShiftRight'}), 'SHIFT'); assert.equal(keyForEvent({code:'ControlLeft'}), 'CTRL');
  assert.equal(keyForEvent({code:'Space'}), 'SPACE'); assert.equal(keyForEvent({code:'Enter'}), 'RETURN');
  assert.equal(keyForEvent({code:'Escape'}), 'BREAK'); assert.equal(keyForEvent({code:'Delete'}), 'RUB_OUT');
  assert.equal(keyForEvent({code:'F6'}), 'LINE_FEED'); assert.equal(keyForEvent({code:'F7'}), 'HERE_IS'); assert.equal(keyForEvent({code:'F8'}), 'REPT');
  assert.equal(keyForEvent({code:'Semicolon', key:';'}), ';'); assert.equal(keyForEvent({code:'Comma', key:','}), ',');
  assert.equal(keyForEvent({code:'Period', key:'.'}), '.'); assert.equal(keyForEvent({code:'Slash', key:'/'}), '/');
  assert.equal(keyForEvent({code:'Minus', key:'-'}), '-'); assert.equal(keyForEvent({code:'BracketLeft', key:'['}), '[');
  assert.equal(keyForEvent({code:'Backslash', key:'\\'}), '\\'); assert.equal(keyForEvent({code:'BracketRight', key:']'}), ']');
  assert.equal(keyForEvent({code:'Quote', key:"'"}), null); assert.equal(keyForEvent({code:'Tab'}), null);
  assert.equal(keyForEvent({code:'Semicolon', key:':'}), ':');
  assert.equal(keyForEvent({code:'Quote', key:':'}), ':');
  assert.equal(keyForEvent({code:'Semicolon', key:'+'}), ';');
  assert.equal(keyForEvent({code:'Comma', key:'<'}), ',');
  assert.equal(keyForEvent({code:'Digit1', key:'!'}), '1');
  assert.equal(keyForEvent({code:'KeyA', key:'a'}), 'A');
  assert.equal(keyForEvent({code:'Unidentified', key:'_'}), '_');
  assert.equal(keyForEvent({code:'Unidentified', key:'^'}), '^');
  assert.equal(keyForEvent({code:'Unidentified', key:'@'}), '@');
  assert.equal(keyForEvent({code:'Digit6', key:'^'}), '6');
  assert.equal(keyForEvent({code:'Digit2', key:'@'}), '2');
  assert.equal(keyForEvent({code:'Minus', key:'_'}), '_');
  assert.equal(keyForEvent({code:'BracketLeft', key:'{'}), '[');
  assert.equal(keyForEvent({code:'NumpadDivide', key:'/'}), '/');
  assert.equal(keyForEvent({code:'NumpadAdd', key:'+'}), null);
  assert.equal(keyForEvent({}), null); assert.equal(keyForEvent(null), null);
});
test("createKeyOwners coalesces and does not record rejected presses", () => {
  const pressed = []; const released = [];
  const owners = createKeyOwners({
    pressKey: (id) => { if (id === 'B') return false; pressed.push(id); return true; },
    releaseKey: (id) => { released.push(id); return true; },
  });
  assert.equal(owners.press('key:KeyA', 'A'), 'first');
  assert.equal(owners.press('pointer:1:A', 'A'), 'coalesced');
  assert.deepEqual(pressed, ['A']);
  assert.equal(owners.release('key:KeyA'), null); // second owner still holds
  assert.deepEqual(released, []);
  assert.equal(owners.release('pointer:1:A'), 'A');
  assert.deepEqual(released, ['A']);
  assert.equal(owners.press('key:KeyB', 'B'), null); // rejected: no owner recorded
  assert.equal(owners.size(), 0);
  assert.equal(owners.release('key:KeyB'), null);
  owners.press('key:ShiftLeft', 'SHIFT'); owners.press('key:KeyA', 'A');
  owners.clear(); assert.deepEqual(released.slice(-2), ['SHIFT', 'A']); assert.equal(owners.size(), 0);
});
test("keyState down/disabled", () => {
  const snap = { switchMode:'local', latchedKey:'A', modifiers:{shift:true,ctrl:false,rept:false} };
  assert.deepEqual(keyState('A', snap), {down:true, disabled:false});
  assert.deepEqual(keyState('SHIFT', snap), {down:true, disabled:false});
  assert.deepEqual(keyState('B', snap), {down:false, disabled:false});
  assert.deepEqual(keyState('A', {...snap, switchMode:'off'}), {down:true, disabled:true});
  assert.deepEqual(keyState('A', null), {down:false, disabled:false});
});
