// Keypunch card lifecycle and .deck file I/O. DOM-free and clockless.
// Cards cannot be un-punched: typing over a punched column or backspacing
// marks the card spoiled (dirty), as on a real IBM 029.

import { CARD_COLUMNS, CARD_ROWS, encodeChar, encodeCard, decodeCard } from './hollerith.js';

const LAST_COLUMN = CARD_COLUMNS - 1;

export { CARD_COLUMNS };

/** A fresh 80-column card. `sequence` defaults to its id, zero padded. */
export function createCard({ id = 1, text = '', sequence, createdAtSeq = 0, dirty = false, punches } = {}) {
  const body = text.padEnd(CARD_COLUMNS, ' ').slice(0, CARD_COLUMNS);
  if (punches !== undefined && (!Array.isArray(punches) || punches.length !== CARD_COLUMNS)) {
    throw new Error(`a card needs ${CARD_COLUMNS} columns of punches`);
  }
  if (punches && punches.some((rows) => !Array.isArray(rows) || rows.some((row) => !Number.isInteger(row) || !CARD_ROWS.includes(row)))) {
    throw new Error(`a card needs ${CARD_COLUMNS} columns of valid punch rows`);
  }
  const cells = punches ? punches.map((rows) => [...rows]) : encodeCard(body);
  return {
    id,
    text: decodeCard(cells),
    punches: cells,
    cornerCut: 'upper-left',
    dirty,
    sequence: sequence ?? String(id).padStart(5, '0'),
    createdAtSeq,
  };
}

function copyCard(card, extra = {}) {
  return createCard({
    id: card.id,
    text: card.text,
    punches: card.punches,
    sequence: card.sequence,
    createdAtSeq: card.createdAtSeq,
    dirty: card.dirty,
    ...extra,
  });
}

