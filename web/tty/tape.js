// The built-in demo tape (D19): original text written for this repo, upper case, no line over 72
// columns. tests/fixtures/tty/demo-tape.in is the golden copy and a test holds the two equal.
// The first line is struck twice (carriage return, then underscores) to underline the title.

export const DEMO_TAPE = [
  'TELEPRINTER ROOM DEMO TAPE\r__________________________\r\n',
  '\r\n',
  'THIS TEXT COMES FROM THE ROOM ITSELF; NOTHING IS CONNECTED.\r\n',
  'AT 1X THE HEAD STRIKES TEN CHARACTERS EVERY SECOND.\r\n',
  'TYPE ON THE KEYS WHENEVER YOU LIKE; THE PAPER KEEPS ALL OF IT.\r\n',
  'THIS LINE RUNS ON TO THE RIGHT MARGIN AND FILLS EVERY ONE OF 72 COLUMNS.\r\n',
  '\r\n',
  'END OF TAPE.\r\n',
].join('');

// The tape cut into lines (each keeps its CR LF), for the station to feed one at a time.
export const DEMO_TAPE_LINES = Object.freeze(DEMO_TAPE.match(/[^\n]*\n/g));
