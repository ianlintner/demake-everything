// A clean-room FORTRAN IV (1966) subset: fixed-form reader, compiler and
// interpreter for batch execution on a 132-column line printer. DOM-free and
// clockless: all state is explicit and every limit is caller supplied.
//
// Column conventions (1-based): 1 = C/* comment, 1-5 = label, 6 = continuation,
// 7-72 = statement, 73-80 = sequence/identification (ignored by the compiler).

const LABEL_MAX = 99999;
const STATEMENT_END = 72;

// FORMAT expansion is bounded before any string or array is materialised:
// a single user FORMAT descriptor must never be able to exhaust the browser
// heap. Records are clipped to the printable width on emission as well.
const MAX_FORMAT_REPEAT = 1000;
const MAX_FORMAT_FIELDS = 4096;
const MAX_FIELD_WIDTH = 4096;
const MAX_TOTAL_WIDTH = 16384;

function diag(severity, message, cardIndex, cardNumber, column) {
  return { severity, message, cardIndex, cardNumber, column };
}

/** Read fixed-form cards into statements with source-map provenance. */
export function tokenizeFixedForm(cards) {
  const records = [];
  let pending = null;
  cards.forEach((raw, index) => {
    const line = String(raw ?? '').padEnd(80, ' ').slice(0, 80);
    const seq = line.slice(72, 80);
    const first = line[0];
    const base = { index, cardNumber: index + 1, sequence: seq, line };
    if (first === 'C' || first === 'c' || first === '*') {
      records.push({ ...base, kind: 'comment', text: line.slice(1, STATEMENT_END) });
      return;
    }
    const body = line.slice(6, STATEMENT_END).replace(/\s+$/, '');
    if (body.trim() === '') {
      records.push({ ...base, kind: 'blank', text: '' });
      return;
    }
    const cont = line[5];
    if (cont !== ' ' && cont !== '0') {
      if (!pending) {
        records.push({ ...base, kind: 'invalid', message: 'continuation card has no preceding statement' });
        return;
      }
      pending.statement += body.replace(/\s+$/, '');
      pending.sources.push({ index, cardNumber: index + 1, column: 7 });
      records.push({ ...base, kind: 'continuation', statement: body, continuation: true, sequence: seq });
      return;
    }
    const labelField = line.slice(0, 5).trim();
    let label = null;
    let startCol = 6;
    if (labelField !== '') {
      if (!/^\d{1,5}$/.test(labelField) || Number(labelField) < 1 || Number(labelField) > LABEL_MAX) {
        records.push({ ...base, kind: 'invalid', labelText: labelField, text: body });
        return;
      }
      label = Number(labelField);
      startCol = 6;
    }
    pending = {
      kind: 'statement', index, cardNumber: index + 1, column: startCol,
      label, statement: body.replace(/\s+$/, ''), sequence: seq,
      sources: [{ index, cardNumber: index + 1, column: startCol + 1 }],
      statementSource: [{ index, cardNumber: index + 1, column: startCol + 1 }],
    };
    if (cont !== ' ' && cont !== '0') pending.continuationChar = cont;
    records.push({ ...base, kind: 'statement', statement: body, continuation: false, sequence: seq, label });
  });
  // Rebuild from records to preserve first-card provenance while honouring
  // continuation text: cols 7-72 of a continuation card append to the prior
  // statement, and the sequence field of every card is retained for listings.
  const canonical = [];
  for (const r of records) {
    if (r.kind === 'statement') {
      canonical.push({
        label: r.label ?? null, statement: r.statement, index: r.index,
        cardNumber: r.cardNumber, column: 7, sequence: r.sequence,
        statementSource: [{ index: r.index, cardNumber: r.cardNumber, column: 7 }],
      });
    } else if (r.kind === 'continuation' && canonical.length) {
      const last = canonical[canonical.length - 1];
      last.statement += r.statement.replace(/\s+$/, '');
      last.statementSource.push({ index: r.index, cardNumber: r.cardNumber, column: 7 });
    }
  }
  return { records, statements: canonical };
}

// ---------------------------------------------------------------------------
// Lexer

const OPS = [
  /^\*\*/, /^\.EQ\./i, /^\.NE\./i, /^\.LT\./i, /^\.LE\./i, /^\.GT\./i, /^\.GE\./i,
  /^\.NOT\./i, /^\.AND\./i, /^\.OR\./i, /^\.TRUE\./i, /^\.FALSE\./i,
  /^[<>=]=?/, /^[+\-*/(),]/,
];

