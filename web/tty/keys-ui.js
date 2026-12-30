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

const PUNCT_IDS = new Set([';', ',', '.', '/', '-', '[', '\\', ']', ':', '@', '^', '_']);
export function keyForEvent(event) {
  if (!event || typeof event.code !== 'string') return null;
  const { code, key } = event;
  // A recognized punctuation value wins over the physical code, so shifted
  // layouts (e.g. Semicolon with key ':') resolve to the printed glyph.
  if (typeof key === 'string' && key.length === 1 && PUNCT_IDS.has(key)) return key;
  if (/^Digit[0-9]$/.test(code)) return code.slice(5);
  if (/^Key[A-Z]$/.test(code)) return code.slice(3);
  if (Object.hasOwn(FIXED, code)) return FIXED[code];
  if (Object.hasOwn(PUNCT_BY_CODE, code)) return PUNCT_BY_CODE[code];
  return null;
}

const MODIFIER_FLAG = { SHIFT: 'shift', CTRL: 'ctrl', REPT: 'rept' };

export function keyState(id, snapshot) {
  const snap = snapshot ?? {};
  const down = snap.latchedKey === id || (MODIFIER_FLAG[id] !== undefined && Boolean(snap.modifiers?.[MODIFIER_FLAG[id]]));
  return { down, disabled: snap.switchMode === 'off' };
}
