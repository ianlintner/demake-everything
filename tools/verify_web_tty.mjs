#!/usr/bin/env node
// Headless-Chromium check of the teleprinter room in the built static site (DevTools protocol, no packages).
//
//   python3 -m dmk web -o site
//   node tools/verify_web_tty.mjs [--site site] [--out DIR] [--chromium PATH]
//
// Opens tty/ from a local static server and fails on:
//   - a console error, an uncaught exception, a failed or 4xx/5xx load, or any request to another host;
//   - 20 typed characters at 1x not taking 2 s within 10 percent (and 3x not taking about a third of it);
//   - the paper not feeding one line per Enter, or not scrolling old lines out above the tear bar;
//   - the drawn glyphs not matching the core's paper view;
//   - scrollback (D7): wheel and drag not reading the roll back within its limits, or new output not snapping it
//     back to the print line;
//   - tear-off (D8): the text download not equal to the expected transcript, the PNG not decoding at the expected
//     size, the PDF not holding the expected lines or not having a valid cross-reference table, or the roll not
//     continuing from the tear;
//   - local echo (D19): typed text not printing through the core; the demo tape not printing its golden transcript at
//     instant speed (tests/fixtures/tty/demo-tape.txt) or not stopping when asked;
//   - paper-out and jam (D9): either switched on at load, a stop that loses characters, or a stop that does not release
//     on a new roll or a cleared jam;
//   - the built hub's link to the room not opening the room;
//   - with `prefers-reduced-motion: reduce` emulated, the head animating (a CSS transition running or the
//     head seen between two cells); without it, the head never animating (the control: the check must bite).
// The page is driven only through key and click events; the DOM is read back to judge the result.
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, resolve, normalize, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

// Resolve a browser from the environment/PATH or a Playwright browser directory
// (built-in node:fs only). Mirrors tests/browser/test_wiki.mjs findChromium().
function findChromium() {
  const existsAndIsFile = (p) => {
    if (!p || !existsSync(p)) return false;
    try { realpathSync(p); } catch { return false; }
    try { const st = statSync(p); return st.isFile() && (st.mode & 0o111) !== 0; } catch { return false; }
  };
  const explicit = process.env.DMK_CHROMIUM;
  if (explicit && existsAndIsFile(explicit)) return explicit;
  const names = ['chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable'];
  const dirs = [...(process.env.PATH ? process.env.PATH.split(':') : []), '/usr/bin', '/usr/sbin', '/usr/local/bin'];
  for (const name of names) for (const dir of dirs) { const p = join(dir, name); if (existsAndIsFile(p)) return p; }
  const pwRoot = process.env.PLAYWRIGHT_BROWSERS_PATH || '/opt/playwright';
  try { if (!statSync(pwRoot).isDirectory()) return null; } catch { return null; }
  const subdirs = readdirSync(pwRoot)
    .filter((d) => /^chromium(?:_headless_shell)?-\d+$/.test(d))
    .sort((a, b) => Number(b.split('-').pop()) - Number(a.split('-').pop()) || b.localeCompare(a));
  const candidates = subdirs.flatMap((sub) => [
    join(pwRoot, sub, 'chrome-linux64', 'chrome'),
    join(pwRoot, sub, 'chrome-headless-shell-linux64', 'chrome-headless-shell'),
  ]);
  for (const p of candidates) if (existsAndIsFile(p)) return p;
  return null;
}

const args = process.argv.slice(2);
const values = (n) => args.flatMap((a, i) => (a === n ? [args[i + 1]] : []));
const site = resolve(values('--site')[0] ?? 'site');
const outDir = resolve(values('--out')[0] ?? join(tmpdir(), 'dmk-verify-tty'));
const chromiumPath = values('--chromium')[0] ?? findChromium();

const TWENTY = 'ABCDEFGHIJKLMNOPQRST';
const TOLERANCE = 0.10;       // 20 characters at 1x: 2000 ms within 10 percent
const CELL_PX = 10;           // --cw in room.css

const fail = (msg) => { throw new Error(msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

if (!existsSync(join(site, 'tty', 'index.html'))) fail(`no built room at ${join(site, 'tty')} (run: python3 -m dmk web -o site)`);
if (!chromiumPath) fail('chromium not found; pass --chromium PATH');

// ---- local static server ----
const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.md': 'text/markdown', '.wasm': 'application/wasm' };
const server = createServer((req, res) => {
  const url = new URL(req.url, 'http://x');
  let p = normalize(decodeURIComponent(url.pathname));
  if (p.endsWith('/')) p += 'index.html';
  const file = join(site, p);
  if (!file.startsWith(site + sep) || !existsSync(file) || !statSync(file).isFile()) { res.writeHead(404); res.end('not found'); return; }
  res.writeHead(200, { 'content-type': MIME[extname(file)] ?? 'application/octet-stream', 'cache-control': 'no-store' });
  res.end(readFileSync(file));
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const origin = `127.0.0.1:${server.address().port}`;

// ---- chromium + minimal CDP client ----
const profile = mkdtempSync(join(tmpdir(), 'dmk-chromium-tty-'));
const chrome = spawn(chromiumPath, ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run', '--mute-audio',
  '--disable-extensions', '--disable-sync', '--disable-background-networking', '--remote-debugging-port=0',
  `--user-data-dir=${profile}`, '--window-size=1280,900', 'about:blank'], { stdio: 'ignore' });
const cleanup = () => { try { chrome.kill('SIGKILL'); } catch {} try { server.close(); } catch {} try { rmSync(profile, { recursive: true, force: true }); } catch {} };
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
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) fail('in-page evaluation failed: ' + (r.exceptionDetails.exception?.description ?? r.exceptionDetails.text));
    return r.result.value;
  }
  close() { this.ws.close(); }
}