function tokenizeExpression(text) {
  const tokens = [];
  let pos = 0;
  while (pos < text.length) {
    const ch = text[pos];
    if (/\s/.test(ch)) { pos += 1; continue; }
    let matched = false;
    for (const pattern of OPS) {
      const m = pattern.exec(text.slice(pos));
      if (m) {
        const value = m[0].toUpperCase();
        const isBool = /^\.(TRUE|FALSE)\.$/.test(value);
        tokens.push({ type: isBool ? 'logical' : 'op', value, pos });
        pos += m[0].length;
        matched = true;
        break;
      }
    }
    if (matched) continue;
    // Hollerith nH... and quoted strings are atomic text values.
    const h = /^(\d+)(H)([\s\S])/i.exec(text.slice(pos));
    if (h) {
      const n = Number(h[1]);
      if (n > MAX_FIELD_WIDTH) throw new SyntaxError(`Hollerith count ${n} exceeds limit ${MAX_FIELD_WIDTH}`, pos);
      const start = pos + h[0].length - 1;
      const value = text.slice(start, start + n);
      if (value.length < n) throw new SyntaxError(`Hollerith constant needs ${n} characters`, pos);
      tokens.push({ type: 'string', value, pos });
      pos = start + n;
      continue;
    }
    if (ch === "'") {
      let end = pos + 1;
      let value = '';
      while (end < text.length) {
        if (text[end] === "'") {
          if (text[end + 1] === "'") { value += "'"; end += 2; continue; }
          break;
        }
        value += text[end];
        end += 1;
      }
      if (end >= text.length) throw new SyntaxError('unterminated quoted string');
      tokens.push({ type: 'string', value, pos });
      pos = end + 1;
      continue;
    }
    const num = /^(?:\d+\.?\d*|\.\d+)(?:[EeDd][+\-]?\d+)?/.exec(text.slice(pos));
    if (num) {
      const raw = num[0].replace(/[Dd]/, 'E');
      tokens.push({ type: 'number', value: Number(raw), isInteger: !/[.E]/.test(raw), pos });
      pos += num[0].length;
      continue;
    }
    const word = /^[A-Za-z][A-Za-z0-9]*/.exec(text.slice(pos));
    if (word) {
      const value = word[0].toUpperCase();
      const isLogical = /^\.(TRUE|FALSE)\.$/.test(value);
      tokens.push({ type: isLogical ? 'logical' : 'ident', value, pos });
      pos += word[0].length;
      continue;
    }
    throw new SyntaxError(`unexpected character ${JSON.stringify(ch)}`);
  }
  return tokens;
}

// Pratt parser. Operator precedence: ** (right) > unary +- > */ > +-.
// Relational/logical operators bind looser, with .NOT. highest among them.
const BINARY = {
  '**': 9, '*': 7, '/': 7, '+': 6, '-': 6,
  '.EQ.': 4, '.NE.': 4, '.LT.': 4, '.LE.': 4, '.GT.': 4, '.GE.': 4,
  '==': 4, '!=': 4, '<': 4, '<=': 4, '>': 4, '>=': 4,
  '.AND.': 3, '.OR.': 2,
};

function parseExpression(tokens, minPrec = 0) {
  let left = parseUnary(tokens);
  while (tokens.length) {
    const tok = tokens[0];
    if (tok.type !== 'op') break;
    const prec = BINARY[tok.value];
    if (prec === undefined || prec < minPrec) break;
    tokens.shift();
    const right = parseExpression(tokens, tok.value === '**' ? prec : prec + 1);
    left = { kind: 'binary', op: tok.value, left, right };
  }
  return left;
}

function parseUnary(tokens) {
  const tok = tokens[0];
  if (tok && tok.type === 'op' && (tok.value === '+' || tok.value === '-')) {
    tokens.shift();
    // FORTRAN IV binds ** tighter than unary sign: -2**2 is -4.
    return { kind: 'unary', op: tok.value, expr: parseExpression(tokens, 9) };
  }
  if (tok && tok.type === 'op' && tok.value === '.NOT.') {
    tokens.shift();
    return { kind: 'unary', op: '.NOT.', expr: parseUnary(tokens) };
  }
  return parsePrimary(tokens);
}

const INTRINSICS = new Set(['MOD', 'ABS', 'IABS', 'SQRT', 'FLOAT', 'IFIX', 'INT',
  'SIN', 'COS', 'EXP', 'LOG', 'MIN0', 'MAX0']);

function parsePrimary(tokens) {
  const tok = tokens.shift();
  if (!tok) throw new SyntaxError('unexpected end of expression');
  if (tok.type === 'number') return { kind: 'number', value: tok.value, integer: tok.isInteger };
  if (tok.type === 'string') return { kind: 'string', value: tok.value };
  if (tok.type === 'logical') return { kind: 'logical', value: tok.value === '.TRUE.' };
  if (tok.type === 'op' && tok.value === '(') {
    const expr = parseExpression(tokens, 0);
    if (tokens[0]?.value !== ')') throw new SyntaxError('missing )');
    tokens.shift();
    return expr;
  }
  if (tok.type === 'ident') {
    if (tokens[0]?.value === '(') {
      tokens.shift();
      const args = [];
      if (tokens[0]?.value !== ')') {
        for (;;) {
          args.push(parseExpression(tokens, 0));
          if (tokens[0]?.value !== ',') break;
          tokens.shift();
        }
      }
      if (tokens[0]?.value !== ')') throw new SyntaxError('missing )');
      tokens.shift();
      if (INTRINSICS.has(tok.value)) return { kind: 'call', name: tok.value, args };
      return { kind: 'array', name: tok.value, args };
    }
    return { kind: 'var', name: tok.value };
  }
  throw new SyntaxError(`unexpected token ${tok.value}`);
}

function splitTopLevel(text, separator) {
  const parts = [];
  let depth = 0;
  let current = '';
  let quote = false;
  let hLeft = 0;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quote) {
      current += ch;
      if (ch === "'") quote = false;
      continue;
    }
    if (hLeft > 0) { current += ch; hLeft -= 1; continue; }
    const h = /^(\d+)H/i.exec(text.slice(i));
    if (h) { hLeft = Number(h[1]); current += h[0]; i += h[0].length - 1; continue; }
    if (ch === "'") { quote = true; current += ch; continue; }
    if (ch === '(') depth += 1;
    if (ch === ')') depth -= 1;
    if (ch === separator && depth === 0) { parts.push(current); current = ''; continue; }
    current += ch;
  }
  parts.push(current);
  return parts;
}

// ---------------------------------------------------------------------------
// Compiler

