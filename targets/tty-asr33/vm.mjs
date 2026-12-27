// The tty-asr33 program host: a small data-only assembler and interpreter in front of the shared
// teleprinter device (web/tty/device.js) and pacer (web/tty/pacing.js). There is no eval, no shell and
// no file access named by a program: an instruction is one of the words below plus printable text.
//
//   node vm.mjs build <src_dir> <out.txt|out.tape>   run src/program.tty on src/input.json, no real time
//   node vm.mjs serve <src_dir> <tape_file>          run live at the device's speed; JSON lines on stdio
//
// This is a program host for a peripheral that has no processor. It is not hardware emulation.
import {
  appendFileSync, closeSync, constants, existsSync, fstatSync, lstatSync, openSync, readSync,
  realpathSync, writeFileSync,
} from 'node:fs';
import { basename, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createTeletype } from '../../web/tty/device.js';
import { createPacer } from '../../web/tty/pacing.js';
import {
  BEL, CR, DC1, DC2, DC3, DC4, LF, foldCode, isPrintable,
} from '../../web/tty/charset.js';

const MAX_SOURCE = 4096;
const MAX_OPS = 64;
const MAX_TEXT = 200;
const MAX_LINE = 40; // one typed line, and one tape record
const MAX_TAPE = 4096;
const MAX_INPUT_JSON = 8192;
const MAX_COMMAND = 1024; // one JSON command line from the QA adapter

// word -> what follows it: printable text, a label, or nothing
const WORDS = new Map([
  ['PRINT', 'text'],    // text, Return, Line Feed
  ['STRIKE', 'text'],   // text, Return only: the next line overstrikes the same row
  ['PRINTREV', 'text'], // text, a space, the register backwards
  ['TAPE', 'text'],     // read one record from the reader into the register; print text and the register
  ['IFTAPE', 'label'],  // jump forward when the reader holds tape
  ['INPUT', null],      // read one typed line into the register
  ['BELL', null],
  ['PUNCH', null],      // punch the register and a Return
  ['HALT', null],
]);

export function assemble(source) {
  if (source.length > MAX_SOURCE) throw new Error(`program is longer than ${MAX_SOURCE} bytes`);
  const ops = [];
  const labels = new Map();
  for (const line of source.split('\n')) {
    if (line === '' || line.startsWith(';')) continue;
    if (line.startsWith(':')) {
      const name = line.slice(1);
      if (!/^[A-Z]{1,16}$/.test(name) || labels.has(name)) throw new Error(`bad or repeated label: ${line}`);
      labels.set(name, ops.length);
      continue;
    }
    const space = line.indexOf(' ');
    const word = space < 0 ? line : line.slice(0, space);
    const arg = space < 0 ? '' : line.slice(space + 1);
    if (!WORDS.has(word)) throw new Error(`unknown instruction: ${word}`);
    const kind = WORDS.get(word);
    if (kind === null && space >= 0) throw new Error(`${word} takes no argument`);
    if (kind !== null && !arg) throw new Error(`${word} needs an argument`);
    if (kind === 'text' && (arg.length > MAX_TEXT || !/^[\x20-\x5f]+$/.test(arg))) {
      throw new Error(`${word}: text must be 1 to ${MAX_TEXT} characters of the device set`);
    }
    ops.push({ word, arg });
    if (ops.length > MAX_OPS) throw new Error(`program has more than ${MAX_OPS} instructions`);
  }
  if (!ops.length) throw new Error('program is empty');
  ops.forEach((op, index) => {
    if (op.word !== 'IFTAPE') return;
    const target = labels.get(op.arg);
    // Forward only, so every program ends.
    if (target === undefined || target <= index) throw new Error(`IFTAPE needs a later label: ${op.arg}`);
    op.target = target;
  });
  return ops;
}