// Real key events: a printable key carries its text, which the page receives as an input event.
async function typeKeys(cdp, text) {
  for (const ch of text) {
    const code = ch === ' ' ? 'Space' : `Key${ch.toUpperCase()}`;
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: ch, code, text: ch });
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: ch, code });
  }
}
async function pressEnter(cdp, n = 1) {
  const key = { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 };
  for (let i = 0; i < n; i++) {
    await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...key, text: '\r' });
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...key });
  }
}

// In-page readers. They never drive the room.
const PAGE = `(() => {
  const $ = (id) => document.getElementById(id);
  window.__v = {
    printed: () => Number($('paper').dataset.printed),
    fed: () => Number($('paper').dataset.linesFed),
    // Resolve with the time of the first input event and the time the n-th character was drawn.
    arm: (target) => new Promise((resolve) => {
      let t0 = null;
      $('keys').addEventListener('input', () => { if (t0 === null) t0 = performance.now(); }, { capture: true, once: false });
      const base = Number($('paper').dataset.printed);
      const poll = () => {
        if (Number($('paper').dataset.printed) - base >= target) resolve({ t0, t1: performance.now() });
        else requestAnimationFrame(poll);
      };
      requestAnimationFrame(poll);
    }),
    paperGeometry: () => {
      const vp = $('paper').getBoundingClientRect();
      const rows = [...document.querySelectorAll('#paper-lines .line')].map((l) => l.getBoundingClientRect());
      const bar = $('tear-bar').getBoundingClientRect();
      return { vpTop: vp.top, vpBottom: vp.bottom, barTop: bar.top, barBottom: bar.bottom, barVisible: bar.height > 0,
        rowCount: rows.length, firstTop: rows[0]?.top ?? null, lastBottom: rows.at(-1)?.bottom ?? null,
        hidden: rows.filter((r) => r.bottom <= vp.top + 1).length };
    },
    glyphs: () => document.querySelectorAll('#paper-lines .glyph').length,
    coreGlyphs: () => {
      const first = Number(document.querySelector('#paper-lines .line').dataset.line);
      const rows = window.dmkTty.tty.paper().slice(first);
      return rows.reduce((n, row) => n + row.cells.reduce((m, cell) => m + cell.length, 0), 0);
    },
    inkStyles: () => [...document.querySelectorAll('#paper-lines .glyph')].map((g) => ({ o: g.style.opacity, t: g.style.transform })),
    meter: () => Number($('ribbon-meter').value),
    // Watch the head on every frame for ms: running CSS animations, and positions between two cells.
    watchHead: (ms) => new Promise((resolve) => {
      const head = $('head'); const t0 = performance.now();
      let maxAnimations = 0; let between = 0; let frames = 0; let duration = '';
      const tick = () => {
        frames++;
        maxAnimations = Math.max(maxAnimations, head.getAnimations().length);
        const x = head.getBoundingClientRect().left - $('paper').getBoundingClientRect().left - 20;
        const r = x / ${CELL_PX};
        if (Math.abs(r - Math.round(r)) > 0.02) between++;
        duration = getComputedStyle(head).transitionDuration;
        if (performance.now() - t0 >= ms) resolve({ maxAnimations, between, frames, lastTransitionDuration: duration, reduced: matchMedia('(prefers-reduced-motion: reduce)').matches });
        else requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    }),
    scroll: () => Number($('paper').dataset.scroll),
    rollTop: () => $('paper-lines').getBoundingClientRect().bottom - $('paper').getBoundingClientRect().bottom,
    centre: () => { const r = $('paper').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; },
    domLines: () => [...document.querySelectorAll('#paper-lines .line')].map((l) => Number(l.dataset.line)),
    tornAt: () => Number($('paper').dataset.tornAt),
    // The three offered downloads, read back through their object URLs (so the Blob is what a click saves).
    downloads: async () => {
      const out = {};
      for (const a of document.querySelectorAll('#torn-links a')) {
        const bytes = new Uint8Array(await (await fetch(a.href)).arrayBuffer());
        let bin = ''; for (const b of bytes) bin += String.fromCharCode(b);
        out[a.dataset.kind] = { b64: btoa(bin), name: a.download, href: a.href.slice(0, 5) };
      }
      return out;
    },
    decodePng: async (b64) => {
      const bin = atob(b64); const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
      const bmp = await createImageBitmap(new Blob([bytes], { type: 'image/png' }));
      const c = document.createElement('canvas'); c.width = bmp.width; c.height = bmp.height;
      const ctx = c.getContext('2d'); ctx.drawImage(bmp, 0, 0);
      const px = ctx.getImageData(0, 0, c.width, c.height).data;
      let dark = 0; for (let i = 0; i < px.length; i += 4) if (px[i] < 120) dark++;
      return { width: bmp.width, height: bmp.height, dark, corner: [px[0], px[1], px[2]] };
    },
    choose: (value) => { const r = document.querySelector('input[name="speed"][value="' + value + '"]'); r.click(); return r.checked; },
  };
  return true;
})()`;

