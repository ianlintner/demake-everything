// Golden and behavioural tests for the clean-room FORTRAN IV core.
import test from 'node:test';
import assert from 'node:assert/strict';
import { compile, createExecution, tokenizeFixedForm, resolveCarriageControl } from '../../../web/punch/fortran.js';

const card = (line) => line.padEnd(80, ' ');
const punch = (body, sequence = '', label = '', cont = ' ') =>
  `${label.padEnd(5, ' ')}${cont}${body}`.padEnd(72, ' ') + sequence.padStart(8, '0');
const program = (...lines) => compile(lines.map(card));

function run(source, options = {}) {
  const built = compile(source);
  assert.equal(built.ok, true, JSON.stringify(built.diagnostics));
  return createExecution(built.program, options).run();
}

test('fixed-form columns: comments, blank cards, sequence field and continuation', () => {
  const lines = [
    'C' + ' THIS IS A COMMENT'.padEnd(71, ' ') + '00000100',
    punch('A=1', '00000200'),
    '*' + ' ANOTHER COMMENT'.padEnd(71, ' ') + '00000300',
    punch('', '00000400'),
    punch('B=A+', '00000500'),
    punch('2', '00000600', '', '1'),
  ];
  const parsed = tokenizeFixedForm(lines);
  assert.deepEqual(parsed.records.map((r) => r.kind), ['comment', 'statement', 'comment', 'blank', 'statement', 'continuation']);
  assert.equal(parsed.records[3].sequence, '00000400');
  assert.equal(parsed.records[1].statement, 'A=1');
  assert.equal(parsed.records[5].continuation, true);
  assert.equal(parsed.statements[1].statementSource[0].index, 4);
  const built = compile(lines);
  assert.equal(built.ok, true, JSON.stringify(built.diagnostics));
  const result = createExecution(built.program).run();
  assert.equal(result.status, 'done');
  assert.equal(result.variables.B, 3);
});

test('statement labels are 1..99999 from columns 1-5', () => {
  const built = program('    10CONTINUE', '      END');
  assert.equal(built.ok, true);
  const bad = program('ABCDE CONTINUE', '      END');
  assert.equal(bad.ok, false);
  assert.ok(bad.diagnostics.some((d) => /label/i.test(d.message)));
});

test('implicit I-N integer, A-H/O-Z real; explicit declarations win', () => {
  const out = run([
    '      PROGRAM T',
    '      I=7',
    '      X=2.5',
    '      INTEGER N',
    '      REAL K',
    '      LOGICAL L',
    '      N=I+1',
    '      K=2.5',
    '      L=.TRUE.',
    '      WRITE(6,100) I,X,N,K,L',
    '  100 FORMAT(1X,I3,1X,F4.2,1X,I3,1X,F4.2,1X,L1)',
    '      END',
  ]);
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.equal(out.variables.I, 7);
  assert.equal(out.variables.X, 2.5);
  assert.equal(out.variables.N, 8);
  assert.equal(out.variables.K, 2.5);
  assert.equal(out.variables.L, true);
});

test('arrays: 1D/2D, 1-based indexing and bounds diagnostics', () => {
  const good = run([
    '      DIMENSION A(3),B(2,2)',
    '      A(1)=4',
    '      A(3)=A(1)*2',
    '      B(2,1)=9',
    '      WRITE(6,100) A(3),B(2,1)',
    '  100 FORMAT(1X,I3,1X,I3)',
    '      END',
  ]);
  assert.equal(good.status, 'done', JSON.stringify(good.diagnostics));
  assert.equal(good.variables['A(3)'], 8);
  const bad = run(['      DIMENSION A(2)', '      A(3)=1', '      END']);
  assert.equal(bad.status, 'error');
  assert.ok(bad.diagnostics.some((d) => /bound/i.test(d.message)));
});

