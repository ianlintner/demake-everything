// Character set of the teleprinter (D4). Figures are cited in SOURCES.md.
// The device prints 7-bit ASCII codes 32..95 only: no lower case, no ` { | } ~.

export const BEL = 0x07;
export const LF = 0x0a;
export const CR = 0x0d;
export const SPACE = 0x20;
export const DC1 = 0x11; // reader start
export const DC2 = 0x12; // punch on
export const DC3 = 0x13; // reader stop
export const DC4 = 0x14; // punch off

export const FIRST_PRINTABLE = 0x20;
export const LAST_PRINTABLE = 0x5f;

// Fold a received code onto the printable upper-case set: codes 96..126 print as the glyph 32 below
// (a..z as A..Z, ` as @, { | } ~ as [ \ ] ^). Every other code is returned unchanged.
export function foldCode(code) {
  return code >= 0x60 && code <= 0x7e ? code - 0x20 : code;
}

export function isPrintable(code) {
  return code >= FIRST_PRINTABLE && code <= LAST_PRINTABLE;
}