async function openRoom(browserPort, problems, { reducedMotion, path = '/tty/', ready = 'Boolean(window.dmkTty)', bare = false }) {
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
  await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
  await cdp.send('Emulation.setFocusEmulationEnabled', { enabled: true });
  await cdp.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: reducedMotion ? 'reduce' : 'no-preference' }] });
  await cdp.send('Page.navigate', { url: `http://${origin}${path}` });
  for (let i = 0; i < 50; i++) { if (await cdp.eval(ready)) break; await sleep(100); }
  if (!(await cdp.eval(ready))) fail(`the page at ${path} did not start (${ready} is false)`);
  if (bare) return { cdp, target };
  await cdp.eval(PAGE);
  await cdp.eval("document.getElementById('keys').focus(), true");
  return { cdp, target };
}

async function shot(cdp, name) {
  const r = await cdp.send('Page.captureScreenshot', { format: 'png' });
  const file = join(outDir, `tty-${name}.png`);
  writeFileSync(file, Buffer.from(r.data, 'base64'));
  return file;
}

async function checkNormal(browserPort, info, problems) {
  const { cdp, target } = await openRoom(browserPort, problems, { reducedMotion: false });

  // 1. Pacing: 20 typed characters at 1x take 2 s, within 10 percent.
  const armed = cdp.eval('__v.arm(20)');
  await typeKeys(cdp, TWENTY);
  const { t0, t1 } = await armed;
  const ms = t1 - t0;
  info.ms_20_chars_1x = Math.round(ms);
  if (Math.abs(ms - 2000) > 2000 * TOLERANCE) problems.push(`20 characters at 1x took ${ms.toFixed(0)} ms, expected 2000 ms within ${TOLERANCE * 100}%`);
  if ((await cdp.eval('__v.printed()')) !== 20) problems.push(`expected 20 printed, saw ${await cdp.eval('__v.printed()')}`);

  // Head control: while printing at 1x the head must be seen animating (otherwise the reduced-motion check proves nothing).
  const headWatch = cdp.eval('__v.watchHead(900)');
  await typeKeys(cdp, 'HEAD');
  const live = await headWatch;
  info.head_normal = { maxAnimations: live.maxAnimations, between: live.between };
  if (live.maxAnimations < 1 && live.between < 1) problems.push('control: the head never animated with motion allowed');
  await sleep(600);

  // 2. 3x takes about a third.
  if (!(await cdp.eval('__v.choose("3x")'))) problems.push('could not select 3x');
  await cdp.eval("document.getElementById('keys').focus(), true");
  const armed3 = cdp.eval('__v.arm(20)');
  await typeKeys(cdp, TWENTY);
  const r3 = await armed3;
  info.ms_20_chars_3x = Math.round(r3.t1 - r3.t0);
  if (Math.abs(r3.t1 - r3.t0 - 2000 / 3) > (2000 / 3) * 0.25) problems.push(`20 characters at 3x took ${(r3.t1 - r3.t0).toFixed(0)} ms, expected about 667 ms`);

  // 3. The paper feeds one line per Enter and scrolls old lines out above the tear bar.
  await cdp.eval('__v.choose("instant")');
  await cdp.eval("document.getElementById('keys').focus(), true");
  const fedBefore = await cdp.eval('__v.fed()');
  await pressEnter(cdp, 1);
  await sleep(150);
  const fedAfterOne = await cdp.eval('__v.fed()');
  if (fedAfterOne !== fedBefore + 1) problems.push(`one Enter fed ${fedAfterOne - fedBefore} lines, expected 1`);
  await pressEnter(cdp, 20);
  await sleep(250);
  const geo = await cdp.eval('__v.paperGeometry()');
  info.paper = { lines_fed: await cdp.eval('__v.fed()'), rows_in_dom: geo.rowCount, rows_scrolled_out: geo.hidden };
  if (!geo.barVisible) problems.push('the tear bar is not drawn');
  if (geo.barTop > geo.vpTop + 1) problems.push('the tear bar is not at the top of the roll');
  if (!(geo.firstTop < geo.vpTop)) problems.push('the paper did not scroll: the first line is still on the roll');
  if (geo.hidden < 1) problems.push('no line has scrolled out above the tear bar');
  if (Math.abs(geo.lastBottom - geo.vpBottom) > 1.5) problems.push(`the newest line is not at the platen (${geo.lastBottom} vs ${geo.vpBottom})`);

  // 4. Overstrike and pile-up: stacked glyphs from the core's paper view.
  await typeKeys(cdp, 'HELLO');
  await cdp.eval("window.dmkTty.send('\\r_____\\r\\n' + 'X'.repeat(74) + '\\r\\n'), true");
  await sleep(200);
  const drawn = await cdp.eval('__v.glyphs()');
  const core = await cdp.eval('__v.coreGlyphs()');
  info.glyphs = { drawn, core };
  if (drawn !== core) problems.push(`drawn glyphs (${drawn}) differ from the core's paper view (${core})`);
  const pile = await cdp.eval('window.dmkTty.tty.paper().some((l) => l.cells[71]?.length >= 3)');
  if (!pile) problems.push('the column-72 pile-up did not stack glyphs in the core paper');
  const styles = await cdp.eval('__v.inkStyles()');
  info.ink = { distinct_opacities: new Set(styles.map((s) => s.o)).size, distinct_offsets: new Set(styles.map((s) => s.t)).size };
  if (info.ink.distinct_opacities < 3 || info.ink.distinct_offsets < 2) problems.push('ink is not uneven (opacity or offset never varies)');

  // 5. Ribbon: fades with use, and the control replaces it.
  const before = await cdp.eval('__v.meter()');
  if (!(before < 1)) problems.push(`the ribbon did not fade with use (level ${before})`);
  await cdp.eval("document.getElementById('ribbon-replace').click(), true");
  const after = await cdp.eval('__v.meter()');
  info.ribbon = { used: Number(before.toFixed(4)), replaced: after };
  if (after !== 1) problems.push(`replacing the ribbon left level ${after}`);

  info.screenshot = await shot(cdp, 'normal');
  cdp.close();
  await fetch(`http://127.0.0.1:${browserPort}/json/close/${target.id}`).catch(() => {});
}