function parseFormat(spec, formatDepth = 0) {
  if (formatDepth > 32) throw new SyntaxError('FORMAT nesting is too deep');
  const inner = spec.trim().replace(/^FORMAT\s*/i, '');
  if (!/^\([\s\S]*\)$/.test(inner)) throw new SyntaxError('FORMAT needs parentheses');
  const body = inner.slice(1, -1);
  const fields = [];
  let i = 0;
  const repeat = (text) => {
    const m = /^\s*(\d+)/.exec(text);
    if (!m) return [1, text];
    // The digits of nH... belong to the Hollerith constant, not its repeat.
    const after = text.slice(m[0].length);
    if (/^[Hh]/.test(after)) return [1, text];
    const n = Number(m[1]);
    if (!Number.isSafeInteger(n) || n > MAX_FORMAT_REPEAT) {
      throw new SyntaxError(`FORMAT repeat count ${m[1]} exceeds limit ${MAX_FORMAT_REPEAT}`);
    }
    return [n, after];
  };
  let totalWidth = 0;
  const addFields = (list) => {
    if (fields.length + list.length > MAX_FORMAT_FIELDS) {
      throw new SyntaxError(`FORMAT has more than ${MAX_FORMAT_FIELDS} fields`);
    }
    const added = list.reduce((sum, f) => sum +
      (f.type === 'slash' ? f.repeat : f.type === 'literal' ? f.value.length * f.repeat
        : f.type === 'X' ? f.width : (f.width ?? 0) * f.repeat), 0);
    if (totalWidth + added > MAX_TOTAL_WIDTH) {
      throw new SyntaxError(`FORMAT expansion exceeds ${MAX_TOTAL_WIDTH} columns`);
    }
    totalWidth += added;
    fields.push(...list);
  };
  while (i < body.length) {
    if (/^[\s,]/.test(body[i])) { i += 1; continue; }
    const [n, rest] = repeat(body.slice(i));
    i = body.length - rest.length;
    const ch = body[i];
    if (ch === '/') { addFields([{ type: 'slash', repeat: n }]); i += 1; continue; }
    if (ch === '(') {
      const start = i;
      let depth = 0;
      do {
        if (body[i] === '(') depth += 1;
        if (body[i] === ')') depth -= 1;
        i += 1;
      } while (i < body.length && depth > 0);
      const group = parseFormat(`(${body.slice(start + 1, i - 1)})`, formatDepth + 1);
      if (group.fields.length > 0 && n > Math.floor(MAX_FORMAT_FIELDS / group.fields.length)) {
        throw new SyntaxError(`FORMAT repeat count ${n} exceeds limit ${MAX_FORMAT_REPEAT}`);
      }
      const expanded = [];
      for (let k = 0; k < n; k += 1) expanded.push(...group.fields.map((f) => ({ ...f })));
      addFields(expanded);
      continue;
    }
    const h = /^(\d+)H/i.exec(body.slice(i));
    const q = /^'((?:''|[^'])*)'/.exec(body.slice(i));
    if (h) {
      const count = Number(h[1]);
      if (!Number.isSafeInteger(count) || count > MAX_FIELD_WIDTH) {
        throw new SyntaxError(`Hollerith count ${h[1]} exceeds limit ${MAX_FIELD_WIDTH}`);
      }
      const start = i + h[0].length;
      const value = body.slice(start, start + count);
      if (value.length < count) throw new SyntaxError('Hollerith constant is short');
      addFields([{ type: 'literal', value, repeat: n }]);
      i = start + count;
      continue;
    }
    if (q) {
      const value = q[1].replace(/''/g, "'");
      if (value.length * n > MAX_FIELD_WIDTH * MAX_FORMAT_REPEAT) {
        throw new SyntaxError('FORMAT literal is too large');
      }
      addFields([{ type: 'literal', value, repeat: n }]);
      i += q[0].length;
      continue;
    }
    if (ch === 'X' || ch === 'x') {
      // wX consumes the repeat count as its width: 1X is one skipped column.
      if (n > MAX_FIELD_WIDTH) throw new SyntaxError(`field width ${n} exceeds limit ${MAX_FIELD_WIDTH}`);
      addFields([{ type: 'X', width: n, repeat: 1 }]);
      i += 1;
      continue;
    }
    const desc = /^([IFEAXL])\s*(\d+)(?:\.(\d+))?/i.exec(body.slice(i));
    if (!desc) throw new SyntaxError(`unrecognised FORMAT descriptor at column ${i + 1}`);
    const width = Number(desc[2]);
    if (!Number.isSafeInteger(width) || width > MAX_FIELD_WIDTH) {
      throw new SyntaxError(`field width ${desc[2]} exceeds limit ${MAX_FIELD_WIDTH}`);
    }
    const decimals = desc[3] ? Number(desc[3]) : 0;
    if (!Number.isSafeInteger(decimals) || decimals > 100) {
      throw new SyntaxError(`decimal places ${desc[3]} exceeds limit 100`);
    }
    addFields([{ type: desc[1].toUpperCase(), width, decimals, repeat: n }]);
    i += desc[0].length;
  }
  return { fields };
}