// At most `max` bytes of a regular file that is not a link. Nothing larger is ever held in memory.
function readBounded(path, max) {
  const name = basename(path);
  let fd;
  try {
    fd = openSync(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  } catch (error) {
    throw new Error(`cannot open ${name}: ${error.code}`);
  }
  try {
    if (!fstatSync(fd).isFile()) throw new Error(`${name} is not a regular file`);
    const buffer = Buffer.alloc(max + 1);
    let length = 0;
    let read = 1;
    while (read > 0 && length < buffer.length) {
      read = readSync(fd, buffer, length, buffer.length - length, null);
      length += read;
    }
    if (length > max) throw new Error(`${name} is longer than ${max} bytes`);
    return buffer.subarray(0, length);
  } finally {
    closeSync(fd);
  }
}

// The reader takes the last record punched: the tape ends with its Return.
const readRecord = (bytes) => {
  if (bytes.at(-1) !== CR) return null;
  const record = bytes.subarray(bytes.lastIndexOf(CR, bytes.length - 2) + 1, -1);
  if (record.length < 1 || record.length > MAX_LINE || !record.every(isPrintable)) return null;
  return String.fromCharCode(...record);
};

export function memoryTape() {
  const bytes = [];
  return {
    present: () => bytes.length > 0,
    punch(code) {
      if (bytes.length >= MAX_TAPE) throw new Error('the tape is full');
      bytes.push(code);
    },
    record: () => readRecord(Uint8Array.from(bytes)),
    bytes: () => Uint8Array.from(bytes),
  };
}

function fileTape(path) {
  const bytes = () => (existsSync(path) ? readBounded(path, MAX_TAPE) : new Uint8Array(0));
  return {
    present: () => bytes().length > 0,
    punch(code) {
      if (bytes().length >= MAX_TAPE) throw new Error('the tape is full');
      appendFileSync(path, Uint8Array.of(code));
    },
    record: () => readRecord(bytes()),
    bytes,
  };
}

// One power-on of the host and its teleprinter. Everything but the tape is lost with it.
export function createMachine({ ops, tape, now, observe = () => {} }) {
  let pc = 0;
  let state = 'running'; // running | input | halted
  let register = '';
  let typed = '';
  let entered = false;
  let record = null;
  let then = null; // the second half of an instruction, run once the device has taken the first

  const tty = createTeletype({
    tape: { punch: (code) => tape.punch(code), readerStart: () => { record = tape.record(); } },
  });
  const pacer = createPacer({
    now,
    send: (code, tag) => {
      const events = tty.receive(code);
      if (tag === 'key') {
        if (code === CR) entered = true;
        else if (code !== LF) typed += String.fromCharCode(foldCode(code));
      }
      observe(code, tag, events);
    },
  });
  const out = (codes) => pacer.enqueue(codes, 'program');
  const bytesOf = (text) => [...text].map((c) => c.charCodeAt(0));
  const needRegister = (word) => { if (!register) throw new Error(`${word}: nothing has been read yet`); };

  function execute({ word, arg, target }) {
    if (word === 'PRINT') out([...bytesOf(arg), CR, LF]);
    else if (word === 'STRIKE') out([...bytesOf(arg), CR]);
    else if (word === 'PRINTREV') {
      needRegister(word);
      out([...bytesOf(`${arg} ${[...register].reverse().join('')}`), CR, LF]);
    } else if (word === 'BELL') out([BEL]);
    else if (word === 'PUNCH') {
      needRegister(word);
      out([DC2, ...bytesOf(register), CR, DC4, LF]);
    } else if (word === 'TAPE') {
      record = null;
      out([DC1]);
      then = () => {
        if (record === null) throw new Error('TAPE: the reader has no readable record');
        register = record;
        out([DC3, ...bytesOf(`${arg} ${register}`), CR, LF]);
      };
    } else if (word === 'IFTAPE') { if (tape.present()) pc = target; } else if (word === 'INPUT') state = 'input';
    else state = 'halted';
  }

  function advance() {
    while (pacer.pending() === 0) {
      if (then) {
        const rest = then;
        then = null;
        rest();
      } else if (state === 'input') {
        if (!entered) return;
        register = typed;
        typed = '';
        entered = false;
        state = 'running';
      } else if (state === 'halted') return;
      else if (pc >= ops.length) state = 'halted';
      else execute(ops[pc++]);
    }
  }

  return {
    tty,
    tick() { pacer.tick(); advance(); },
    // Keys of one line, ending in Return. They travel at the device's speed and are echoed.
    type(line) {
      if (state !== 'input' || pacer.pending() || entered) throw new Error('input: the program is not waiting');
      if (!line.endsWith('\r')) throw new Error('input: a line ends with Return');
      const body = line.slice(0, -1);
      if (body.length > MAX_LINE) throw new Error(`input: line is too long (${MAX_LINE} keys)`);
      for (const c of body) {
        if (!isPrintable(foldCode(c.charCodeAt(0)))) throw new Error('input: key is not on this keyboard');
      }
      pacer.enqueue([...bytesOf(body), CR, LF], 'key');
    },
    // 'input' or 'halted' once the device has printed everything; null while busy.
    idle: () => (pacer.pending() === 0 && !entered && state !== 'running' ? state : null),
    nextDelay: () => pacer.nextDelay(),
  };
}

// Run every session on a virtual clock. A new session is a cold reset: only the tape carries over.
export function runBuild(ops, sessions) {
  const tape = memoryTape();
  let transcript = '';
  let time = 0;
  for (const lines of sessions) {
    const waiting = [...lines];
    const machine = createMachine({ ops, tape, now: () => time });
    for (;;) {
      machine.tick();
      const idle = machine.idle();
      if (idle === 'halted') break;
      if (idle === 'input') {
        if (!waiting.length) throw new Error('input: the program asked for more lines than were given');
        machine.type(`${waiting.shift()}\r`);
      }
      time += machine.nextDelay() ?? 0;
    }
    if (waiting.length) throw new Error('input: unused lines after the program halted');
    transcript += machine.tty.transcript();
  }
  return { transcript, tape: tape.bytes() };
}

// O_NOFOLLOW covers only the last name, so the directory is checked too.
function readSource(srcDir, name, max) {
  if (lstatSync(srcDir).isSymbolicLink()) throw new Error('the source directory is a link');
  return readBounded(join(srcDir, name), max);
}

const load = (srcDir) => assemble(readSource(srcDir, 'program.tty', MAX_SOURCE).toString('latin1'));

function build(srcDir, outPath) {
  const input = readSource(srcDir, 'input.json', MAX_INPUT_JSON).toString('utf8');
  const sessions = JSON.parse(input)?.sessions;
  if (!Array.isArray(sessions) || sessions.length > 4
      || !sessions.every((s) => Array.isArray(s) && s.length <= 16 && s.every((l) => typeof l === 'string'))) {
    throw new Error('input.json: sessions must be up to 4 lists of up to 16 lines');
  }
  const result = runBuild(load(srcDir), sessions);
  if (outPath.endsWith('.txt')) writeFileSync(outPath, Buffer.from(result.transcript, 'latin1'));
  else if (outPath.endsWith('.tape')) writeFileSync(outPath, result.tape);
  else throw new Error(`unknown artifact: ${outPath}`);
}

function serve(srcDir, tapePath) {
  const say = (message) => process.stdout.write(`${JSON.stringify(message)}\n`);
  let timer = null;
  let reported = null;
  const stop = (code) => {
    clearTimeout(timer);
    process.exitCode = code;
    process.stdin.destroy();
  };
  const guard = (action) => {
    try {
      action();
    } catch (error) {
      say({ ev: 'error', message: String(error.message) });
      stop(1);
    }
  };
  let machine;
  const run = () => guard(() => {
    clearTimeout(timer);
    machine.tick();
    const idle = machine.idle();
    if (idle && idle !== reported) say({ ev: 'idle', state: idle });
    reported = idle;
    const delay = machine.nextDelay();
    if (delay !== null) timer = setTimeout(run, Math.ceil(delay));
  });
  guard(() => {
    machine = createMachine({
      ops: load(srcDir),
      tape: fileTape(tapePath),
      now: () => performance.now(),
      observe: (code, src, events) => say({ ev: 'char', code, src, events }),
    });
    const obey = (line) => {
      const command = JSON.parse(line);
      if (command?.finish === true) {
        say({ ev: 'paper', text: machine.tty.transcript() });
        stop(0);
      } else if (typeof command?.type === 'string') {
        machine.type(command.type);
        reported = null;
        run();
      } else throw new Error('command: expected finish or type');
    };
    // Split lines here: the length limit applies before a line is held or parsed.
    let pending = '';
    process.stdin.setEncoding('utf8');
    process.stdin.on('data', (chunk) => guard(() => {
      pending += chunk;
      while (!process.stdin.destroyed) {
        const end = pending.indexOf('\n');
        if ((end < 0 ? pending.length : end) > MAX_COMMAND) throw new Error('command line is too long');
        if (end < 0) break;
        const line = pending.slice(0, end);
        pending = pending.slice(end + 1);
        obey(line);
      }
    })).on('end', () => guard(() => {
      if (pending) obey(pending);
      clearTimeout(timer);
    }));
    run();
  });
}

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [mode, srcDir, path] = process.argv.slice(2);
  try {
    if (mode === 'build' && path) build(srcDir, path);
    else if (mode === 'serve' && path) serve(srcDir, path);
    else throw new Error('usage: vm.mjs build|serve <src_dir> <path>');
  } catch (error) {
    process.stderr.write(`ERROR: ${error.message}\n`);
    process.exitCode = 1;
  }
}