async function checkReduced(browserPort, info, problems) {
  const { cdp, target } = await openRoom(browserPort, problems, { reducedMotion: true });
  const watch = cdp.eval('__v.watchHead(1800)');
  await typeKeys(cdp, 'REDUCED MOTION');
  await cdp.eval("window.dmkTty.send('\\r'), true");
  const seen = await watch;
  info.head_reduced = { reduced_matches: seen.reduced, maxAnimations: seen.maxAnimations, between: seen.between, transition: seen.lastTransitionDuration };
  if (!seen.reduced) problems.push('prefers-reduced-motion did not emulate');
  if (seen.maxAnimations !== 0) problems.push(`with reduced motion the head ran ${seen.maxAnimations} animation(s)`);
  if (seen.between !== 0) problems.push(`with reduced motion the head was seen between cells on ${seen.between} frame(s)`);
  const printed = await cdp.eval('__v.printed()');
  info.head_reduced.printed = printed;
  if (printed < 10) problems.push(`reduced-motion run printed only ${printed} characters, too few to judge the head`);
  cdp.close();
  await fetch(`http://127.0.0.1:${browserPort}/json/close/${target.id}`).catch(() => {});
}

// ---- D7 and D8: scrollback and tear-off ----
async function wheel(cdp, dy) {
  const { x, y } = await cdp.eval('__v.centre()');
  await cdp.send('Input.dispatchMouseEvent', { type: 'mouseWheel', x, y, deltaX: 0, deltaY: dy });
  await sleep(60);
}
async function drag(cdp, dy) {
  const { x, y } = await cdp.eval('__v.centre()');
  await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', buttons: 1, clickCount: 1 });
  for (let i = 1; i <= 4; i++) await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y: y + (dy * i) / 4, button: 'left', buttons: 1 });
  await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y: y + dy, button: 'left', buttons: 0, clickCount: 1 });
  await sleep(60);
}
const near = (a, b, tol = 1.5) => Math.abs(a - b) <= tol;
const latin1 = (b64) => Buffer.from(b64, 'base64').toString('latin1');

// Independent PDF reader: cross-reference check, then one string per text object (glyphs in drawing order).
function readPdf(text, problems) {
  const start = Number(text.match(/startxref\n(\d+)\n%%EOF\n$/)?.[1]);
  if (!(text.slice(start, start + 4) === 'xref')) { problems.push('PDF: startxref does not point at the xref table'); return []; }
  const m = text.slice(start).match(/^xref\n0 (\d+)\n((?:\d{10} \d{5} [nf] \n)+)trailer/);
  if (!m) { problems.push('PDF: malformed xref table'); return []; }
  const entries = m[2].match(/[\s\S]{20}/g);
  entries.slice(1).forEach((e, i) => { if (!text.startsWith(`${i + 1} 0 obj\n`, Number(e.slice(0, 10)))) problems.push(`PDF: xref entry ${i + 1} does not point at its object`); });
  if (!/\/BaseFont \/Courier\b/.test(text)) problems.push('PDF: the font is not Courier');
  // Rebuild each paper line from the glyph positions: a column is (x - left margin) / 7.2 pt; a glyph at or left of
  // the previous one starts the next pass (overstrike), joined with CR as in the transcript.
  return [...text.matchAll(/BT\n([\s\S]*?)\nET/g)].map((b) => {
    const passes = [];
    let last = Infinity;
    for (const g of b[1].matchAll(/1 0 0 1 ([\d.]+) [\d.]+ Tm \(((?:\\.|[^\\)])*)\) Tj/g)) {
      const column = Math.round((Number(g[1]) - 46.8) / 7.2);
      if (column <= last) passes.push([]);
      passes.at(-1)[column] = g[2].replace(/\\([()\\])/g, '$1');
      last = column;
    }
    return passes.map((p) => Array.from(p, (c) => c ?? ' ').join('')).join('\r');
  });
}

