#!/usr/bin/env node
// Headless-Chromium check of the punch-card room in the built static site (CDP, no packages).
//
//   python3 -m dmk web -o site
//   node tools/verify_web_punch.mjs [--site site] [--out DIR] [--chromium PATH] [--self-check]
//
// --self-check also serves deliberately broken copies of the room (in memory)
// and asserts each check reports the matching problem, so vacuous matchers fail.
// DMK_CHROMIUM selects the browser when --chromium is omitted.
// Opens punch/ from a local static server. It fails on any console error, uncaught
// exception, failed/4xx/5xx load or request to a foreign host, and on a broken
// keypunch, batch run, syntax diagnostic, step debugger, export or mobile layout.
// The page is driven only through real key/click events; the DOM is read back.
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, resolve, normalize, sep } from 'node:path';

const args = process.argv.slice(2);
const values = (n) => args.flatMap((a, i) => (a === n ? [args[i + 1]] : []));
const site = resolve(values('--site')[0] ?? 'site');
const outDir = resolve(values('--out')[0] ?? join(tmpdir(), 'dmk-verify-punch'));
const chromiumPath = values('--chromium')[0] ?? process.env.DMK_CHROMIUM ?? ['chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable']
  .map((n) => ['/usr/bin', '/usr/sbin', '/usr/local/bin'].map((d) => join(d, n)).find(existsSync)).find(Boolean);
// Self-check mode serves deliberately broken copies of the room and asserts that
// each corresponding check reports a problem. Without this, a vacuous matcher
// (e.g. a threshold that never fires) would pass silently.
const selfCheck = args.includes('--self-check');

const PAPER_W = 848;          // 2*28 + 132*6, from fanfold.js
const LINE_PX = 16;
const BAND_PX = 48;

const fail = (msg) => { throw new Error(msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const latin1 = (b64) => Buffer.from(b64, 'base64').toString('latin1');

if (!existsSync(join(site, 'punch', 'index.html'))) fail(`no built room at ${join(site, 'punch')} (run: python3 -m dmk web -o site)`);
if (!chromiumPath) fail('chromium not found; pass --chromium PATH');

// ---- local static server ----
// Optional in-memory overrides for --self-check: path (relative to site) -> new body.
const overrides = new Map();
const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.md': 'text/markdown' };
const server = createServer((req, res) => {
  const url = new URL(req.url, 'http://x');
  let p = normalize(decodeURIComponent(url.pathname));
  if (p.endsWith('/')) p += 'index.html';
  const file = join(site, p);
  if (!file.startsWith(site + sep) || !existsSync(file) || !statSync(file).isFile()) { res.writeHead(404); res.end('not found'); return; }
  const key = p.replace(/^[/\\]+/, '');
  const body = overrides.get(key) ?? readFileSync(file);
  res.writeHead(200, { 'content-type': MIME[extname(file)] ?? 'application/octet-stream', 'cache-control': 'no-store' });
  res.end(body);
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const origin = `127.0.0.1:${server.address().port}`;

// ---- chromium + minimal CDP client ----
const profile = mkdtempSync(join(tmpdir(), 'dmk-chromium-punch-'));
const chrome = spawn(chromiumPath, ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run', '--mute-audio',
  '--disable-extensions', '--disable-sync', '--disable-background-networking', '--remote-debugging-port=0',
  `--user-data-dir=${profile}`, '--window-size=1280,900', 'about:blank'], { stdio: 'ignore' });
const cleanup = () => { try { chrome.kill('SIGKILL'); } catch {} try { server.close(); } catch {} };
async function finish() {
  cleanup();
  if (chrome.exitCode === null) await Promise.race([new Promise((r) => chrome.once('exit', r)), sleep(2000)]);
  try { rmSync(profile, { recursive: true, force: true }); } catch {}
}
process.on('exit', cleanup);

async function debuggerPort() {
  const f = join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 100; i++) { if (existsSync(f)) return Number(readFileSync(f, 'utf8').split('\n')[0]); await sleep(100); }
  return fail('chromium did not start');
}

class Cdp {
  constructor(url) { this.id = 0; this.pending = new Map(); this.handlers = []; this.ws = new WebSocket(url); }
  async open() {
    await new Promise((res, rej) => { this.ws.onopen = res; this.ws.onerror = () => rej(new Error('devtools socket failed')); });
    this.ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { res, rej } = this.pending.get(msg.id); this.pending.delete(msg.id);
        msg.error ? rej(new Error(`${msg.error.message}`)) : res(msg.result);
      } else if (msg.method) for (const h of this.handlers) h(msg.method, msg.params);
    };
  }
  send(method, params = {}) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((res, rej) => this.pending.set(id, { res, rej }));
  }
  on(h) { this.handlers.push(h); }
  async eval(expression) {
    // Runtime.evaluate is the CDP facility used to drive/read the local test page;
    // every expression below is a literal built by this script, never user input.
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) fail('in-page evaluation failed: ' + (r.exceptionDetails.exception?.description ?? r.exceptionDetails.text));
    return r.result.value;
  }
  close() { this.ws.close(); }
}

