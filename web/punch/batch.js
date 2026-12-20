// Batch job splitting and fanfold printout assembly. DOM-free and clockless.
// Job framing follows the simple card-deck convention documented in SOURCES.md:
// //JOB / //EXEC at the head, $DATA or //SYSIN DD * before data cards, /* at
// the end. None of the framing cards is a FORTRAN statement.

import { compile, createExecution, resolveCarriageControl as resolveRecords } from './fortran.js';

export { resolveCarriageControl } from './fortran.js';

const CARD_WIDTH = 80;

/** Split submitted text into program cards, data cards and job framing. */
export function splitDeck(text) {
  if (typeof text !== 'string') throw new TypeError('splitDeck expects a string');
  const lines = text.replace(/\r\n/g, '\n').split('\n').map((line) => line.slice(0, CARD_WIDTH));
  const program = [];
  const data = [];
  let jobName = '';
  let execName = '';
  let inData = false;
  const framing = [];
  for (const line of lines) {
    const upper = line.slice(0, 72).trim().toUpperCase();
    if (!inData && /^\/\/JOB(\s|$)/.test(upper)) {
      jobName = line.trim().slice(5).trim().split(/\s+/)[0] || 'JOB';
      framing.push(line);
      continue;
    }
    if (!inData && /^\/\/EXEC(\s|$)/.test(upper)) {
      execName = line.trim().slice(6).trim().split(/\s+/)[0] || 'FORTRAN';
      framing.push(line);
      continue;
    }
    if (!inData && (upper === '$DATA' || /^\/\/SYSIN\s+DD\s+\*$/.test(upper))) {
      inData = true;
      framing.push(line);
      continue;
    }
    if (upper === '/*') { framing.push(line); break; }
    if (line.trim() === '') continue;
    (inData ? data : program).push(line);
  }
  return { program, data, jobName, execName, framing, cardsRead: program.length + data.length + framing.filter((f) => f.trim()).length };
}

/** Run a submitted deck: compile, execute, and resolve the fanfold printout. */
export function runJob(text, options = {}) {
  const split = splitDeck(text);
  const built = compile(split.program);
  const header = [
    { control: '1', text: `JOB ${split.jobName || 'UNNAMED'}  FORTRAN IV BATCH` },
    { control: ' ', text: `CARDS READ: ${split.cardsRead}` },
  ];
  const fatal = (messages) => {
    const errorRecords = [...header, ...messages.map((m) => ({ control: ' ', text: `ERROR: ${m}` })),
      { control: ' ', text: 'RC=0008' }];
    const resolved = resolveRecords(errorRecords, options);
    return {
      status: 'error', returnCode: 8, diagnostics: built.diagnostics,
      cardsRead: split.cardsRead, linesPrinted: errorRecords.length,
      records: errorRecords, ...resolved,
    };
  };
  if (!built.ok) {
    return fatal(built.diagnostics.map((d) => `CARD ${d.cardNumber} COL ${d.column}: ${d.message}`));
  }
  const exec = createExecution(built.program, { dataCards: split.data, ...options });
  const result = exec.run();
  const trailerControl = result.status === 'error' ? ' ' : '0';
  const records = [
    ...header,
    ...result.lines.map((l) => ({ control: l.control, text: l.text, cardNumber: l.cardNumber })),
    { control: trailerControl, text: `RC=${result.status === 'error' ? '0008' : '0000'}` },
    { control: ' ', text: `LINES PRINTED: ${result.lines.length}` },
  ];
  const resolved = resolveRecords(records, options);
  return {
    status: result.status === 'error' ? 'error' : 'done',
    returnCode: result.status === 'error' ? 8 : 0,
    diagnostics: result.diagnostics,
    cardsRead: split.cardsRead,
    linesPrinted: result.lines.length,
    variables: result.variables,
    records, ...resolved,
  };
}