function parseStatement(text) {
  const s = text.trim();
  const upper = s.toUpperCase();
  let m = /^PROGRAM\s+[A-Z][A-Z0-9]*$/.exec(upper);
  if (m) return { op: 'PROGRAM' };
  m = /^(STOP|CONTINUE|END|RETURN)\s*$/.exec(upper);
  if (m) return { op: m[1] };
  m = /^(INTEGER|REAL|LOGICAL)\s+(.+)$/.exec(upper);
  if (m) {
    const names = splitTopLevel(m[2], ',').map((x) => x.trim());
    const dims = names.map((x) => /^([A-Z][A-Z0-9]*)\s*\((.+)\)$/.exec(x));
    if (dims.some((d, i) => !d && !/^[A-Z][A-Z0-9]*$/.test(names[i]))) {
      throw new SyntaxError('bad type declaration');
    }
    return { op: 'DECLARE', type: m[1], names: names.map((x, i) => dims[i] ? dims[i][1] : x),
      declaredBounds: dims.map((d, i) => d ? splitTopLevel(d[2], ',').map((b) => Number(b.trim())) : null) };
  }
  m = /^DIMENSION\s+(.+)$/.exec(upper);
  if (m) {
    const specs = splitTopLevel(m[1], ',').map((x) => /^([A-Z][A-Z0-9]*)\s*\((.+)\)$/.exec(x.trim()));
    return { op: 'DIMENSION', dims: specs.map((x) => {
      if (!x) throw new SyntaxError('bad DIMENSION declarator');
      return { name: x[1], bounds: splitTopLevel(x[2], ',').map((b) => Number(b.trim())) };
    }) };
  }
  m = /^FORMAT\s*\(/.exec(upper);
  if (m) return { op: 'FORMAT', format: parseFormat(s.slice(6)) };
  m = /^DO\s+(\d+)\s+([A-Z][A-Z0-9]*)\s*=\s*(.*)$/.exec(upper);
  if (m) {
    const parts = splitTopLevel(m[3], ',');
    if (parts.length < 2 || parts.length > 3) throw new SyntaxError('DO needs start, end and optional step');
    const tokens = parts.map((p) => parseExpression(tokenizeExpression(p)));
    return { op: 'DO', endLabel: Number(m[1]), var: m[2], start: tokens[0], end: tokens[1], step: tokens[2] ?? null };
  }
  m = /^GO\s*TO\s+(\d+)$/.exec(upper);
  if (m) return { op: 'GOTO', target: Number(m[1]) };
  m = /^IF\s*\(([\s\S]*)\)\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)$/.exec(upper);
  if (m) return { op: 'ARIF', expr: parseExpression(tokenizeExpression(m[1])), labels: [Number(m[2]), Number(m[3]), Number(m[4])] };
  m = /^IF\s*\(([\s\S]*?)\)\s+([\s\S]+)$/.exec(s);
  if (m && !/^\s*\d+\s*,\s*\d+\s*,\s*\d+$/.test(m[2].trim())) {
    return { op: 'LIF', expr: parseExpression(tokenizeExpression(m[1])), stmt: parseStatementText(m[2]) };
  }
  m = /^WRITE\s*\(\s*([^,)]+)\s*,\s*([^)]+)\)\s*([\s\S]*)$/.exec(upper);
  if (m) {
    const unit = parseExpression(tokenizeExpression(m[1]));
    const fmt = parseExpression(tokenizeExpression(m[2]));
    const items = m[3].trim() ? splitTopLevel(m[3].trim(), ',').map((x) => parseExpression(tokenizeExpression(x))) : [];
    return { op: 'WRITE', unit, fmt, items };
  }
  m = /^PRINT\s+(\d+)\s*,?\s*([\s\S]*)$/.exec(upper);
  if (m) {
    const items = m[2].trim() ? splitTopLevel(m[2].trim(), ',').map((x) => parseExpression(tokenizeExpression(x))) : [];
    return { op: 'WRITE', unit: { kind: 'number', value: 6, integer: true }, fmt: { kind: 'number', value: Number(m[1]), integer: true }, items };
  }
  m = /^READ\s*\(([\s\S]*?)\)\s*([\s\S]*)$/.exec(upper);
  if (m) {
    const control = splitTopLevel(m[1].trim(), ',');
    if (control.length < 2) throw new SyntaxError('READ needs a unit and a FORMAT');
    const unit = parseExpression(tokenizeExpression(control[0]));
    const fmtText = control[1].replace(/^FMT\s*=\s*/, '');
    const fmt = parseExpression(tokenizeExpression(fmtText));
    let endLabel = null;
    for (const p of control.slice(2)) {
      const e = /^END\s*=\s*(\d+)$/.exec(p.trim());
      if (e) endLabel = Number(e[1]);
    }
    const parts = splitTopLevel(m[2].trim(), ',').filter(Boolean);
    const items = parts.filter((p) => !/^END\s*=\s*\d+$/.test(p.trim()))
      .map((p) => parseExpression(tokenizeExpression(p)));
    return { op: 'READ', unit, fmt, items, endLabel };
  }
  const assign = /^([A-Z][A-Z0-9]*(?:\s*\([^)]*\))?)\s*=\s*([\s\S]+)$/.exec(s);
  if (assign) {
    const lhs = parseExpression(tokenizeExpression(assign[1]));
    return { op: 'ASSIGN', target: lhs, expr: parseExpression(tokenizeExpression(assign[2])) };
  }
  throw new SyntaxError(`unsupported statement: ${s.slice(0, 24)}`);
}

function parseStatementText(text) {
  return parseStatement(text);
}