async function typeKeys(cdp, text) {
  for (const ch of text) {
    const code = ch === ' ' ? 'Space' : /^[A-Z0-9]$/.test(ch) ? `Key${ch}` : 'Digit0';
    const key = ch === ' ' ? ' ' : ch;
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, text: ch });
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key, code });
  }
}
async function click(cdp, selector) {
  const ok = await cdp.eval(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); if (!e) return false; e.click(); return true; })()`);
  if (!ok) fail(`no element for ${selector}`);
}
async function waitFor(cdp, expression, ms = 4000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    if (await cdp.eval(expression)) return true;
    await sleep(50);
  }
  return false;
}

// Read-only page helpers installed after load (never drive the room).
const PAGE = `(() => {
  const $ = (id) => document.getElementById(id);
  // Capture Blob URLs handed to detached download links, so exports can be read back.
  const blobs = new Map();
  const makeUrl = URL.createObjectURL.bind(URL);
  URL.createObjectURL = (blob) => { const u = makeUrl(blob); blobs.set(u, blob); return u; };
  window.__v = {
    state: () => window.__dmkPunch.state,
    holes: () => document.querySelectorAll('#card-view .punch-hole').length,
    pointer: () => Number(document.querySelector('#card-view .punch-pointer')?.dataset.col ?? 0),
    col: () => $('col-readout').textContent,
    condition: () => $('condition-readout').textContent,
    disposed: () => Number($('stat-disposed').textContent),
    deckCount: () => Number($('stat-deck').textContent),
    rc: () => $('rc-readout').textContent,
    steps: () => Number($('step-counter').textContent.replace(/\\D/g, '')),
    debugCard: () => $('debug-card-readout').textContent,
    diagnostics: () => $('diagnostics').textContent,
    lines: () => window.__dmkPunch.state.printout.map((r) => r.text),
    pending: () => document.querySelectorAll('.speed-btn[aria-pressed="true"]').length,
    setSample: (id) => { $('sample-select').value = id; return $('sample-select').value === id; },
    blobs: async () => {
      const out = {};
      for (const [url, blob] of blobs) {
        const bytes = new Uint8Array(await blob.arrayBuffer());
        let bin = ''; for (const b of bytes) bin += String.fromCharCode(b);
        out[url] = { b64: btoa(bin), size: bytes.length };
      }
      return out;
    },
    clearBlobs: () => blobs.clear(),
    decodePng: async (b64) => {
      const bin = atob(b64); const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
      const bmp = await createImageBitmap(new Blob([bytes], { type: 'image/png' }));
      const c = document.createElement('canvas'); c.width = bmp.width; c.height = bmp.height;
      const ctx = c.getContext('2d'); ctx.drawImage(bmp, 0, 0);
      const px = ctx.getImageData(0, 0, c.width, c.height).data;
      let dark = 0; for (let i = 0; i < px.length; i += 4) if (px[i] < 120) dark++;
      return { width: bmp.width, height: bmp.height, dark, corner: [px[0], px[1], px[2]] };
    },
    transitions: () => [...document.querySelectorAll('#card-view svg, #fanfold-canvas, .feed-indicator, .keyboard button')]
      .flatMap((e) => e.getAnimations()).map((a) => a.constructor.name),
    liveTransition: () => getComputedStyle(document.querySelector('.keyboard button')).transitionDuration,
    overflow: () => {
      const de = document.documentElement;
      const wide = [...document.querySelectorAll('body *')].filter((e) => {
        const r = e.getBoundingClientRect();
        return r.width > 0 && r.right > de.clientWidth + 1 && !e.closest('.card-stage, .fanfold-viewport, textarea, pre');
      }).map((e) => { const r = e.getBoundingClientRect(); return { tag: e.tagName, cls: e.className, right: Math.round(r.right) }; });
      return { scrollWidth: de.scrollWidth, clientWidth: de.clientWidth, wide };
    },
  };
  return true;
})()`;

async function openRoom(browserPort, problems, { reducedMotion = false, width = 1280, height = 900 } = {}) {
  const target = await (await fetch(`http://127.0.0.1:${browserPort}/json/new?about:blank`, { method: 'PUT' })).json();
  const cdp = new Cdp(target.webSocketDebuggerUrl);
  await cdp.open();
  cdp.on((method, p) => {
    if (method === 'Runtime.consoleAPICalled' && (p.type === 'error' || p.type === 'assert'))
      problems.push('console.' + p.type + ': ' + p.args.map((a) => a.value ?? a.description ?? '').join(' '));
    else if (method === 'Runtime.exceptionThrown')
      problems.push('uncaught exception: ' + (p.exceptionDetails.exception?.description ?? p.exceptionDetails.text));
    else if (method === 'Log.entryAdded' && p.entry.level === 'error')
      problems.push('browser log error: ' + p.entry.text + (p.entry.url ? ' ' + p.entry.url : ''));
    else if (method === 'Network.requestWillBeSent' || method === 'Network.webSocketCreated') {
      const u = new URL(p.request?.url ?? p.url);
      if (/^(https?|wss?):$/.test(u.protocol) && u.host !== origin) problems.push('network request to foreign host: ' + u.href);
    } else if (method === 'Network.responseReceived' && p.response.status >= 400) problems.push(`HTTP ${p.response.status}: ${p.response.url}`);
    else if (method === 'Network.loadingFailed') problems.push('load failed: ' + (p.errorText ?? ''));
  });
  for (const d of ['Runtime', 'Log', 'Network', 'Page']) await cdp.send(d + '.enable');
  await cdp.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 500 });
  await cdp.send('Emulation.setFocusEmulationEnabled', { enabled: true });
  await cdp.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: reducedMotion ? 'reduce' : 'no-preference' }] });
  await cdp.send('Page.navigate', { url: `http://${origin}/punch/` });
  if (!(await waitFor(cdp, 'Boolean(window.__dmkPunch)'))) fail('the room did not start (window.__dmkPunch missing)');
  await cdp.eval(PAGE);
  return { cdp, target };
}
async function closeRoom(browserPort, cdp, target) {
  cdp.close();
  await fetch(`http://127.0.0.1:${browserPort}/json/close/${target.id}`).catch(() => {});
}
async function shot(cdp, name) {
  const r = await cdp.send('Page.captureScreenshot', { format: 'png' });
  const file = join(outDir, `punch_${name}.png`);
  writeFileSync(file, Buffer.from(r.data, 'base64'));
  return file;
}