test('expressions: precedence, integer division, mixed mode, intrinsics, parentheses', () => {
  const out = run([
    '      I=7/2',
    '      X=7./2',
    '      Y=(2+3)*4**2-1',
    '      A=MOD(17,5)',
    '      B=IABS(-9)',
    '      C=SQRT(16.0)',
    '      D=FLOAT(3)',
    '      E=IFIX(3.9)',
    '      F=INT(-3.9)',
    '      G=MIN0(8,3,5)',
    '      H=MAX0(8,3,5)',
    '      Q=ABS(-2.25)',
    '      K=-2**2',
    '      END',
  ]);
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.equal(out.variables.I, 3);
  assert.equal(out.variables.X, 3.5);
  assert.equal(out.variables.Y, 79);
  assert.equal(out.variables.A, 2);
  assert.equal(out.variables.B, 9);
  assert.equal(out.variables.C, 4);
  assert.equal(out.variables.D, 3);
  assert.equal(out.variables.E, 3);
  assert.equal(out.variables.F, -3);
  assert.equal(out.variables.G, 3);
  assert.equal(out.variables.H, 8);
  assert.equal(out.variables.Q, 2.25);
  assert.equal(out.variables.K, -4);
});

test('transcendental intrinsics are deterministic and clockless', () => {
  const out = run([
    '      A=SIN(0.0)',
    '      B=COS(0.0)',
    '      C=EXP(0.0)',
    '      D=LOG(1.0)',
    '      END',
  ]);
  assert.equal(out.status, 'done');
  assert.equal(out.variables.A, 0);
  assert.equal(out.variables.B, 1);
  assert.equal(out.variables.C, 1);
  assert.equal(out.variables.D, 0);
});

test('nested DO loops with step, arithmetic IF and GOTO', () => {
  const out = run([
    '      S=0',
    '      DO 20 I=1,4,2',
    '        DO 10 J=1,3',
    '   10     S=S+I*J',
    '   20 CONTINUE',
    '      IF(S-24) 30,40,50',
    '   30 S=-1',
    '      GOTO 60',
    '   40 S=-2',
    '      GOTO 60',
    '   50 S=99',
    '   60 CONTINUE',
    '      END',
  ]);
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.equal(out.variables.S, -2);
});

test('logical IF, relational and logical operators, STOP', () => {
  const out = run([
    '      L=.TRUE.',
    '      IF (.NOT.L) GOTO 5',
    '      X=1',
    '    5 IF (X.EQ.1 .AND. .TRUE.) X=2',
    '      IF (X.GE.2 .OR. .FALSE.) X=3',
    '      IF (2.LE.1) X=4',
    '      IF (2.NE.1 .AND. 3.GT.2) X=5',
    '      STOP',
    '      X=99',
    '      END',
  ]);
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.equal(out.variables.X, 5);
});

test('FORMAT descriptors: Hollerith, quoted, I/F/E/A/X, repeat, slash', () => {
  const out = run([
    '      A=12.5',
    '      I=7',
    '      WRITE(6,100) I,A',
    '  100 FORMAT(2X,3HVAL,I3,1X,F5.2,/,\'1END\',E10.3)',
    '      WRITE(6,200) \'HI\'',
    '  200 FORMAT(A2/A3)',
    '      END',
  ]);
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  const text = out.lines.map((l) => l.text).join('\n');
  assert.match(text, /VAL\s+7 12\.50/);
  assert.match(text, /END/);
});

test('READ from trailing data cards with $DATA-style lists', () => {
  const out = run([
    '      READ(5,100) I,X',
    '  100 FORMAT(I3,F5.2)',
    '      WRITE(6,200) I,X',
    '  200 FORMAT(1X,I3,1X,F5.2)',
    '      END',
  ], { dataCards: [' 12 3.50'] });
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.equal(out.variables.I, 12);
  assert.equal(out.variables.X, 3.5);
  const eof = run([
    '      READ(5,100) I',
    '  100 FORMAT(I3)',
    '      END',
  ], { dataCards: [] });
  assert.equal(eof.status, 'error');
  assert.ok(eof.diagnostics.some((d) => /end|eof|data/i.test(d.message)));
});

test('ASA carriage control: space, zero, one, plus', () => {
  const out = run([
    '      WRITE(6,100)',
    '  100 FORMAT(\' A\')',
    '      WRITE(6,101)',
    '  101 FORMAT(\'0B\')',
    '      WRITE(6,102)',
    '  102 FORMAT(\'1C\')',
    '      WRITE(6,103)',
    '  103 FORMAT(\'+D\')',
    '      END',
  ]);
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.deepEqual(out.lines.map((l) => l.text), ['A', 'B', 'C', 'D']);
  assert.deepEqual(out.lines.map((l) => l.control), [' ', '0', '1', '+']);
  const resolved = resolveCarriageControl(out.lines);
  assert.ok(resolved.pages.length >= 2);
  assert.equal(resolved.lines[1].row, 3); // '0' double-spaces
  assert.equal(resolved.lines[3].overprint, true);
  assert.match(resolved.text, /A\n\nB/);
  assert.match(resolved.text, /D/);
});

