// Batch job preparation shared by runJob (one shot) and the step debugger. DOM-free and clockless.
// Job framing follows the simple card-deck convention documented in SOURCES.md:
// //JOB / //EXEC at the head, $DATA or //SYSIN DD * before data cards, /* at the end.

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
  const framing = [];
  let inData = false;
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

const errorRecord = (message) => ({ control: ' ', text: `ERROR: ${message}` });

/** Compile and create a resumable execution, with the printout framing shared by both drivers. */
export function prepareJob(text, options = {}) {
  const opts = options && typeof options === 'object' ? options : {};
  const split = splitDeck(text);
  const built = compile(split.program);
  const header = [
    { control: '1', text: `JOB ${split.jobName || 'UNNAMED'}  FORTRAN IV BATCH` },
    { control: ' ', text: `CARDS READ: ${split.cardsRead}` },
  ];
  const formatDiagnostics = (list) => list.map((d) =>
    `CARD ${d.cardNumber} COL ${d.column}: ${d.message}`);

  function failure(messages, diagnostics) {
    const errorRecords = [...header, ...messages.map(errorRecord), { control: ' ', text: 'RC=0008' }];
    return {
      result: {
        status: 'error', returnCode: 8, diagnostics: diagnostics ?? built.diagnostics,
        cardsRead: split.cardsRead, linesPrinted: 0,
        records: errorRecords, ...resolveRecords(errorRecords, opts),
      },
    };
  }

  function start() {
    if (split.program.length === 0) {
      return failure(['no program cards in submitted deck'], [{
        severity: 'error', cardIndex: -1, cardNumber: 0, column: 0,
        message: 'no program cards in submitted deck',
      }]);
    }
    if (!built.ok) return failure(formatDiagnostics(built.diagnostics));
    return { exec: createExecution(built.program, { dataCards: split.data, ...opts }) };
  }

  // Assemble the final report from an execution snapshot (shared by run and step drivers).
  function finish(execResult) {
    const errors = execResult.status === 'error'
      ? formatDiagnostics(execResult.diagnostics ?? []) : [];
    const failed = execResult.status === 'error' || errors.length > 0;
    const records = [
      ...header,
      ...execResult.lines.map((l) => ({ control: l.control, text: l.text, cardNumber: l.cardNumber })),
      ...errors.map(errorRecord),
      { control: failed ? ' ' : '0', text: `RC=${failed ? '0008' : '0000'}` },
      { control: ' ', text: `LINES PRINTED: ${execResult.lines.length}` },
    ];
    return {
      status: failed ? 'error' : 'done',
      returnCode: failed ? 8 : 0,
      diagnostics: execResult.diagnostics ?? [],
      cardsRead: split.cardsRead,
      linesPrinted: execResult.lines.length,
      variables: execResult.variables,
      records, ...resolveRecords(records, opts),
    };
  }

  return { split, built, header, start, finish };
}

/** Run a submitted deck: compile, execute, and resolve the fanfold printout. */
export function runJob(text, options = {}) {
  const job = prepareJob(text, options);
  const started = job.start();
  if (started.result) return started.result;
  return job.finish(started.exec.run());
}