async function checkScrollAndTear(browserPort, info, problems) {
  const { cdp, target } = await openRoom(browserPort, problems, { reducedMotion: false });
  await cdp.eval('__v.choose("instant")');
  await cdp.eval("document.getElementById('keys').focus(), true");

  // The known fixture, typed as keys: 24 numbered lines, an overstrike line, and an open line.
  const expected = [];
  for (let i = 1; i <= 24; i++) {
    const label = 'ROLL LINE ' + String(i).padStart(2, '0');
    await typeKeys(cdp, label); await pressEnter(cdp, 1);
    expected.push(label);
  }
  await cdp.eval("window.dmkTty.send('OVER\\r____\\r\\n'), true");
  expected.push('OVER\r____');
  await typeKeys(cdp, 'OPEN');
  await sleep(300);
  const lineCount = 26; // 24 + overstrike + the open line
  const maxPx = (lineCount - 14) * 20;

  // D7. At rest the newest line is at the platen.
  const atPlaten = async () => { const g = await cdp.eval('__v.paperGeometry()'); return g.lastBottom - g.vpBottom; };
  if (!near(await atPlaten(), 0)) problems.push('scroll: the roll is not at the print line before any scrolling');

  await wheel(cdp, -100);
  const afterWheel = { px: await cdp.eval('__v.scroll()'), moved: await atPlaten() };
  if (afterWheel.px !== 100 || !near(afterWheel.moved, 100)) problems.push(`scroll: wheel up 100 gave offset ${afterWheel.px}, roll moved ${afterWheel.moved}px, expected 100`);

  await wheel(cdp, -100000);
  const top = await cdp.eval('__v.paperGeometry()');
  info.scroll_limit = { offset: await cdp.eval('__v.scroll()'), expected: maxPx };
  if ((await cdp.eval('__v.scroll()')) !== maxPx) problems.push(`scroll: the limit is ${await cdp.eval('__v.scroll()')}px, expected ${maxPx}px`);
  if (!near(top.firstTop, top.vpTop)) problems.push(`scroll: at the limit the first line is at ${top.firstTop}, expected the top of the paper ${top.vpTop}`);

  await wheel(cdp, 100000);
  if ((await cdp.eval('__v.scroll()')) !== 0) problems.push('scroll: wheel down did not return to the print line');

  await drag(cdp, 80);
  const afterDrag = await cdp.eval('__v.scroll()');
  if (afterDrag !== 80 || !near(await atPlaten(), 80)) problems.push(`scroll: dragging the paper down 80px gave offset ${afterDrag}`);
  await drag(cdp, -30);
  if ((await cdp.eval('__v.scroll()')) !== 50) problems.push(`scroll: dragging back up 30px gave offset ${await cdp.eval('__v.scroll()')}, expected 50`);
  info.scroll = { wheel_up_100: afterWheel.px, drag_down_80: afterDrag };

  // Snap-back: any new output (here a typed character) returns the view to the print line.
  await wheel(cdp, -100);
  if ((await cdp.eval('__v.scroll()')) <= 0) problems.push('scroll: could not scroll back before the snap-back check (control)');
  await cdp.eval("document.getElementById('keys').focus(), true"); // dragging the paper took the focus
  await typeKeys(cdp, 'Z');
  await sleep(150);
  info.snap_back = { offset_after_output: await cdp.eval('__v.scroll()'), roll_offset_px: Number((await atPlaten()).toFixed(2)) };
  if ((await cdp.eval('__v.scroll()')) !== 0 || !near(await atPlaten(), 0)) problems.push('scroll: new output did not snap the view back to the print line');
  expected[expected.length] = 'OPENZ';
  await pressEnter(cdp, 1);
  await sleep(100);

  // D8. Tear off: three downloads of the part torn off, then the roll continues from the tear.
  await cdp.eval("document.getElementById('tear-off').click(), true");
  await sleep(300);
  const files = await cdp.eval('__v.downloads()');
  info.tear = { files: Object.keys(files), names: Object.values(files).map((f) => f.name) };
  for (const k of ['txt', 'png', 'pdf']) if (!files[k]) problems.push(`tear: no ${k} download offered`);
  if (files.txt) {
    if (files.txt.href !== 'blob:') problems.push('tear: the text download is not a Blob URL made in the page');
    const want = expected.map((l) => l + '\n').join('');
    if (latin1(files.txt.b64) !== want) problems.push(`tear: the text download is not the expected transcript (got ${JSON.stringify(latin1(files.txt.b64).slice(0, 80))}...)`);
  }
  if (files.png) {
    const bytes = Buffer.from(files.png.b64, 'base64');
    writeFileSync(join(outDir, 'tty-torn.png'), bytes);
    if (bytes.subarray(0, 8).toString('hex') !== '89504e470d0a1a0a') problems.push('tear: the PNG has no PNG signature');
    const dec = await cdp.eval(`__v.decodePng(${JSON.stringify(files.png.b64)})`);
    const wantW = 760; const wantH = expected.length * 20 + 20;
    info.tear.png = { width: dec.width, height: dec.height, dark_pixels: dec.dark, bytes: bytes.length };
    if (dec.width !== wantW || dec.height !== wantH) problems.push(`tear: the PNG decodes at ${dec.width}x${dec.height}, expected ${wantW}x${wantH}`);
    if (dec.dark < 200) problems.push(`tear: the PNG shows too little ink (${dec.dark} dark pixels)`);
    if (!(dec.corner[0] > 200 && dec.corner[2] > 180)) problems.push(`tear: the PNG paper is not paper-coloured at the corner (${dec.corner})`);
  }
  if (files.pdf) {
    const text = latin1(files.pdf.b64);
    if (!text.startsWith('%PDF-1.4')) problems.push('tear: the PDF has no header');
    const objects = readPdf(text, problems);
    const wantLines = expected;
    info.tear.pdf = { text_objects: objects.length, bytes: text.length };
    if (JSON.stringify(objects) !== JSON.stringify(wantLines)) problems.push(`tear: the PDF text objects ${JSON.stringify(objects.slice(0, 3))}... are not the expected ${wantLines.length} lines`);
    if (/\/Image|FontFile/.test(text)) problems.push('tear: the PDF embeds an image or a font');
  }
  const after = await cdp.eval('({ domLines: __v.domLines(), tornAt: __v.tornAt(), panelShown: !document.getElementById("torn").hidden, offset: __v.scroll() })');
  info.tear.after = { dom_lines_left: after.domLines.length, torn_at: after.tornAt };
  if (!after.panelShown) problems.push('tear: the downloads panel is not shown');
  if (after.tornAt !== expected.length) problems.push(`tear: the roll resumes at line ${after.tornAt}, expected ${expected.length}`);
  if (after.domLines.some((n) => n < after.tornAt)) problems.push('tear: torn lines are still on the roll');

  // The roll continues from the tear: the next tear holds only what was printed after it.
  await cdp.eval("document.getElementById('keys').focus(), true"); // the tear button took the focus
  await typeKeys(cdp, 'AFTER TEAR'); await pressEnter(cdp, 1);
  await sleep(100);
  await cdp.eval("document.getElementById('tear-bar').click(), true");
  await sleep(300);
  const second = await cdp.eval('__v.downloads()');
  if (latin1(second.txt.b64) !== 'AFTER TEAR\n') problems.push(`tear: the second text download is ${JSON.stringify(latin1(second.txt.b64))}, expected only the lines printed after the first tear`);
  if (second.txt.name === files.txt?.name) problems.push('tear: the second tear reused the first file name');
  info.tear.second_text = latin1(second.txt.b64);

  info.screenshot_tear = await shot(cdp, 'tear');
  cdp.close();
  await fetch(`http://127.0.0.1:${browserPort}/json/close/${target.id}`).catch(() => {});
}