/** A keypunch session: an in-progress card, a deck, and a scrap hopper. */
export function createDeck(snapshot = null) {
  let seq = snapshot?.seq ?? 0;
  let nextId = snapshot?.nextId ?? 1;
  let active = snapshot?.active ? createCard(snapshot.active) : null;
  let column = 0;
  if (active) {
    // Restore the carriage to the first un-punched column; a card loaded from
    // a snapshot cannot always be typed over without spoiling it.
    column = active.punches.findIndex((rows) => rows.length === 0);
    if (column < 0) column = CARD_COLUMNS - 1;
  }
  let selected = snapshot?.selected ?? 0;
  const cards = (snapshot?.cards ?? []).map((card) => createCard(card));
  const scrap = (snapshot?.scrap ?? []).map((card) => createCard(card));
  // A snapshot is an untrusted input: a negative, fractional or out-of-range
  // selection would make replace() fail later with a confusing splice error.
  if (!Number.isInteger(selected) || selected < 0 ||
      selected >= Math.max(1, cards.length)) {
    throw new Error(`invalid selected card index ${selected}`);
  }

  const fresh = () => {
    seq += 1;
    const card = createCard({ id: nextId, createdAtSeq: seq });
    nextId += 1;
    active = card;
    column = 0;
    return active;
  };

  const needActive = () => {
    if (!active) throw new Error('no card in the keypunch; feed() or newCard() first');
    return active;
  };

  const validIndex = (index, allowEnd = false) =>
    Number.isInteger(index) && index >= 0 && index <= (allowEnd ? cards.length : cards.length - 1);

  const needCard = (index) => {
    if (!validIndex(index)) {
      throw new Error(`no card at index ${index}`);
    }
    return cards[index];
  };

  const oneKey = (ch) => {
    // One key depression punches exactly one column. Reject non-single-char
    // inputs before any branch that might otherwise skip this rule.
    if (typeof ch !== 'string' || ch.length !== 1) {
      throw new TypeError('a key press must be exactly one character');
    }
    return ch === '\n' ? ' ' : ch;
  };

  function punchAt(card, col, ch) {
    const rows = encodeChar(ch);
    if (card.punches[col].length > 0) {
      // A card cannot be un-punched: a strike over an existing hole spoils
      // it, and a blank DUP never silently clears the column.
      card.dirty = true;
      if (rows.length === 0) return;
    }
    card.punches[col] = rows;
    card.text = decodeCard(card.punches);
  }

  const pileUp = (card) => {
    // Pile-up at the last column: no room left, the extra strike spoils it.
    card.dirty = true;
  };

  return {
    state() {
      return {
        column,
        columnOneBased: column + 1,
        selected,
        seq,
        nextId,
        hasCard: active !== null,
      };
    },
    current() { return active; },
    deckCards() { return cards.slice(); },
    scrapCards() { return scrap.slice(); },
    feed() { return fresh(); },
    newCard() { active = null; column = 0; return fresh(); },

    typeChar(ch) {
      const card = needActive();
      const key = oneKey(ch);
      if (column > LAST_COLUMN) throw new Error('card is full');
      if (column >= LAST_COLUMN && card.punches[column].length > 0) {
        pileUp(card);
        return card;
      }
      punchAt(card, column, key);
      if (column < LAST_COLUMN) column += 1;
      return card;
    },
    backspace() {
      const card = needActive();
      // A real card cannot be un-punched: the card is spoiled once the
      // operator backs up, even if no new character is typed.
      card.dirty = true;
      if (column > 0) column -= 1;
      return card;
    },
    skip(toCol) {
      needActive();
      const target = toCol === undefined ? LAST_COLUMN : toCol;
      if (!Number.isInteger(target) || target < 0 || target > LAST_COLUMN) {
        throw new Error(`column ${target} is outside 1..${CARD_COLUMNS}`);
      }
      column = target;
      return active;
    },
    dup(fromPrevCard) {
      const card = needActive();
      const source = fromPrevCard ?? cards[cards.length - 1];
      if (!source) throw new Error('no previous card to duplicate from');
      // DUP is one key depression too: it obeys the same single-character and
      // pile-up rules as typeChar, including over an already-punched column.
      const key = oneKey(source.text[column] ?? ' ');
      if (column >= LAST_COLUMN && card.punches[column].length > 0) {
        pileUp(card);
        return card;
      }
      punchAt(card, column, key);
      if (column < LAST_COLUMN) column += 1;
      return card;
    },
    release(options = {}) {
      const card = needActive();
      if (card.dirty && !options.keep) {
        scrap.push(copyCard(card, { id: nextId }));
        nextId += 1;
        seq += 1;
        const clean = createCard({
          id: nextId,
          text: card.text,
          sequence: card.sequence,
          createdAtSeq: seq,
        });
        nextId += 1;
        cards.push(clean);
        selected = cards.length - 1;
        active = null;
        column = 0;
        return clean;
      }
      cards.push(card);
      selected = cards.length - 1;
      active = null;
      column = 0;
      return card;
    },

    insert(card) {
      cards.push(createCard(card));
      selected = cards.length - 1;
      return cards[selected];
    },
    select(index) { needCard(index); selected = index; return cards[index]; },
    replace(card, index = selected) {
      needCard(index);
      cards[index] = createCard({ ...card, createdAtSeq: card.createdAtSeq ?? cards[index].createdAtSeq });
      return cards[index];
    },
    reorder(from, to) {
      needCard(from);
      needCard(to);
      const [card] = cards.splice(from, 1);
      cards.splice(to, 0, card);
      selected = to;
      return card;
    },
    delete(index = selected) {
      // splice() treats -1 as "last element", so validate before calling it.
      needCard(index);
      const [card] = cards.splice(index, 1);
      scrap.push(card);
      if (selected >= cards.length) selected = Math.max(0, cards.length - 1);
      return card;
    },
    restore(card, index) {
      const at = index === undefined ? cards.length : index;
      // Insertion may target one slot past the end, but never a negative,
      // fractional or far-out index: splice() would silently misplace it.
      if (!validIndex(at, true)) throw new Error(`no card slot at index ${at}`);
      const restored = createCard(card);
      cards.splice(at, 0, restored);
      const scrapIndex = scrap.findIndex((c) => c.id === restored.id);
      if (scrapIndex !== -1) scrap.splice(scrapIndex, 1);
      selected = at;
      return restored;
    },
    stats() {
      return {
        cardsInDeck: cards.length,
        totalPunched: cards.reduce((n, c) => n + c.punches.reduce((m, p) => m + p.length, 0), 0),
        totalDisposed: scrap.length,
        scrapCount: scrap.length,
      };
    },
  };
}

