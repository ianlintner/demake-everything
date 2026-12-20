// Five original sample decks for the punch-card batch room. Every statement
// sits in columns 7-72 and every card carries an eight-digit sequence field in
// columns 73-80. DOM-free and clockless: these are plain card images.

const CARD_TEXT = 72;

function card(text, label = '') {
  if (label !== '' && !/^\d{1,5}$/.test(label)) throw new Error(`bad sample label ${label}`);
  const line = `${label.padStart(5, ' ')} ${text}`;
  if (line.length > CARD_TEXT) throw new Error(`sample line exceeds ${CARD_TEXT} columns: ${line}`);
  return line.padEnd(CARD_TEXT, ' ');
}

function continued(text) {
  const line = `     1${text}`;
  if (line.length > CARD_TEXT) throw new Error(`sample line exceeds ${CARD_TEXT} columns: ${line}`);
  return line.padEnd(CARD_TEXT, ' ');
}

function raw(text) {
  if (text.length > CARD_TEXT) throw new Error(`sample line exceeds ${CARD_TEXT} columns: ${text}`);
  return text.padEnd(CARD_TEXT, ' ');
}

function deck(lines) {
  return lines.map((line, index) => `${line}${String(index + 1).padStart(8, '0')}`).join('\n') + '\n';
}

const HELLO = deck([
  card('PROGRAM HELLO'),
  card('I=6*7'),
  card('X=22./7.'),
  card('WRITE(6,100) I,X'),
  card("FORMAT('1FORTRAN IV BATCH SYSTEM',/,", '100'),
  continued("' BUILT FROM PUNCHED CARDS',/,"),
  continued("' 6 TIMES 7 IS',I4,/,"),
  continued("' 22 DIVIDED BY 7 IS',F5.2)"),
  card('WRITE(6,101) I,X'),
  card("FORMAT('1ANSWERS: ',I4,' AND ',F5.2)", '101'),
  card('END'),
]);

const FIBONACCI = deck([
  card('PROGRAM FIBONACCI'),
  card('INTEGER A,B,C'),
  card('A=0'),
  card('B=1'),
  card('WRITE(6,100)'),
  card("FORMAT('1FIBONACCI NUMBERS')", '100'),
  card('WRITE(6,101)'),
  card("FORMAT(' TERM   VALUE')", '101'),
  card('DO 10 I=1,20'),
  card('C=A+B'),
  card('WRITE(6,102) I,A'),
  card('A=B'),
  card('B=C'),
  card('CONTINUE', '10'),
  card("FORMAT(' ',I3,I8)", '102'),
  card('END'),
]);

const FIZZBUZZ = deck([
  card('PROGRAM FIZZBUZZ'),
  card('WRITE(6,104)'),
  card("FORMAT('1FIZZBUZZ BY MOD')", '104'),
  card('DO 10 I=1,30'),
  card('IF (MOD(I,15).EQ.0) GOTO 5'),
  card('IF (MOD(I,3).EQ.0) GOTO 6'),
  card('IF (MOD(I,5).EQ.0) GOTO 7'),
  card('WRITE(6,100) I'),
  card('GOTO 10'),
  card("WRITE(6,101) I", '5'),
  card('GOTO 10'),
  card("WRITE(6,102) I", '6'),
  card('GOTO 10'),
  card("WRITE(6,103) I", '7'),
  card('CONTINUE', '10'),
  card("FORMAT(' ',I3)", '100'),
  card("FORMAT(' ',I3,' FIZZBUZZ')", '101'),
  card("FORMAT(' ',I3,' FIZZ')", '102'),
  card("FORMAT(' ',I3,' BUZZ')", '103'),
  card('END'),
]);

const TEMPCONV = deck([
  card('PROGRAM TEMPCONV'),
  card('WRITE(6,100)'),
  card("FORMAT('1FAHRENHEIT TO CELSIUS',/,", '100'),
  continued("'   F      C')"),
  card('DO 10 F=0.,100.,10.'),
  card('C=(F-32.)*5./9.'),
  card('WRITE(6,102) F,C'),
  card('CONTINUE', '10'),
  card("FORMAT(' ',F5.0,2X,F8.2)", '102'),
  card('END'),
]);

const PAYROLL = deck([
  card('//JOB PAYROLL'),
  card('//EXEC FORTRAN'),
  card('PROGRAM PAYROLL'),
  card('INTEGER HOURS,EMP'),
  card('TOTAL=0.'),
  card('N=0'),
  card('WRITE(6,100)'),
  card("FORMAT('1EMPLOYEE PAYROLL REPORT')", '100'),
  card('WRITE(6,101)'),
  card("FORMAT(' ID   HOURS   RATE      PAY')", '101'),
  card('READ(5,200,END=99) EMP,HOURS,RATE', '1'),
  card('PAY=HOURS*RATE'),
  card('WRITE(6,201) EMP,HOURS,RATE,PAY'),
  card('TOTAL=TOTAL+PAY'),
  card('N=N+1'),
  card('GOTO 1'),
  card('CONTINUE', '99'),
  card("FORMAT(I4,I6,F7.2,F9.2)", '200'),
  card("FORMAT(' ',I4,I6,F7.2,F9.2)", '201'),
  card('WRITE(6,102) N'),
  card("FORMAT('0TOTAL EMPLOYEES',I4)", '102'),
  card('WRITE(6,103) TOTAL'),
  card("FORMAT(' TOTAL PAY',F12.2)", '103'),
  card('STOP'),
  card('END'),
  card('$DATA'),
  raw('1001    40   12.50'),
  raw('1002    35   15.00'),
  raw('1003    20   9.75'),
  card('/*'),
]);

export const SAMPLES = Object.freeze([
  { id: 'HELLO', name: 'HELLO', title: 'Greeting and arithmetic', text: HELLO, dataCards: [] },
  { id: 'FIBONACCI', name: 'FIBONACCI', title: 'First twenty Fibonacci numbers', text: FIBONACCI, dataCards: [] },
  { id: 'FIZZBUZZ', name: 'FIZZBUZZ', title: 'FizzBuzz by MOD', text: FIZZBUZZ, dataCards: [] },
  { id: 'TEMPCONV', name: 'TEMPCONV', title: 'Fahrenheit to Celsius table', text: TEMPCONV, dataCards: [] },
  { id: 'PAYROLL', name: 'PAYROLL', title: 'Batch payroll report', text: PAYROLL,
    dataCards: ['1001    40   12.50', '1002    35   15.00', '1003    20   9.75'] },
]);

/** Return the deck text for a sample by object or id. */
export function sampleDeckText(sample) {
  const found = typeof sample === 'string' ? SAMPLES.find((s) => s.id === sample) : sample;
  if (!found) throw new Error(`unknown sample: ${sample}`);
  return found.text;
}