// ---- D9 and D19: local echo, demo tape, paper-out, jam, hub entry ----
const GOLDEN_TAPE = readFileSync(fileURLToPath(new URL('../tests/fixtures/tty/demo-tape.txt', import.meta.url)), 'latin1');
const click = (cdp, id) => cdp.eval(`document.getElementById(${JSON.stringify(id)}).click(), true`);
const transcript = (cdp) => cdp.eval('window.dmkTty.tty.transcript()');
const fault = (cdp) => cdp.eval("document.getElementById('paper').dataset.fault");
async function closeTab(browserPort, cdp, target) { cdp.close(); await fetch(`http://127.0.0.1:${browserPort}/json/close/${target.id}`).catch(() => {}); }

async function checkTapeAndEcho(browserPort, info, problems) {
  const { cdp, target } = await openRoom(browserPort, problems, { reducedMotion: false });
  info.defaults = await cdp.eval(`({ paperOut: document.getElementById('fault-paper-out').checked, jam: document.getElementById('fault-jam').checked,
    fault: document.getElementById('paper').dataset.fault, state: window.dmkTty.station.faults.state() })`);
  if (info.defaults.paperOut || info.defaults.jam || info.defaults.state.paperOut || info.defaults.state.jam) problems.push('paper-out or jam is on at load');
  if (info.defaults.fault !== 'none') problems.push(`the room loaded with fault ${info.defaults.fault}`);

  // Local echo: keys with nothing connected print through the core.
  await cdp.eval('__v.choose("instant")');
  await cdp.eval("document.getElementById('keys').focus(), true");
  await typeKeys(cdp, 'LOCAL ECHO');
  await sleep(150);
  const echoed = await transcript(cdp);
  info.local_echo = echoed;
  if (echoed !== 'LOCAL ECHO') problems.push(`local echo printed ${JSON.stringify(echoed)}, expected "LOCAL ECHO"`);

  // Demo tape at instant speed: the golden transcript, appended after what was typed.
  await pressEnter(cdp, 1);
  await sleep(100);
  const before = await transcript(cdp);
  await click(cdp, 'tape-play');
  await sleep(300);
  const after = await transcript(cdp);
  info.tape = { bytes: after.length - before.length, state: await cdp.eval("document.getElementById('paper').dataset.tape") };
  if (after !== before + GOLDEN_TAPE) problems.push('the demo tape did not print its golden transcript at instant speed');
  if (info.tape.state !== 'idle') problems.push(`the tape control reads ${info.tape.state} after the tape ended`);
  if (await cdp.eval("document.getElementById('tape-stop').disabled") !== true) problems.push('Stop tape stays enabled after the tape ended');
  await closeTab(browserPort, cdp, target);

  // Stopping the tape at 1x: it prints, then stops printing when asked.
  const slow = await openRoom(browserPort, problems, { reducedMotion: false });
  await click(slow.cdp, 'tape-play');
  await sleep(700);
  const midway = await slow.cdp.eval('__v.printed()');
  if (!(midway >= 4 && midway <= 10)) problems.push(`the tape at 1x had printed ${midway} characters after 0.7 s, expected about 7`);
  if ((await slow.cdp.eval("document.getElementById('paper').dataset.tape")) !== 'playing') problems.push('the tape control did not read playing');
  await click(slow.cdp, 'tape-stop');
  const stoppedAt = await slow.cdp.eval('__v.printed()');
  await sleep(800);
  const later = await slow.cdp.eval('__v.printed()');
  info.tape_stop = { after_700ms: midway, at_stop: stoppedAt, later };
  if (later !== stoppedAt) problems.push(`the tape went on printing after Stop (${stoppedAt} then ${later})`);
  await closeTab(browserPort, slow.cdp, slow.target);

  // Typed text and tape lines stay apart: unfinished typing before Play, and keys sent while the tape is queued.
  const mixed = await openRoom(browserPort, problems, { reducedMotion: false });
  await typeKeys(mixed.cdp, 'AB');
  await click(mixed.cdp, 'tape-play');
  await sleep(700);
  await mixed.cdp.eval("window.dmkTty.send('ABCDEFGHIJKL'), true");
  await mixed.cdp.eval('__v.choose("instant")');
  await sleep(300);
  const text = await transcript(mixed.cdp);
  info.mixed = { pileups: await mixed.cdp.eval('window.dmkTty.tty.state().pileups'), tape: await mixed.cdp.eval("document.getElementById('paper').dataset.tape") };
  const first = GOLDEN_TAPE.indexOf('\n') + 1;
  const want = `AB\n${GOLDEN_TAPE.slice(0, first)}ABCDEFGHIJKL\n${GOLDEN_TAPE.slice(first)}`;
  if (text !== want || info.mixed.pileups !== 0 || info.mixed.tape !== 'idle') problems.push(`typed text and tape mixed: ${JSON.stringify(info.mixed)} ${JSON.stringify(text.slice(0, 120))}`);
  await closeTab(browserPort, mixed.cdp, mixed.target);
}