function diagnosticsForLine(line, lineNo, options) {
  const diagnostics = [];
  let text = line.replace(/^(\S*)\r$/, '$1');
  if (text.length > CARD_COLUMNS) {
    if (!options.truncate) {
      return [{
        code: 'line-too-long',
        line: lineNo,
        column: CARD_COLUMNS + 1,
        char: text[CARD_COLUMNS],
        message: `line has ${text.length} columns; the card holds ${CARD_COLUMNS}`,
      }];
    }
    text = text.slice(0, CARD_COLUMNS);
  }
  for (let i = 0; i < text.length; i += 1) {
    try {
      encodeChar(text[i], options);
    } catch {
      diagnostics.push({
        code: 'unsupported-char',
        line: lineNo,
        column: i + 1,
        char: text[i],
        message: `unsupported IBM 029 character: ${text[i]}`,
      });
    }
  }
  return diagnostics;
}

/** 80-column fixed-width lines, LF joined with one trailing LF. */
export function exportDeckText(cardList, options = {}) {
  const diagnostics = [];
  const lines = [];
  cardList.forEach((card, index) => {
    const line = (card.text ?? '').padEnd(CARD_COLUMNS, ' ');
    const found = diagnosticsForLine(line, index + 1, options);
    diagnostics.push(...found);
    lines.push(line.slice(0, CARD_COLUMNS));
  });
  if (diagnostics.length) {
    const err = new Error(`invalid deck: ${diagnostics.length} problem(s)`);
    err.diagnostics = diagnostics;
    throw err;
  }
  return lines.length ? `${lines.join('\n')}\n` : '';
}

/**
 * Parse a .deck (`cards-80`) text. Returns cards with a non-enumerable
 * `diagnostics` array. By default an invalid line throws with those
 * diagnostics attached, matching `exportDeckText`: silently dropping a line
 * would import a partial deck. `dryRun` collects diagnostics without throwing
 * (and without returning cards); `skipInvalid` explicitly drops bad lines.
 */
export function parseDeckText(text, options = {}) {
  if (typeof text !== 'string') throw new TypeError('parseDeckText expects a string');
  const body = text.replace(/\r\n/g, '\n');
  // Keep blank lines: filtering them would shift the reported line numbers
  // and card ids relative to the source text.
  const rawLines = body.split('\n');
  const diagnostics = [];
  const cards = [];
  rawLines.forEach((line, index) => {
    const lineNo = index + 1;
    // Blank lines are not cards, but they still occupy a source line number.
    if (line === '') return;
    const found = diagnosticsForLine(line, lineNo, options);
    diagnostics.push(...found);
    if (found.length) {
      if (!options.dryRun && !options.skipInvalid) {
        const err = new Error(`line ${lineNo}: ${found[0].message}`);
        err.diagnostics = found;
        throw err;
      }
      // dryRun and skipInvalid both leave the offending line out of the deck.
      return;
    }
    const bodyLine = line.replace(/\r$/, '').slice(0, CARD_COLUMNS).padEnd(CARD_COLUMNS, ' ');
    cards.push(createCard({ id: lineNo, text: bodyLine, createdAtSeq: lineNo }));
  });
  Object.defineProperty(cards, 'diagnostics', { value: diagnostics, enumerable: false });
  return cards;
}

const SNAPSHOT_VERSION = 1;

/** JSON snapshot of the whole session, including the scrap hopper. */
export function exportDeckJson(deck) {
  const state = deck.state();
  return JSON.stringify({
    version: SNAPSHOT_VERSION,
    seq: state.seq,
    nextId: state.nextId,
    selected: state.selected,
    cards: deck.deckCards(),
    scrap: deck.scrapCards(),
    active: deck.current(),
  });
}

/** Restore a session snapshot produced by `exportDeckJson`. */
export function importDeckJson(json) {
  let snapshot;
  try {
    snapshot = typeof json === 'string' ? JSON.parse(json) : json;
  } catch {
    throw new Error('invalid deck JSON');
  }
  if (!snapshot || snapshot.version !== SNAPSHOT_VERSION || !Array.isArray(snapshot.cards)) {
    throw new Error('unsupported deck JSON schema or version');
  }
  return createDeck(snapshot);
}
