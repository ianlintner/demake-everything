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
  const lines = text.replace(/\r\n/g, '\n').split('\n');
  const program = [];
  const data = [];
  let jobName = '';
  let execName = '';
  let inData = false;
  const framing = [];
  for (const raw of lines) {
    // JCL cards may be longer than 80 columns; FORTRAN/data cards may not.
    const line = raw.slice(0, CARD_WIDTH);
    const upper = raw.slice(0, 72).trim().toUpperCase();
    if (!inData && /^\/\/JOB(\s|$)/.test(upper)) {
      jobName = raw.trim().slice(5).trim().split(/\s+/)[0] || 'JOB';
      framing.push(line);
      continue;
    }
    if (!inData && /^\/\/EXEC(\s|$)/.test(upper)) {
      execName = raw.trim().slice(6).trim().split(/\s+/)[0] || 'FORTRAN';
      framing.push(line);
      continue;
    }
    if (!inData && (upper === '$DATA' || /^\/\/SYSIN\s+DD\s+\*$/.test(upper))) {
      inData = true;
      framing.push(line);
      continue;
    }
    if (upper === '/*') {
      if (inData) { framing.push(line); break; }
      // A stray end-of-input marker before $DATA is just a framing card.
      framing.push(line);
      continue;
    }
    if (line.trim() === '') continue;
    (inData ? data : program).push(line);
  }
  return { program, data, jobName, execName, framing, cardsRead: program.length + data.length + framing.filter((f) => f.trim()).length };
}

/** Run a submitted deck: compile, execute, and resolve the fanfold printout. */
export function runJob(text, options = {}) {
  const opts = options && typeof options === 'object' ? options : {};
  const split = splitDeck(text);
  const built = compile(split.program);
  const header = [
    { control: '1', text: `JOB ${split.jobName || 'UNNAMED'}  FORTRAN IV BATCH` },
    { control: ' ', text: `CARDS READ: ${split.cardsRead}` },
  ];
  const fatal = (messages, diagnostics) => {
    const errorRecords = [...header, ...messages.map((m) => ({ control: ' ', text: `ERROR: ${m}` })),
      { control: ' ', text: 'RC=0008' }];
    const resolved = resolveRecords(errorRecords, opts);
    return {
      status: 'error', returnCode: 8, diagnostics: diagnostics ?? built.diagnostics,
      cardsRead: split.cardsRead, linesPrinted: 0,
      records: errorRecords, ...resolved,
    };
  };
  const formatDiagnostics = (list) => list.map((d) =>
    `CARD ${d.cardNumber} COL ${d.column}: ${d.message}`);
  if (split.program.length === 0) {
    return fatal(['no program cards in submitted deck'], [{
      severity: 'error', cardIndex: -1, cardNumber: 0, column: 0,
      message: 'no program cards in submitted deck',
    }]);
  }
  if (!built.ok) return fatal(formatDiagnostics(built.diagnostics));
  const exec = createExecution(built.program, { dataCards: split.data, ...opts });
  const result = exec.run();
  const errors = result.status === 'error' ? formatDiagnostics(result.diagnostics) : [];
  const failed = result.status === 'error' || errors.length > 0;
  const trailerControl = failed ? ' ' : '0';
  const records = [
    ...header,
    ...result.lines.map((l) => ({ control: l.control, text: l.text, cardNumber: l.cardNumber })),
    ...errors.map((m) => ({ control: ' ', text: `ERROR: ${m}` })),
    { control: trailerControl, text: `RC=${failed ? '0008' : '0000'}` },
    { control: ' ', text: `LINES PRINTED: ${result.lines.length}` },
  ];
  const resolved = resolveRecords(records, opts);
  return {
    status: failed ? 'error' : 'done',
    returnCode: failed ? 8 : 0,
    diagnostics: result.diagnostics,
    cardsRead: split.cardsRead,
    linesPrinted: result.lines.length,
    variables: result.variables,
    records, ...resolved,
  };
}