// Paper-out switched on while the feed is jammed on a spent roll: releasing the jam must not print.
async function checkJamOnSpentRoll(browserPort, info, problems) {
  info.jam_spent_roll = {};
  for (const control of ['clear-jam', 'fault-jam']) {
    const { cdp, target } = await openRoom(browserPort, problems, { reducedMotion: false });
    await cdp.eval('__v.choose("instant")');
    await cdp.eval("window.dmkTty.send('X\\r\\n'.repeat(window.dmkTty.station.faults.state().rollLines)), true");
    await click(cdp, 'fault-jam');
    await cdp.eval("window.dmkTty.send('Y\\r\\n'.repeat(400)), true");
    if ((await fault(cdp)) !== 'jam') problems.push('jam on a spent roll: no jam to release');
    await click(cdp, 'fault-paper-out');
    const before = await cdp.eval('window.dmkTty.tty.state().printed');
    await click(cdp, control);
    await sleep(100);
    const seen = { fault: await fault(cdp), printed_after_release: (await cdp.eval('window.dmkTty.tty.state().printed')) - before,
      reload_enabled: await cdp.eval("!document.getElementById('reload-roll').disabled") };
    info.jam_spent_roll[control] = seen;
    if (seen.fault !== 'paper-out' || seen.printed_after_release !== 0 || !seen.reload_enabled) problems.push(`jam on a spent roll, released by ${control}: ${JSON.stringify(seen)}`);
    await closeTab(browserPort, cdp, target);
  }
}