test('lines are clipped at the configured printable width', () => {
  const out = run([
    '      WRITE(6,100)',
    '  100 FORMAT(60HXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX',
    '     1XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX)',
    '      END',
  ], { columns: 20 });
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.equal(out.lines[0].text.length, 20);
});

test('step cap aborts an infinite GOTO loop cleanly', () => {
  const out = run(['    1 GOTO 1', '      END'], { maxSteps: 50 });
  assert.equal(out.status, 'error');
  assert.ok(out.diagnostics.some((d) => /step/i.test(d.message)));
  assert.ok(out.steps <= 51);
});

test('output cap aborts a runaway writer cleanly', () => {
  const out = run([
    '    1 WRITE(6,100)',
    '  100 FORMAT(\' X\')',
    '      GOTO 1',
    '      END',
  ], { maxOutputLines: 5 });
  assert.equal(out.status, 'error');
  assert.ok(out.diagnostics.some((d) => /output/i.test(d.message)));
});

test('syntax errors report card index, number, column and no stack trace', () => {
  const built = program('      X = (', '      END');
  assert.equal(built.ok, false);
  assert.ok(built.diagnostics.length > 0);
  const d = built.diagnostics[0];
  assert.equal(d.severity, 'error');
  assert.equal(d.cardIndex, 0);
  assert.equal(d.cardNumber, 1);
  assert.ok(d.column >= 1 && d.column <= 72);
  assert.ok(!/at Object|node:|\n\s+at /.test(d.message));
});

test('READ repeat descriptors fill one variable per repeat (sibling of WRITE repeats)', () => {
  const out = run([
    '      READ(5,100) A,B,C',
    '  100 FORMAT(3I3)',
    '      END',
  ], { dataCards: [' 12 34 56'] });
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.equal(out.variables.A, 12);
  assert.equal(out.variables.B, 34);
  assert.equal(out.variables.C, 56);
  // A literal/X prefix and nested repeated groups must keep the same cursor.
  const grouped = run([
    '      READ(5,101) I,J',
    '  101 FORMAT(2X,2(I3))',
    '      END',
  ], { dataCards: ['XX 12 34'] });
  assert.equal(grouped.status, 'done', JSON.stringify(grouped.diagnostics));
  assert.equal(grouped.variables.I, 12);
  assert.equal(grouped.variables.J, 34);
});

test('READ EOF through END= jumps to the labelled statement', () => {
  const out = run([
    '      M=1',
    '      READ(5,100,END=9) I',
    '  100 FORMAT(I3)',
    '      M=2',
    '    9 CONTINUE',
    '      END',
  ], { dataCards: [] });
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.equal(out.variables.M, 1);
});

test('a continuation card as the first input card is a diagnostic', () => {
  const built = program('     1NOT A STATEMENT', '      END');
  assert.equal(built.ok, false);
  assert.ok(built.diagnostics.some((d) => /continuation/i.test(d.message)));
});

test('leading slash in FORMAT produces a blank record before the text', () => {
  const out = run([
    '      WRITE(6,100)',
    "  100 FORMAT(/,' HI')",
    '      END',
  ]);
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.deepEqual(out.lines.map((l) => l.text), ['', 'HI']);
});

test('stepping debugger: step() sequence matches run()', () => {
  const src = [
    '      S=0',
    '      DO 10 I=1,3',
    '   10 S=S+I',
    '      WRITE(6,100) S',
    '  100 FORMAT(1X,I3)',
    '      END',
  ];
  const built = compile(src.map(card));
  assert.equal(built.ok, true);
  const batched = createExecution(built.program).run();
  const exec = createExecution(built.program);
  let state = exec.step();
  let guard = 0;
  while (state.status === 'running' && guard < 10000) { state = exec.step(); guard += 1; }
  assert.equal(state.status, 'done');
  assert.equal(state.steps, batched.steps);
  assert.deepEqual(state.lines, batched.lines);
  assert.equal(state.variables.S, batched.variables.S);
});

test('unsupported statement is a diagnostic, not a thrown exception', () => {
  const built = program('      EXEC SQL SELECT 1', '      END');
  assert.equal(built.ok, false);
  assert.ok(built.diagnostics.some((d) => /unsupported|unrecogni/i.test(d.message)));
});

