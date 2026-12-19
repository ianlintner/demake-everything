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
//   - with `prefers-reduced-motion: reduce` emulated, the head animating (a CSS transition running or the
//     head seen between two cells); without it, the head never animating (the control: the check must bite).
// The page is driven only through key and click events; the DOM is read back to judge the result.
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, resolve, normalize, sep } from 'node:path';

const args = process.argv.slice(2);
const values = (n) => args.flatMap((a, i) => (a === n ? [args[i + 1]] : []));
const site = resolve(values('--site')[0] ?? 'site');
const outDir = resolve(values('--out')[0] ?? join(tmpdir(), 'dmk-verify-tty'));
const chromiumPath = values('--chromium')[0] ?? ['chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable']
  .map((n) => ['/usr/bin', '/usr/sbin', '/usr/local/bin'].map((d) => join(d, n)).find(existsSync)).find(Boolean);

const TWENTY = 'ABCDEFGHIJKLMNOPQRST';
const TOLERANCE = 0.10;       // 20 characters at 1x: 2000 ms within 10 percent
const CELL_PX = 10;           // --cw in room.css

const fail = (msg) => { throw new Error(msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

if (!existsSync(join(site, 'tty', 'index.html'))) fail(`no built room at ${join(site, 'tty')} (run: python3 -m dmk web -o site)`);
if (!chromiumPath) fail('chromium not found; pass --chromium PATH');

// ---- local static server ----
const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.md': 'text/markdown' };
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
      const rows = window.dmkTty.tty.paper().slice(-60);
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
    choose: (value) => { const r = document.querySelector('input[name="speed"][value="' + value + '"]'); r.click(); return r.checked; },
  };
  return true;
})()`;

async function openRoom(browserPort, problems, { reducedMotion }) {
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
  await cdp.send('Page.navigate', { url: `http://${origin}/tty/` });
  for (let i = 0; i < 50; i++) { if (await cdp.eval('Boolean(window.dmkTty)')) break; await sleep(100); }
  if (!(await cdp.eval('Boolean(window.dmkTty)'))) fail('the room did not start (window.dmkTty missing)');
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

mkdirSync(outDir, { recursive: true });
let failed = false;
try {
  const port = await debuggerPort();
  const info = {};
  const problems = [];
  await Promise.race([
    (async () => { await checkNormal(port, info, problems); await checkReduced(port, info, problems); })(),
    sleep(90000).then(() => fail('timed out')),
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