// Independent PDF reader: cross-reference integrity plus expected output lines.
function readPdf(text, problems) {
  if (!text.startsWith('%PDF-1.4')) problems.push('PDF: no %PDF-1.4 header');
  if (!text.includes('/MediaBox [0 0 792 612]')) problems.push('PDF: no landscape 792 612 MediaBox');
  const start = Number(text.match(/startxref\n(\d+)\n%%EOF\n$/)?.[1]);
  if (text.slice(start, start + 4) !== 'xref') { problems.push('PDF: startxref does not point at xref'); return []; }
  const m = text.slice(start).match(/^xref\n0 (\d+)\n((?:\d{10} \d{5} [nf] \n)+)trailer/);
  if (!m) { problems.push('PDF: malformed xref table'); return []; }
  const entries = m[2].match(/[\s\S]{20}/g);
  entries.slice(1).forEach((e, i) => { if (!text.startsWith(`${i + 1} 0 obj\n`, Number(e.slice(0, 10)))) problems.push(`PDF: xref entry ${i + 1} is wrong`); });
  if (Number(m[1]) !== entries.length) problems.push('PDF: xref size mismatch');
  if (!/\/BaseFont \/Courier\b/.test(text)) problems.push('PDF: font is not Courier');
  return [...text.matchAll(/BT\n([\s\S]*?)\nET/g)].map((b) =>
    [...b[1].matchAll(/Tm \((.*?)\) Tj/g)].map((g) => g[1]).join(''));
}