// --- review-findings regressions (review #26 at 0c99404) --------------------

test('oversized FORMAT repeats and widths are rejected without allocating', () => {
  for (const spec of [
    "  100 FORMAT(10000000('AB'))",
    '  100 FORMAT(1000(1000X))',
    '  100 FORMAT(99999999X)',
    '  100 FORMAT(100000000I9)',
  ]) {
    const built = program('      WRITE(6,100)', card(spec), '      END');
    assert.equal(built.ok, false, spec);
    assert.ok(built.diagnostics.some((d) => /repeat|width|too large|limit|expansion|exceeds/i.test(d.message)), spec);
  }
  // Hollerith counts are bounded too: both the FORMAT descriptor and a
  // literal used as a WRITE item must be checked before building strings.
  const hollerith = program('  100 FORMAT(99999999HX)', '      END');
  assert.equal(hollerith.ok, false);
  const decimals = program('  100 FORMAT(F8.999999999)', '      END');
  assert.equal(decimals.ok, false);
  const nested = program('  100 FORMAT(' + '2('.repeat(40) + 'I3' + ')'.repeat(40) + ')', '      END');
  assert.equal(nested.ok, false);
  // A caller-supplied print width is capped before any string is built.
  const wide = resolveCarriageControl([{ control: ' ', text: 'A' }], { columns: 1e9 });
  assert.ok(wide.lines[0].text.length < 10000);
  const literal = program('      WRITE(6,100)', "  100 FORMAT(' OK')", '      END');
  assert.equal(literal.ok, true);
});

test('declared REAL arrays keep fractional values; INTEGER arrays truncate', () => {
  const out = run([
    '      REAL A(2)',
    '      INTEGER B(2)',
    '      DIMENSION B(2)',
    '      A(1)=2.75',
    '      B(1)=2.75',
    '      C(1)=2.75',
    '      DIMENSION C(2)',
    '      WRITE(6,100) A(1),B(1),C(1)',
    '  100 FORMAT(1X,F5.2,1X,F5.2,1X,F5.2)',
    '      END',
  ]);
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.equal(out.variables['A(1)'], 2.75);
  assert.equal(out.variables['B(1)'], 2);
  // C is implicitly REAL (A-H/O-Z rule), even though DIMENSION precedes use.
  assert.equal(out.variables['C(1)'], 2.75);
  assert.deepEqual(out.lines.map((l) => l.text), [' 2.75  2.00  2.75']);
});

test('READ fills array targets for A and numeric descriptors, with a diagnostic on failure', () => {
  const out = run([
    '      DIMENSION A(2),N(2)',
    '      READ(5,100) A(2),N(2)',
    '      WRITE(6,101) A(2),N(2)',
    '  100 FORMAT(A3,I3)',
    '  101 FORMAT(1X,A3,1X,I3)',
    '      END',
  ], { dataCards: ['ABC 42'] });
  assert.equal(out.status, 'done', JSON.stringify(out.diagnostics));
  assert.equal(out.variables['A(2)'], 'ABC');
  assert.equal(out.variables['N(2)'], 42);
});

test('runtime diagnostics identify the offending statement and keep source columns', () => {
  const src = [
    '      I=1',
    '      J=2',
    '      I=I/0',
    '      END',
  ];
  const built = compile(src.map(card));
  const out = createExecution(built.program).run();
  assert.equal(out.status, 'error');
  assert.deepEqual(out.diagnostics.map((d) => [d.cardNumber, d.column]), [[3, 7]]);

  const eof = run([
    '      READ(5,100) N',
    '      I=1',
    '      J=2',
    '      END',
    '  100 FORMAT(I3)',
  ], { dataCards: [] });
  assert.equal(eof.status, 'error');
  assert.equal(eof.diagnostics[0].cardNumber, 1, JSON.stringify(eof.diagnostics));
});

test('step limit reports the last executed card, not a stale END card', () => {
  const built = program('    1 CONTINUE', '      GOTO 1', '      END');
  const out = createExecution(built.program, { maxSteps: 12 }).run();
  assert.equal(out.status, 'error');
  assert.ok(out.diagnostics.some((d) => /step limit/i.test(d.message)));
  assert.ok(out.diagnostics.some((d) => d.cardNumber === 2), JSON.stringify(out.diagnostics));
});