/** Compile fixed-form cards. Never throws on bad user source. */
export function compile(cards) {
  const diagnostics = [];
  const { records, statements } = tokenizeFixedForm(cards);
  for (const r of records) {
    if (r.kind === 'invalid') {
      diagnostics.push(diag('error', r.message ?? `invalid statement label ${r.labelText}`, r.index, r.cardNumber, 1));
    }
  }
  const labelLines = new Map();
  for (const r of statements) {
    if (r.label !== null) {
      if (labelLines.has(r.label)) {
        diagnostics.push(diag('error', `duplicate statement label ${r.label}`, r.index, r.cardNumber, 1));
      } else labelLines.set(r.label, r);
    }
  }
  const parsed = [];
  for (const r of statements) {
    if (r.kind === 'invalid') {
      diagnostics.push(diag('error', r.message ?? `invalid statement label ${r.labelText}`, r.index, r.cardNumber, 1));
      continue;
    }
    try {
      const stmt = parseStatement(r.statement);
      const source = r.statementSource?.[0] ?? { index: r.index, cardNumber: r.cardNumber, column: 7 };
      parsed.push({ ...stmt, label: r.label, index: r.index, cardNumber: r.cardNumber,
        column: source.column ?? 7, source, statementSource: r.statementSource ?? [source],
        sequence: r.sequence, statement: r.statement });
    } catch (err) {
      // FORTRAN IV maps the whole statement to columns 7-72; report the
      // nearest column when the lexer knows where it stopped.
      const column = typeof err.pos === 'number' ? err.pos + 7 : 7;
      diagnostics.push(diag('error', err.message || 'syntax error', r.index, r.cardNumber, column));
    }
  }
  const formats = new Map();
  for (const stmt of parsed) {
    if (stmt.op === 'FORMAT' && stmt.label !== null) formats.set(stmt.label, stmt.format);
    if (stmt.label !== null && !labelLines.has(stmt.label)) labelLines.set(stmt.label, stmt);
  }
  const labels = new Map();
  parsed.forEach((stmt, i) => { if (stmt.label !== null) labels.set(stmt.label, i); });
  // Validate branch targets and FORMAT references at compile time.
  parsed.forEach((stmt) => {
    const targets = stmt.op === 'GOTO' ? [stmt.target]
      : stmt.op === 'ARIF' ? stmt.labels
      : stmt.op === 'DO' ? [stmt.endLabel]
      : stmt.op === 'READ' && stmt.endLabel !== null ? [stmt.endLabel] : [];
    for (const t of targets) {
      if (t !== null && !labels.has(t)) {
        diagnostics.push(diag('error', `undefined statement label ${t}`, stmt.index, stmt.cardNumber, stmt.column));
      }
    }
    if ((stmt.op === 'WRITE' || stmt.op === 'READ') && stmt.fmt?.kind === 'number') {
      if (!formats.has(stmt.fmt.value)) {
        diagnostics.push(diag('error', `undefined FORMAT label ${stmt.fmt.value}`, stmt.index, stmt.cardNumber, stmt.column));
      }
    }
  });
  const listing = records.map((r) => ({
    cardNumber: r.cardNumber, sequence: r.sequence, kind: r.kind,
    text: r.line, statement: r.statement ?? r.text ?? '',
  }));
  return {
    ok: !diagnostics.some((d) => d.severity === 'error'),
    diagnostics,
    program: { statements: parsed, formats, labels, listing },
    listing,
  };
}

// ---------------------------------------------------------------------------
// Execution

function defaultType(name) {
  return /^[I-Ni-n]/.test(name) ? 'INTEGER' : 'REAL';
}

function valueOf(v) {
  return typeof v === 'boolean' ? v : Number(v);
}

function applyBinary(op, a, b, integerOperands) {
  const l = valueOf(a); const r = valueOf(b);
  switch (op) {
    case '**': return Math.pow(l, r);
    case '*': return l * r;
    case '/': return integerOperands ? Math.trunc(l / r) : l / r;
    case '+': return l + r;
    case '-': return l - r;
    case '.EQ.': case '==': return l === r;
    case '.NE.': case '!=': return l !== r;
    case '.LT.': case '<': return l < r;
    case '.LE.': case '<=': return l <= r;
    case '.GT.': case '>': return l > r;
    case '.GE.': case '>=': return l >= r;
    case '.AND.': return Boolean(l) && Boolean(r);
    case '.OR.': return Boolean(l) || Boolean(r);
    default: throw new Error(`unknown operator ${op}`);
  }
}

function intrinsic(name, args) {
  const a = args.map(valueOf);
  const int = (x) => Math.trunc(x);
  switch (name) {
    case 'MOD': return int(a[0]) % int(a[1]);
    case 'ABS': return Math.abs(a[0]);
    case 'IABS': return int(Math.abs(a[0]));
    case 'SQRT': return Math.sqrt(a[0]);
    case 'FLOAT': return Number(a[0]);
    case 'IFIX': return int(a[0]);
    case 'INT': return int(a[0]);
    case 'SIN': return Math.sin(a[0]);
    case 'COS': return Math.cos(a[0]);
    case 'EXP': return Math.exp(a[0]);
    case 'LOG': return Math.log(a[0]);
    case 'MIN0': return int(Math.min(...a));
    case 'MAX0': return int(Math.max(...a));
    default: throw new Error(`unknown intrinsic ${name}`);
  }
}

/** Resolve ASA carriage control into a page/line grid and plain text. */
export function resolveCarriageControl(records, options = {}) {
  const columns = Number.isInteger(options.columns) && options.columns > 0
    ? Math.min(options.columns, MAX_FIELD_WIDTH) : 132;
  const perPage = Number.isInteger(options.linesPerPage) && options.linesPerPage > 0
    ? Math.min(options.linesPerPage, 10000) : 60;
  const lines = [];
  let page = 1;
  let row = 0;
  const grid = new Map();
  const pages = [];
  const blankPage = () => ({ page, rows: [] });
  pages.push(blankPage());
  for (const record of records) {
    const control = record.control ?? ' ';
    const text = String(record.text ?? '').slice(0, columns);
    if (control === '1') {
      page += 1; row = 1;
      pages.push(blankPage());
    } else if (control === '0') {
      row = Math.max(1, row + 2);
    } else if (control === '+') {
      row = Math.max(1, row);
    } else {
      row += 1;
    }
    while (row > perPage) {
      page += 1; row = 1;
      pages.push(blankPage());
    }
    const line = { page, row, control, text, overprint: control === '+' };
    lines.push(line);
    const key = `${page}:${row}`;
    const arr = grid.get(key) ?? [];
    arr.push(line);
    grid.set(key, arr);
    pages[pages.length - 1].rows.push(line);
  }
  const text = pages.map((p) => {
    const rows = new Map();
    for (const l of p.rows) {
      const prior = rows.get(l.row);
      if (prior && l.overprint) {
        const merged = prior.split('');
        for (let i = 0; i < l.text.length; i += 1) if (l.text[i] !== ' ') merged[i] = l.text[i];
        rows.set(l.row, merged.join('').replace(/\s+$/, ''));
      } else rows.set(l.row, l.text);
    }
    const height = Math.max(0, ...[...rows.keys()]);
    const out = [];
    for (let r = 1; r <= height; r += 1) out.push(rows.get(r) ?? '');
    return out.join('\n');
  }).join('\f');
  return { pages, lines, text };
}