async function loadAndRun(cdp, problems, sample) {
  if (!(await cdp.eval(`__v.setSample(${JSON.stringify(sample)})`))) problems.push(`no ${sample} in the sample selector`);
  await click(cdp, '#sample-load');
  await sleep(100);
  await click(cdp, '[data-speed="instant"]');
  await click(cdp, '#submit-job');
  await click(cdp, '#job-run');
  if (!(await waitFor(cdp, '__v.rc() === "RC=0000"'))) problems.push(`${sample}: RC is ${await cdp.eval('__v.rc()')}, expected RC=0000`);
  await sleep(200);
  const st = await cdp.eval('({ lines: __v.lines(), rc: __v.rc(), status: __v.state().jobStatus })');
  if (st.rc !== 'RC=0000') problems.push(`${sample}: final RC ${st.rc}`);
  return st;
}

async function checkKeypunch(browserPort, info, problems) {
  const { cdp, target } = await openRoom(browserPort, problems);
  // 1. Initial render: card graphic, 029 keyboard, sample selector.
  info.initial = await cdp.eval(`({
    cardStage: Boolean(document.querySelector('#card-stage')),
    keys: document.querySelectorAll('#keyboard button[data-key]').length,
    samples: document.querySelectorAll('#sample-select option').length,
    fanfold: Boolean(document.querySelector('#fanfold-canvas')),
  })`);
  if (!(await cdp.eval('Boolean(document.querySelector("#stage-empty"))'))) problems.push('initial render: no empty card stage message');
  if (info.initial.keys < 40) problems.push(`029 keyboard has only ${info.initial.keys} keys`);
  if (info.initial.samples < 5) problems.push(`sample selector has only ${info.initial.samples} entries`);
  if (!info.initial.fanfold) problems.push('initial render: no 132-column fanfold canvas');

  // 2. Typing advances the column and punches holes; backspace marks the card dirty.
  await click(cdp, '[data-action="feed"]');
  await typeKeys(cdp, 'HELLO');
  const card = await cdp.eval('({ col: __v.col(), pointer: __v.pointer(), holes: __v.holes(), condition: __v.condition() })');
  info.typed = card;
  if (!/COL 06\/80/.test(card.col)) problems.push(`typing five characters gave ${card.col}, expected COL 06/80`);
  if (card.pointer !== 6) problems.push(`the column pointer is ${card.pointer}, expected 6`);
  if (card.holes < 10) problems.push(`only ${card.holes} holes were punched for HELLO`);
  if (card.condition !== 'CLEAN') problems.push(`a clean card reads ${card.condition}`);
  const before = await cdp.eval('__v.disposed()');
  await click(cdp, '[data-action="backspace"]');
  if ((await cdp.eval('__v.condition()')) !== 'SPOILED') problems.push('backspace did not mark the card SPOILED');
  await click(cdp, '[data-action="release"]');
  const after = await cdp.eval('__v.disposed()');
  info.scrap = { before, after };
  if (after !== before + 1) problems.push(`releasing a dirty card changed Disposed from ${before} to ${after}`);

  // 3. Initial card graphic must exist once a card is fed (also checked after typing).
  if ((await cdp.eval('__v.holes()')) !== 0) problems.push('no card in the punch after releasing the spoiled card');

  // 4. Sample decks at instant speed.
  const hello = await loadAndRun(cdp, problems, 'HELLO');
  info.hello = { rc: hello.rc, lines: hello.lines };
  for (const want of ['FORTRAN IV BATCH SYSTEM', '6 TIMES 7 IS  42', '22 DIVIDED BY 7 IS 3.14', 'ANSWERS:   42 AND  3.14'])
    if (!hello.lines.some((l) => l.includes(want))) problems.push(`HELLO: missing output line ${JSON.stringify(want)}`);
  const payroll = await loadAndRun(cdp, problems, 'PAYROLL');
  info.payroll = { rc: payroll.rc, lines: payroll.lines };
  for (const want of ['EMPLOYEE PAYROLL REPORT', '1001    40  12.50   500.00', '1002    35  15.00   525.00',
    '1003    20   9.75   195.00', 'TOTAL EMPLOYEES   3', 'TOTAL PAY     1220.00'])
    if (!payroll.lines.some((l) => l.includes(want))) problems.push(`PAYROLL: missing output line ${JSON.stringify(want)}`);

  // 5. Syntax error: structured CARD/COL diagnostics, no uncaught exception.
  await cdp.eval("document.getElementById('mode-editor').click(), true");
  await cdp.eval(`(() => { const t = document.getElementById('source-editor'); t.value = '      XNOT A STATEMENT'; t.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  await click(cdp, '#submit-job');
  await sleep(150);
  const diag = await cdp.eval('({ diagnostics: __v.diagnostics(), rc: __v.rc(), status: __v.state().jobStatus })');
  info.syntax = diag;
  if (!/CARD \d+ COL \d+:/.test(diag.diagnostics)) problems.push(`syntax error lacks structured CARD/COL diagnostics: ${JSON.stringify(diag.diagnostics)}`);
  if (diag.rc !== 'RC=0008') problems.push(`syntax error gave ${diag.rc}, expected RC=0008`);

  // 6. Step debugger on a small deck.
  await cdp.eval("document.getElementById('mode-keypunch').click(), true");
  const stepsBefore = await cdp.eval('__v.steps()');
  await loadStepDeck(cdp);
  await click(cdp, '#submit-job');
  const s0 = await cdp.eval('({ steps: __v.steps(), card: __v.debugCard() })');
  await click(cdp, '#job-step');
  const s1 = await cdp.eval('({ steps: __v.steps(), card: __v.debugCard() })');
  await click(cdp, '#job-step');
  const s2 = await cdp.eval('({ steps: __v.steps(), card: __v.debugCard() })');
  info.step = { before: stepsBefore, s0, s1, s2 };
  const d = await cdp.eval('({ diagnostics: __v.diagnostics(), msg: document.getElementById("deck-message").textContent, status: __v.state().jobStatus, cards: __v.state().cards.map(c => c.text.slice(0, 24)) })');
  info.step.deck = d;
  if (!/paused/.test(d.status)) problems.push(`step deck did not compile: ${JSON.stringify(d)}`);
  if (!(s1.steps > s0.steps && s2.steps > s1.steps)) problems.push(`Step did not advance steps: ${JSON.stringify([s0, s1, s2])}`);
  if (!/CARD \d+/.test(s1.card)) problems.push(`Step did not show a current card: ${s1.card}`);

  info.screenshot = await shot(cdp, 'desktop');
  await closeRoom(browserPort, cdp, target);
}

async function loadStepDeck(cdp) {
  // Load a tiny original deck through the sample-select path by importing .deck text.
  // The editor mode re-punches whatever the textarea holds, so use it as the input.
  await cdp.eval("document.getElementById('mode-editor').click(), true");
  const lines = [
    '      PROGRAM STEP', '      I=1', '      J=2', '      WRITE(6,100) I,J', '  100 FORMAT(\' \',I3,I3)', '      END',
  ].map((s, i) => s.padEnd(72, ' ') + String(i + 1).padStart(8, '0'));
  const payload = JSON.stringify(lines.join('\n') + '\n');
  await cdp.eval(`(() => { const t = document.getElementById('source-editor'); t.value = ${payload}; t.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  await cdp.eval("document.getElementById('mode-keypunch').click(), true");
}

async function checkExports(browserPort, info, problems) {
  const { cdp, target } = await openRoom(browserPort, problems);
  await loadAndRun(cdp, problems, 'HELLO');
  const expected = await cdp.eval('__v.lines()');
  if (!expected.length) problems.push('exports: no printout to tear off');
  const payloads = {};
  for (const kind of ['txt', 'png', 'pdf']) {
    await cdp.eval('__v.clearBlobs(), true');
    await click(cdp, `#export-${kind}`);
    await sleep(100);
    payloads[kind] = await cdp.eval('__v.blobs()');
  }
  // Deck export too.
  await cdp.eval('__v.clearBlobs(), true');
  await click(cdp, '#deck-export');
  await sleep(100);
  payloads.deck = await cdp.eval('__v.blobs()');
  const txt = Object.values(payloads.txt)[0];
  const png = Object.values(payloads.png)[0];
  const pdf = Object.values(payloads.pdf)[0];
  const deck = Object.values(payloads.deck)[0];
  info.exports = { kinds: Object.keys(payloads), sizes: Object.fromEntries(Object.entries({ txt, png, pdf, deck }).map(([k, v]) => [k, v?.size])) };
  if (!txt || !png || !pdf || !deck) { problems.push('exports: a download was not offered'); }
  if (txt) {
    const text = latin1(txt.b64);
    info.exports.txt = text;
    for (const line of expected) if (!text.includes(line.trim())) problems.push(`.txt export is missing ${JSON.stringify(line.trim())}`);
  }
  if (png) {
    const bytes = Buffer.from(png.b64, 'base64');
    writeFileSync(join(outDir, 'punch_export.png'), bytes);
    if (bytes.subarray(0, 8).toString('hex') !== '89504e470d0a1a0a') problems.push('.png export has no PNG signature');
    const dec = await cdp.eval(`__v.decodePng(${JSON.stringify(png.b64)})`);
    const h = expected.length * LINE_PX + 2 * BAND_PX;
    info.exports.png = { width: dec.width, height: dec.height, dark: dec.dark };
    if (dec.width !== PAPER_W || dec.height !== h) problems.push(`.png export decodes at ${dec.width}x${dec.height}, expected ${PAPER_W}x${h}`);
    if (dec.dark < 50) problems.push(`.png export has too little ink (${dec.dark} dark pixels)`);
  }
  if (pdf) {
    const text = latin1(pdf.b64);
    writeFileSync(join(outDir, 'punch_export.pdf'), bytesFrom(pdf.b64));
    const lines = readPdf(text, problems);
    info.exports.pdf = { objects: lines.length, bytes: text.length };
    for (const line of expected) if (!lines.some((o) => o.includes(line.trim()))) problems.push(`.pdf export is missing ${JSON.stringify(line.trim())}`);
  }
  if (deck) {
    const text = latin1(deck.b64);
    const lines = text.trimEnd().split('\n');
    info.exports.deck = { lines: lines.length, widths: [...new Set(lines.map((l) => l.length))] };
    if (!lines.every((l) => l.length === 80)) problems.push(`.deck export does not hold 80-column lines: ${JSON.stringify(info.exports.deck.widths)}`);
  }
  await closeRoom(browserPort, cdp, target);
}
const bytesFrom = (b64) => Buffer.from(b64, 'base64');

async function checkLayout(browserPort, info, problems) {
  const { cdp, target } = await openRoom(browserPort, problems, { width: 390, height: 844 });
  await sleep(200);
  info.mobile = await cdp.eval('__v.overflow()');
  info.mobile_shot = await shot(cdp, 'mobile');
  // Control: with motion allowed the keyboard must have a real CSS transition,
  // otherwise the reduced-motion assertion below proves nothing.
  info.liveTransition = await cdp.eval('__v.liveTransition()');
  if (info.liveTransition === '0s') problems.push('control: no CSS transition with motion allowed');
  if (info.mobile.scrollWidth > info.mobile.clientWidth + 1)
    problems.push(`narrow viewport overflows horizontally: ${info.mobile.scrollWidth} > ${info.mobile.clientWidth}`);
  if (info.mobile.wide.length) problems.push(`narrow viewport overflow outside scrollable stages: ${JSON.stringify(info.mobile.wide.slice(0, 4))}`);
  await closeRoom(browserPort, cdp, target);

  const reduced = await openRoom(browserPort, problems, { reducedMotion: true });
  await sleep(200);
  info.reduced = {
    matches: await reduced.cdp.eval("matchMedia('(prefers-reduced-motion: reduce)').matches"),
    animations: await reduced.cdp.eval('__v.transitions()'),
    cardTransition: await reduced.cdp.eval('__v.liveTransition()'),
  };
  if (!info.reduced.matches) problems.push('prefers-reduced-motion did not emulate');
  if (info.reduced.animations.length) problems.push(`reduced motion still ran animations: ${JSON.stringify(info.reduced.animations)}`);
  if (info.reduced.cardTransition !== '0s') problems.push(`reduced motion card transition is ${info.reduced.cardTransition}`);
  await closeRoom(browserPort, reduced.cdp, reduced.target);
}

// ---- negative controls: prove each assertion class actually bites ----
// Every mutation MUST change the served file (asserted) and MUST make the
// matching check report a problem whose text contains the marker.
function mutated(file, pairs) {
  let text = readFileSync(join(site, file), 'utf8');
  for (const [from, to] of pairs) {
    if (!text.includes(from)) fail(`self-check mutation for ${file} did not match: ${from}`);
    text = text.replace(from, to);
  }
  return text;
}
const MUTATIONS = [
  { name: 'keypunch typing', file: 'punch/room.js', check: 'keypunch', marker: 'COL 06/80',
    body: () => mutated('punch/room.js', [['  function pressKey(ch) {', '  function pressKey(ch) { return; // SELF-CHECK']]) },
  { name: 'batch return code', file: 'punch/room-model.js', check: 'keypunch', marker: 'expected RC=0000',
    body: () => mutated('punch/room-model.js', [['    returnCode = state.returnCode;', '    returnCode = 8; // SELF-CHECK']]) },
  { name: 'syntax diagnostics', file: 'punch/room-model.js', check: 'keypunch', marker: 'structured CARD/COL diagnostics',
    body: () => mutated('punch/room-model.js', [["  const notes = (result?.diagnostics ?? []).map((d) =>", "  return 'No diagnostics.'; // SELF-CHECK\n  const notes = (result?.diagnostics ?? []).map((d) =>"]]) },
  { name: 'step debugger', file: 'punch/room-model.js', check: 'keypunch', marker: 'Step did not advance steps',
    body: () => mutated('punch/room-model.js', [["  function step() {\n    if (!debuggerJob)", "  function step() {\n    if (debuggerJob) return debuggerJob.state(); // SELF-CHECK\n    if (!debuggerJob)"]]) },
  { name: 'exports', file: 'punch/room.js', check: 'exports', marker: 'a download was not offered',
    body: () => mutated('punch/room.js', [["$(`export-${kind}`).addEventListener('click', () => exportPrintout(kind));", "$(`export-${kind}`).addEventListener('click', () => {}); // SELF-CHECK"]]) },
  { name: 'mobile overflow', file: 'punch/punch.css', check: 'layout', marker: 'overflows horizontally',
    body: () => mutated('punch/punch.css', [['@media (prefers-reduced-motion: reduce)', "body { min-width: 900px !important; } /* SELF-CHECK */\n@media (prefers-reduced-motion: reduce)"]]) },
  { name: 'reduced motion', file: 'punch/punch.css', check: 'layout', marker: 'reduced motion card transition',
    body: () => mutated('punch/punch.css', [['@media (prefers-reduced-motion: reduce) {\n  *, *::before, *::after { transition: none !important; animation: none !important; }\n}', '/* SELF-CHECK: reduced-motion rule removed */']]) },
];

async function runSelfChecks(browserPort) {
  const results = [];
  for (const m of MUTATIONS) {
    const problems = [];
    overrides.set(m.file, m.body());
    const info = {};
    try {
      if (m.check === 'exports') await checkExports(browserPort, info, problems);
      else if (m.check === 'keypunch') await checkKeypunch(browserPort, info, problems);
      else await checkLayout(browserPort, info, problems);
    } finally { overrides.delete(m.file); }
    const hit = problems.some((p) => p.includes(m.marker));
    results.push({ name: m.name, detected: hit, marker: m.marker, problems: problems.slice(0, 3),
      observed: { diagnostics: info.syntax?.diagnostics, col: info.typed?.col, exports: info.exports?.kinds,
        mobile: info.mobile?.scrollWidth, cardTransition: info.reduced?.cardTransition } });
    if (!hit) fail(`self-check: ${m.name} mutation was not detected (expected ${JSON.stringify(m.marker)}, saw ${JSON.stringify(problems.slice(0, 3))}; observed ${JSON.stringify(results.at(-1).observed)})`);
  }
  infoSelfCheck.push(...results);
}
const infoSelfCheck = [];

mkdirSync(outDir, { recursive: true });
let failed = false;
try {
  const port = await debuggerPort();
  const info = {};
  const problems = [];
  await Promise.race([
    (async () => { await checkKeypunch(port, info, problems); await checkExports(port, info, problems); await checkLayout(port, info, problems); })(),
    sleep(120000).then(() => fail('timed out')),
  ]);
  console.log('== punch/');
  console.log('  ' + JSON.stringify(info));
  if (problems.length) { failed = true; for (const p of problems) console.log('  FAIL: ' + p); } else console.log('  PASS');
  if (selfCheck) {
    await Promise.race([runSelfChecks(port), sleep(180000).then(() => fail('self-check timed out'))]);
    console.log('== punch/ negative controls');
    for (const r of infoSelfCheck) console.log(`  ${r.detected ? 'BITES' : 'VACUOUS'} ${r.name}`);
    console.log(`  ${infoSelfCheck.length} mutations, all detected`);
  }
} catch (err) {
  failed = true;
  console.log('FAIL: ' + err.message);
}
await finish();
console.log(failed ? 'verify_web_punch: FAILED' : 'verify_web_punch: all checks passed');
process.exit(failed ? 1 : 0);
