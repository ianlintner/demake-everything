// Pure view model for the period keyboard and mode switch. No DOM, no clock.
const ROWS = [
  ['1','2','3','4','5','6','7','8','9','0','-',':','HERE_IS','RUB_OUT'],
  ['Q','W','E','R','T','Y','U','I','O','P','@','[',']'],
  ['CTRL','A','S','D','F','G','H','J','K','L',';','RETURN','LINE_FEED'],
  ['SHIFT','Z','X','C','V','B','N','M',',','.','/','\\','^','_','REPT','BREAK'],
  ['SPACE'],
];
export function keyRows() { return ROWS.map((row) => [...row]); }

const FIXED = {
  Space: 'SPACE', Enter: 'RETURN', Escape: 'BREAK', Delete: 'RUB_OUT',
  F6: 'LINE_FEED', F7: 'HERE_IS', F8: 'REPT',
  ShiftLeft: 'SHIFT', ShiftRight: 'SHIFT', ControlLeft: 'CTRL', ControlRight: 'CTRL',
};
// Punctuation ids taken from the unshifted physical code, never from the shifted key.
const PUNCT_BY_CODE = {
  Semicolon: ';', Comma: ',', Period: '.', Slash: '/', Minus: '-',
  BracketLeft: '[', Backslash: '\\', BracketRight: ']',
};

// Digit/letter/FIXED codes win over event.key: Shift+6 ('^') is digit 6,
// not '^'. For punctuation codes and unrecognised codes, a recognised
// punctuation event.key (e.g. Semicolon with ':') wins; otherwise the
// unshifted physical code mapping is used (e.g. Semicolon with '+' -> ';').
const PUNCT_IDS = new Set([';', ',', '.', '/', '-', '[', '\\', ']', ':', '@', '^', '_']);
export function keyForEvent(event) {
  if (!event || typeof event.code !== 'string') return null;
  const { code, key } = event;
  if (Object.hasOwn(FIXED, code)) return FIXED[code];
  if (Object.hasOwn(PUNCT_BY_CODE, code)) {
    return typeof key === 'string' && key.length === 1 && PUNCT_IDS.has(key) ? key : PUNCT_BY_CODE[code];
  }
  if (/^Digit[0-9]$/.test(code)) return code.slice(5);
  if (/^Key[A-Z]$/.test(code)) return code.slice(3);
  if (typeof key === 'string' && key.length === 1 && PUNCT_IDS.has(key)) return key;
  return null;
}

// Pure owner bookkeeping for coalesced key holds. An owner is recorded
// only when the underlying press succeeds (or the key is already held by
// another owner), so a rejected press leaves no dangling owner and a
// release only releases the core key once its last owner goes away.
export function createKeyOwners({ pressKey, releaseKey }) {
  const byOwner = new Map();
  const press = (ownerKey, id) => {
    if (byOwner.has(ownerKey)) return null;
    if ([...byOwner.values()].includes(id)) { byOwner.set(ownerKey, id); return 'coalesced'; }
    if (!pressKey(id)) return null;
    byOwner.set(ownerKey, id);
    return 'first';
  };
  const release = (ownerKey) => {
    if (!byOwner.has(ownerKey)) return null;
    const id = byOwner.get(ownerKey);
    byOwner.delete(ownerKey);
    if (![...byOwner.values()].includes(id)) { releaseKey(id); return id; }
    return null;
  };
  const clear = () => {
    const ids = [...new Set(byOwner.values())];
    byOwner.clear();
    for (const id of ids) releaseKey(id);
  };
  return { press, release, clear, has: (ownerKey) => byOwner.has(ownerKey), size: () => byOwner.size };
}

const MODIFIER_FLAG = { SHIFT: 'shift', CTRL: 'ctrl', REPT: 'rept' };

export function keyState(id, snapshot) {
  const snap = snapshot ?? {};
  const down = snap.latchedKey === id || (MODIFIER_FLAG[id] !== undefined && Boolean(snap.modifiers?.[MODIFIER_FLAG[id]]));
  return { down, disabled: snap.switchMode === 'off' };
}

// Sound controls (D14-D16): pure view helpers for the toggles and volume slider.
// No DOM and no clock; the page reads control values and hands them in.
export const AUDIO_CONTROLS = Object.freeze({
  keysSound: { id: 'tty-keys-sound', label: 'Clicky keys', defaultChecked: true },
  printerSound: { id: 'tty-printer-sound', label: 'Printer sounds', defaultChecked: true },
  volume: { id: 'tty-volume', label: 'Master volume', min: 0, max: 100, default: 70 },
});

export function audioState({ unlocked, keysSoundChecked, printerSoundChecked, volume }, snapshot) {
  const snap = snapshot ?? {};
  const clamped = Math.min(100, Math.max(0, Math.round(Number.isFinite(volume) ? volume : AUDIO_CONTROLS.volume.default)));
  return {
    unlocked: Boolean(unlocked),
    keysSound: Boolean(keysSoundChecked),
    printerSound: Boolean(printerSoundChecked),
    volume: clamped,
    switchMode: snap.switchMode ?? 'local',
    disabled: snap.switchMode === 'off',
  };
}