async function checkFaults(browserPort, info, problems) {
  // Paper-out: stops at the end of the roll, holds what is typed, loses nothing, goes on after a new roll.
  const a = await openRoom(browserPort, problems, { reducedMotion: false });
  const { cdp } = a;
  await cdp.eval('__v.choose("instant")');
  await click(cdp, 'fault-paper-out');
  const roll = await cdp.eval('window.dmkTty.station.faults.state().rollLines');
  await cdp.eval(`window.dmkTty.send('X\\r\\n'.repeat(${roll + 5})), true`);
  await sleep(200);
  const out = { fault: await fault(cdp), fed: await cdp.eval('__v.fed()'), held: await cdp.eval('window.dmkTty.pacer.pending()'),
    reloadEnabled: await cdp.eval("!document.getElementById('reload-roll').disabled"), status: await cdp.eval("document.getElementById('fault-status').textContent") };
  info.paper_out = out;
  if (out.fault !== 'paper-out') problems.push(`paper-out: the room did not stop at the end of the roll (fault ${out.fault})`);
  if (out.fed !== roll) problems.push(`paper-out: the paper fed ${out.fed} lines, expected ${roll}`);
  if (out.held !== 15) problems.push(`paper-out: ${out.held} characters held, expected 15 (5 lines of 3)`);
  if (!out.reloadEnabled) problems.push('paper-out: the Load new roll button is not enabled');
  await cdp.eval("document.getElementById('keys').focus(), true");
  await typeKeys(cdp, 'LATE');
  await sleep(150);
  if ((await cdp.eval('window.dmkTty.pacer.pending()')) !== 19) problems.push('paper-out: typed characters were not held');
  await click(cdp, 'reload-roll');
  await sleep(200);
  const done = { fault: await fault(cdp), fed: await cdp.eval('__v.fed()'), held: await cdp.eval('window.dmkTty.pacer.pending()'), tail: (await transcript(cdp)).slice(-4) };
  info.paper_out.after_reload = done;
  if (done.fault !== 'none' || done.held !== 0 || done.fed !== roll + 5 || done.tail !== 'LATE') problems.push(`paper-out: after the reload ${JSON.stringify(done)}; expected nothing held, ${roll + 5} lines and LATE at the end`);
  await closeTab(browserPort, cdp, a.target);

  // Jam: seeded, so the same run every time; stops until cleared, loses nothing.
  const b = await openRoom(browserPort, problems, { reducedMotion: false });
  await b.cdp.eval('__v.choose("instant")');
  await click(b.cdp, 'fault-jam');
  await b.cdp.eval("window.dmkTty.send('X\\r\\n'.repeat(400)), true");
  await sleep(200);
  let jams = 0;
  const firstFed = await b.cdp.eval('__v.fed()');
  if ((await fault(b.cdp)) !== 'jam') problems.push('jam: 400 lines went through without a jam (seeded chance 3 percent each)');
  while ((await fault(b.cdp)) === 'jam' && jams < 200) {
    if (await b.cdp.eval("document.getElementById('clear-jam').disabled")) { problems.push('jam: Clear jam is disabled while jammed'); break; }
    await click(b.cdp, 'clear-jam');
    jams += 1;
    await sleep(30);
  }
  const end = { jams, first_jam_after_lines: firstFed, fed: await b.cdp.eval('__v.fed()'), held: await b.cdp.eval('window.dmkTty.pacer.pending()'), fault: await fault(b.cdp) };
  info.jam = end;
  if (end.fed !== 400 || end.held !== 0 || end.fault !== 'none') problems.push(`jam: after clearing ${jams} jams ${JSON.stringify(end)}; expected 400 lines, nothing held, no fault`);
  await closeTab(browserPort, b.cdp, b.target);
}

async function checkHubLink(browserPort, info, problems) {
  // The hub's console and network count like the room's. Wait for the hub to finish booting its
  // showcase, so its failures are seen and the click does not cancel loads still in flight.
  const ready = "Boolean(document.getElementById('nav-tty') && window.__dmkShowcase && (__dmkShowcase.state.ready || __dmkShowcase.state.player === 'none'))";
  const { cdp, target } = await openRoom(browserPort, problems, { reducedMotion: false, path: '/', ready, bare: true });
  const wasm = await cdp.eval("fetch('./vendor/binjgb.wasm', { cache: 'no-store' }).then(async (r) => ({ status: r.status, content_type: r.headers.get('content-type'), bytes: (await r.arrayBuffer()).byteLength }))");
  info.hub_wasm = wasm;
  if (wasm.content_type !== 'application/wasm') problems.push(`hub: vendor/binjgb.wasm is served as ${wasm.content_type}, expected application/wasm`);
  const link = await cdp.eval("(() => { const a = document.getElementById('nav-tty'); return { href: a.getAttribute('href'), text: a.textContent.trim(), resolved: a.href }; })()");
  info.hub_link = link;
  if (link.href !== './tty/') problems.push(`hub: the link goes to ${link.href}, expected ./tty/`);
  await cdp.eval("document.getElementById('nav-tty').click(), true");
  let opened = false;
  for (let i = 0; i < 60 && !opened; i++) { await sleep(100); opened = await cdp.eval("location.pathname === '/tty/' && Boolean(window.dmkTty)").catch(() => false); }
  info.hub_link.opened_room = opened;
  if (!opened) problems.push('hub: clicking the link did not open the room');
  await closeTab(browserPort, cdp, target);
}

mkdirSync(outDir, { recursive: true });
let failed = false;
try {
  const port = await debuggerPort();
  const info = {};
  const problems = [];
  await Promise.race([
    (async () => { await checkNormal(port, info, problems); await checkReduced(port, info, problems); await checkScrollAndTear(port, info, problems);
      await checkTapeAndEcho(port, info, problems); await checkFaults(port, info, problems); await checkJamOnSpentRoll(port, info, problems); await checkHubLink(port, info, problems); })(),
    sleep(150000).then(() => fail('timed out')),
  ]);
  console.log('== tty/');
  console.log('  ' + JSON.stringify(info));
  console.log(`  measured: 20 characters at 1x took ${info.ms_20_chars_1x} ms (expect 2000 +/- ${2000 * TOLERANCE}); at 3x ${info.ms_20_chars_3x} ms`);
  if (problems.length) { failed = true; for (const p of problems) console.log('  FAIL: ' + p); } else console.log('  PASS');
} catch (err) {
  failed = true;
  console.log('FAIL: ' + err.message);
}
cleanup();
console.log(failed ? 'verify_web_tty: FAILED' : 'verify_web_tty: all checks passed');
process.exit(failed ? 1 : 0);