/** Create a resumable interpreter over a compiled program. */
export function createExecution(program, options = {}) {
  const columns = Number.isInteger(options.columns) && options.columns > 0
    ? Math.min(options.columns, MAX_FIELD_WIDTH) : 132;
  const maxSteps = Number.isInteger(options.maxSteps) && options.maxSteps > 0 ? options.maxSteps : 200000;
  const maxOutputLines = Number.isInteger(options.maxOutputLines) && options.maxOutputLines > 0 ? options.maxOutputLines : 5000;
  const statements = program.statements;
  const labels = program.labels;
  const vars = new Map();
  const types = new Map();
  const arrays = new Map();
  const lines = [];
  const diagnostics = [];
  const dataCards = (options.dataCards ?? []).map(String);
  let dataIndex = 0;
  let pc = 0;
  let steps = 0;
  let status = 'running';
  let currentStmt = statements[0] ?? null;
  let currentCard = currentStmt?.cardNumber ?? 0;
  const loopStack = [];

  // Resolve a statement's fixed-form source position. Runtime errors must
  // point at the card that failed, not at the last card executed or END.
  const location = (stmt) => {
    const s = stmt ?? currentStmt;
    const src = s?.statementSource?.[0] ?? s?.source ?? s ?? {};
    return {
      cardIndex: Number.isInteger(src.index) ? src.index : (s?.index ?? -1),
      cardNumber: Number.isInteger(src.cardNumber) ? src.cardNumber : (s?.cardNumber ?? currentCard),
      column: Number.isInteger(src.column) ? src.column : 7,
    };
  };
  const fail = (severity, message, stmt, column) => {
    const loc = location(stmt);
    diagnostics.push(diag(severity, message, loc.cardIndex, loc.cardNumber, column ?? loc.column));
    if (severity === 'error') status = 'error';
  };
  const typeOf = (name) => types.get(name) ?? defaultType(name);
  const declare = (name, type, stmt) => {
    if (types.has(name) && types.get(name) !== type) {
      fail('error', `variable ${name} declared twice with different types`, stmt);
    }
    types.set(name, type);
    if (!vars.has(name)) vars.set(name, type === 'LOGICAL' ? false : 0);
  };
  // Declarations take effect for the whole program, regardless of the order
  // in which DIMENSION/type cards appear in the deck.
  const setDimension = (name, bounds, stmt) => {
    if (bounds.some((b) => !Number.isInteger(b) || b < 1)) {
      fail('error', `invalid DIMENSION bounds for ${name}`, stmt);
      return;
    }
    arrays.set(name, { bounds, values: new Map() });
    if (!types.has(name)) declare(name, typeOf(name), stmt);
  };
  for (const s of statements) {
    if (s.op === 'DECLARE') {
      for (const [i, name] of s.names.entries()) {
        declare(name, s.type, s);
        const bounds = s.declaredBounds?.[i];
        if (bounds) setDimension(name, bounds, s);
      }
    } else if (s.op === 'DIMENSION') {
      for (const d of s.dims) setDimension(d.name, d.bounds, s);
    }
  }

  const getVar = (name) => {
    if (!vars.has(name)) vars.set(name, typeOf(name) === 'LOGICAL' ? false : 0);
    return vars.get(name);
  };
  // FORTRAN IV integer division truncates only when both operands are integer
  // expressions; a real literal (7.) promotes the whole expression to real.
  const isIntegerExpr = (node) => {
    if (!node) return false;
    switch (node.kind) {
      case 'number': return node.integer;
      case 'var': return typeOf(node.name) === 'INTEGER';
      case 'array': return typeOf(node.name) === 'INTEGER';
      case 'unary': return isIntegerExpr(node.expr);
      case 'call': return ['MOD', 'IABS', 'IFIX', 'INT', 'MIN0', 'MAX0'].includes(node.name);
      case 'binary': return !['.EQ.', '.NE.', '.LT.', '.LE.', '.GT.', '.GE.',
        '.AND.', '.OR.', '==', '!=', '<', '<=', '>', '>='].includes(node.op) &&
        isIntegerExpr(node.left) && isIntegerExpr(node.right) && node.op !== '/';
      default: return false;
    }
  };
  const setVar = (name, value, stmt) => {
    const t = typeOf(name);
    const v = t === 'INTEGER' ? Math.trunc(Number(value))
      : t === 'LOGICAL' ? Boolean(value) : Number(value);
    if (!Number.isFinite(v) && typeof v === 'number') {
      fail('error', `non-finite value assigned to ${name}`, stmt);
      return;
    }
    vars.set(name, v);
  };
  // A-descriptor input is text: store it without numeric coercion, for both
  // scalar and array targets.
  const setString = (item, value, stmt) => {
    if (item.kind === 'var') { vars.set(item.name, value); return; }
    if (item.kind === 'array') { setArray(item, value, stmt); return; }
    fail('error', 'invalid READ target', stmt);
  };
  const evalExpr = (node, stmt) => {
    switch (node.kind) {
      case 'number': return node.value;
      case 'logical': return node.value;
      case 'string': return node.value;
      case 'var': return getVar(node.name);
      case 'unary': {
        const v = evalExpr(node.expr, stmt);
        if (node.op === '.NOT.') return !valueOf(v);
        return node.op === '-' ? -valueOf(v) : valueOf(v);
      }
      case 'binary': {
        const a = evalExpr(node.left, stmt);
        const b = evalExpr(node.right, stmt);
        try { return applyBinary(node.op, a, b, isIntegerExpr(node.left) && isIntegerExpr(node.right)); } catch (err) {
          fail('error', err.message, stmt);
          return 0;
        }
      }
      case 'call': {
        try { return intrinsic(node.name, node.args.map((a) => evalExpr(a, stmt))); } catch (err) {
          fail('error', err.message, stmt);
          return 0;
        }
      }
      case 'array': {
        const idx = node.args.map((a) => Math.trunc(valueOf(evalExpr(a, stmt))));
        const info = arrays.get(node.name);
        if (!info) {
          fail('error', `array ${node.name} has no DIMENSION`, stmt);
          return 0;
        }
        if (idx.length !== info.bounds.length) {
          fail('error', `wrong number of subscripts for ${node.name}`, stmt);
          return 0;
        }
        const offset = idx.reduce((acc, x, i) => {
          const lo = 1; const hi = info.bounds[i];
          if (x < lo || x > hi) {
            fail('error', `subscript ${x} out of bounds 1:${hi} for ${node.name}`, stmt);
          }
          return acc * (hi - lo + 1) + (x - lo);
        }, 0);
        if (!info.values.has(offset)) {
          info.values.set(offset, typeOf(node.name) === 'LOGICAL' ? false : 0);
        }
        return info.values.get(offset);
      }
      default:
        fail('error', 'unsupported expression', stmt);
        return 0;
    }
  };
  const setArray = (node, value, stmt) => {
    const idx = node.args.map((a) => Math.trunc(valueOf(evalExpr(a, stmt))));
    const info = arrays.get(node.name);
    if (!info) { fail('error', `array ${node.name} has no DIMENSION`, stmt); return; }
    if (idx.length !== info.bounds.length) {
      fail('error', `wrong number of subscripts for ${node.name}`, stmt);
      return;
    }
    const offset = idx.reduce((acc, x, i) => {
      const hi = info.bounds[i];
      if (x < 1 || x > hi) fail('error', `subscript ${x} out of bounds 1:${hi} for ${node.name}`, stmt);
      return acc * hi + (x - 1);
    }, 0);
    const t = typeOf(node.name);
    if (typeof value === 'string') { info.values.set(offset, value); return; }
    const v = t === 'INTEGER' ? Math.trunc(Number(value))
      : t === 'LOGICAL' ? Boolean(value) : Number(value);
    if (!Number.isFinite(v)) { fail('error', `non-finite value assigned to ${node.name}`, stmt); return; }
    info.values.set(offset, v);
  };
  const emit = (control, text) => {
    if (lines.length >= maxOutputLines) {
      fail('error', `output limit of ${maxOutputLines} lines exceeded`);
      return;
    }
    const loc = location();
    lines.push({ control, text: text.slice(0, columns), cardNumber: loc.cardNumber });
  };
  const formatValue = (field, value) => {
    const w = field.width;
    if (field.type === 'I') return String(Math.trunc(valueOf(value))).padStart(w, ' ').slice(-w);
    if (field.type === 'F') return valueOf(value).toFixed(field.decimals).padStart(w, ' ').slice(-w);
    if (field.type === 'E') {
      const v = valueOf(value);
      const s = v.toExponential(field.decimals).replace(/e([+-])(\d)$/, 'e$10$2');
      return s.padStart(w, ' ').slice(-w);
    }
    if (field.type === 'A') {
      const s = String(value ?? '').slice(0, w);
      return s.padEnd(w, ' ');
    }
    if (field.type === 'X') return ' '.repeat(w);
    return '';
  };
  const formatRecord = (format, values) => {
    let out = '';
    let vi = 0;
    const limit = columns + 1; // ASA control character + printable columns
    const full = () => out.length >= limit;
    for (const field of format.fields) {
      if (field.type === 'slash') {
        for (let n = 0; n < field.repeat && !full(); n += 1) {
          emit(out[0] ?? ' ', out.slice(1));
          out = '';
        }
        if (full()) break;
        continue;
      }
      for (let n = 0; n < field.repeat && !full(); n += 1) {
        if (field.type === 'literal') {
          out += field.value;
        } else if (field.type === 'X') {
          out += ' '.repeat(Math.min(field.width, limit));
        } else {
          out += formatValue(field, values[vi] ?? (typeof values[vi] === 'string' ? '' : 0));
          vi += 1;
        }
        out = out.slice(0, limit);
      }
      if (full()) break;
    }
    if (out.length > 0 || values.length === 0) emit(out[0] ?? ' ', out.slice(1));
  };
  const readRecord = (stmt) => {
    if (dataIndex >= dataCards.length) {
      if (stmt.endLabel !== null && labels.has(stmt.endLabel)) {
        pc = labels.get(stmt.endLabel);
        return false;
      }
      fail('error', 'end of data cards during READ');
      return false;
    }
    return dataCards[dataIndex++];
  };
  const formatFor = (stmt) => {
    const label = stmt.fmt?.kind === 'number' ? stmt.fmt.value : null;
    if (label !== null && program.formats.has(label)) return program.formats.get(label);
    return { fields: [{ type: 'X', width: 1 }] };
  };
  const execute = (stmt) => {
    currentStmt = stmt;
    currentCard = location(stmt).cardNumber;
    switch (stmt.op) {
      case 'PROGRAM': case 'CONTINUE': case 'FORMAT': case 'RETURN':
      case 'DECLARE': case 'DIMENSION': // applied in the declaration prepass
        break;
      case 'STOP': case 'END': status = 'done'; break;
      case 'ASSIGN': {
        const value = evalExpr(stmt.expr, stmt);
        if (stmt.target.kind === 'var') setVar(stmt.target.name, value, stmt);
        else if (stmt.target.kind === 'array') setArray(stmt.target, value, stmt);
        else fail('error', 'invalid assignment target', stmt);
        break;
      }
      case 'DO': {
        const start = valueOf(evalExpr(stmt.start, stmt));
        const end = valueOf(evalExpr(stmt.end, stmt));
        const step = stmt.step ? valueOf(evalExpr(stmt.step, stmt)) : 1;
        if (step === 0) { fail('error', 'DO step must not be zero', stmt); break; }
        const target = labels.get(stmt.endLabel);
        if (target === undefined) { fail('error', `undefined DO label ${stmt.endLabel}`, stmt); break; }
        const more = (next) => (step > 0 ? next <= end : next >= end);
        setVar(stmt.var, start, stmt);
        if (more(start)) {
          loopStack.push({ label: stmt.endLabel, target, bodyStart: pc,
            var: stmt.var, step, next: start + step, more });
        } else {
          // No iterations: continue after the terminal statement.
          pc = target + 1;
        }
        break;
      }
      case 'ARIF': {
        const v = valueOf(evalExpr(stmt.expr, stmt));
        const target = v < 0 ? stmt.labels[0] : v === 0 ? stmt.labels[1] : stmt.labels[2];
        pc = labels.get(target);
        break;
      }
      case 'LIF': {
        if (valueOf(evalExpr(stmt.expr, stmt))) {
          // Execute the nested statement immediately, without advancing pc
          // twice (the outer step advances once).
          const nested = stmt.stmt;
          if (nested.op === 'GOTO') { pc = labels.get(nested.target); }
          else if (nested.op === 'ASSIGN') {
            const value = evalExpr(nested.expr, stmt);
            if (nested.target.kind === 'var') setVar(nested.target.name, value, stmt);
            else if (nested.target.kind === 'array') setArray(nested.target, value, stmt);
            else fail('error', 'invalid assignment target', stmt);
          } else if (nested.op === 'CONTINUE') { /* no-op */ }
          else if (nested.op === 'STOP') { status = 'done'; }
          else fail('error', `logical IF cannot contain ${nested.op}`, stmt);
        }
        break;
      }
      case 'GOTO': pc = labels.get(stmt.target); break;
      case 'WRITE': {
        const values = stmt.items.map((item) => evalExpr(item, stmt));
        // A Hollerith/quoted constant as the sole item is already the record.
        formatRecord(formatFor(stmt), values);
        break;
      }
      case 'READ': {
        const record = readRecord(stmt);
        if (record === false) break;
        const format = formatFor(stmt);
        let pos = 0;
        let vi = 0;
        // Each repeat occurrence consumes its own input item, matching WRITE:
        // a single descriptor object can fill several variables (3I3, 2(I3)).
        for (const field of format.fields) {
          const occurrences = field.type === 'slash' ? 1 : (field.repeat ?? 1);
          for (let n = 0; n < occurrences; n += 1) {
            if (field.type === 'slash') continue;
            if (field.type === 'literal') { pos += field.value.length; continue; }
            if (field.type === 'X') { pos += field.width; continue; }
            const raw = record.slice(pos, pos + field.width);
            pos += field.width;
            const item = stmt.items[vi];
            vi += 1;
            if (!item) continue;
            if (field.type === 'A') {
              setString(item, raw, stmt);
            } else {
              const v = Number(raw.replace(/\s+/g, '') || 0);
              if (item.kind === 'var') setVar(item.name, v, stmt);
              else if (item.kind === 'array') setArray(item, v, stmt);
            }
          }
        }
        break;
      }
      default:
        fail('error', `unsupported statement ${stmt.op}`, stmt);
    }
  };

  function step() {
    if (status !== 'running') return snapshot();
    if (steps >= maxSteps) {
      fail('error', `execution step limit of ${maxSteps} exceeded`);
      return snapshot();
    }
    if (pc < 0 || pc >= statements.length) { status = 'done'; return snapshot(); }
    const stmt = statements[pc];
    steps += 1;
    pc += 1;
    if (!stmt) { status = 'done'; return snapshot(); }
    execute(stmt);
    // A DO range terminates at its labelled statement: after it executes,
    // either branch back into the body with the next index or fall through.
    if (stmt.label !== null && loopStack.length > 0 &&
        loopStack[loopStack.length - 1].label === stmt.label) {
      const loop = loopStack[loopStack.length - 1];
      if (loop.more(loop.next)) {
        setVar(loop.var, loop.next, stmt);
        loop.next += loop.step;
        pc = loop.bodyStart;
      } else {
        setVar(loop.var, loop.next, stmt);
        loopStack.pop();
      }
    }
    return snapshot();
  }

  function snapshot() {
    const variables = {};
    for (const [name, value] of vars) variables[name] = value;
    for (const [name, info] of arrays) {
      for (const [offset, value] of info.values) variables[`${name}(${offset + 1})`] = value;
    }
    return {
      status, steps, currentCard, variables,
      lines: lines.slice(), pages: resolveCarriageControl(lines, { columns }).pages.length,
      diagnostics: diagnostics.slice(),
    };
  }

  function run() {
    let guard = 0;
    while (status === 'running' && guard <= maxSteps + 1) {
      step();
      guard += 1;
    }
    if (status === 'running') fail('error', `execution step limit of ${maxSteps} exceeded`);
    return snapshot();
  }

  return { step, run, state: snapshot };
}
