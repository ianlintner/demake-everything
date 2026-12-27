#!/usr/bin/env node
// Opt-in browser regressions for same-page cartridge switches (run with DMK_BROWSER_TESTS=1 via unittest,
// or: node tests/browser/hub_regressions.mjs --site site). Drives the page with real DOM events, file
// inputs and key events; page state is read through the hub's read-only `__dmkShowcase.state`.
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { copyFileSync, existsSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, resolve, normalize, sep } from 'node:path';

// Resolve a browser from the environment/PATH or a Playwright browser directory
// (built-in node:fs only). Mirrors tests/browser/test_wiki.mjs findChromium().
function findChromium() {
  const existsAndIsFile = (p) => {
    if (!p || !existsSync(p)) return false;
    try { realpathSync(p); } catch { return false; } // broken symlink / ELOOP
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
const arg = (n, d) => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : d; };
const allowZoomFalseOnly = args.includes('--allow-zoom-false-only');
const site = resolve(arg('--site', 'site'));
const chromiumPath = arg('--chromium') ?? findChromium();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
if (!chromiumPath || !existsSync(join(site, 'index.html'))) { console.log('need chromium and a built site'); process.exit(2); }
const manifest = JSON.parse(readFileSync(join(site, 'manifest.json'), 'utf8'));
const gb = manifest.showcases.find((s) => s.player === 'binjgb' || s.target_id === 'gameboy');
const snes = manifest.showcases.find((s) => s.target_id === 'snes');
const none = manifest.showcases.find((s) => s.player === 'none'); // a target with no browser core, when the site has one

const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.wasm': 'application/wasm',
  '.gb': 'application/octet-stream', '.gbc': 'application/octet-stream', '.sfc': 'application/octet-stream',
  '.nes': 'application/octet-stream', '.mp4': 'video/mp4', '.png': 'image/png' };
const server = createServer((req, res) => {
  const file = join(site, normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)).replace(/\/$/, '/index.html'));
  if (!file.startsWith(site + sep) || !existsSync(file) || !statSync(file).isFile()) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { 'content-type': MIME[extname(file)] ?? 'application/octet-stream', 'cache-control': 'no-store' });
  res.end(readFileSync(file));
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const origin = `127.0.0.1:${server.address().port}`;
const tmp = mkdtempSync(join(tmpdir(), 'dmk-hubreg-'));
const chrome = spawn(chromiumPath, ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run', '--mute-audio',
  '--remote-debugging-port=0', `--user-data-dir=${join(tmp, 'profile')}`, 'about:blank'], { stdio: 'ignore' });
const cleanup = () => { try { chrome.kill('SIGKILL'); } catch {} try { server.close(); } catch {} try { rmSync(tmp, { recursive: true, force: true }); } catch {} };
process.on('exit', cleanup);
let port = 0;
for (let i = 0; i < 100 && !port; i++) { const f = join(tmp, 'profile', 'DevToolsActivePort'); if (existsSync(f)) port = Number(readFileSync(f, 'utf8').split('\n')[0]); else await sleep(100); }

class Page {
  constructor() { this.id = 0; this.pending = new Map(); this.events = []; this.errors = []; this.paused = []; }
  async open() {
    const t = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json();
    this.ws = new WebSocket(t.webSocketDebuggerUrl);
    await new Promise((res, rej) => { this.ws.onopen = res; this.ws.onerror = rej; });
    this.ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && this.pending.has(m.id)) { const { res, rej } = this.pending.get(m.id); this.pending.delete(m.id); m.error ? rej(new Error(m.error.message)) : res(m.result); }
      else if (m.method === 'Fetch.requestPaused') this.paused.push(m.params.requestId);
      else if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') this.errors.push(m.params.args.map((a) => a.value ?? a.description).join(' '));
      else if (m.method === 'Runtime.exceptionThrown') this.errors.push(m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text);
    };
    for (const d of ['Runtime', 'Page', 'DOM']) await this.send(d + '.enable');
    await this.send('Emulation.setFocusEmulationEnabled', { enabled: true });
  }
  send(method, params = {}) { const id = ++this.id; this.ws.send(JSON.stringify({ id, method, params })); return new Promise((res, rej) => this.pending.set(id, { res, rej })); }
  async eval(expr) {
    const r = await this.send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
    return r.result.value;
  }
  state() { return this.eval('JSON.parse(JSON.stringify(__dmkShowcase.state))'); }
  async until(label, fn, ms = 10000) {
    const t0 = Date.now();
    for (;;) { const v = await fn(); if (v) return v; if (Date.now() - t0 > ms) throw new Error('timed out waiting for ' + label); await sleep(100); }
  }
  async key(code, key) {
    const base = { key, code, windowsVirtualKeyCode: key.toUpperCase().charCodeAt(0) };
    await this.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...base });
    await this.send('Input.dispatchKeyEvent', { type: 'keyUp', ...base });
  }
  async upload(path) {
    const { root } = await this.send('DOM.getDocument');
    const { nodeId } = await this.send('DOM.querySelector', { nodeId: root.nodeId, selector: '#rom-upload' });
    await this.send('DOM.setFileInputFiles', { files: [path], nodeId });
  }
  async layout() {
    return this.eval(`(() => {
      const vis = (id) => { const r = document.getElementById(id).getBoundingClientRect(); return r.width > 0 && r.height > 0; };
      return { gbVisible: vis('gb-canvas'), snesVisible: vis('snes-canvas'),
        activeTabs: document.querySelectorAll('.cart-btn.active').length,
        downloadShown: getComputedStyle(document.getElementById('btn-download')).display !== 'none' };
    })()`);
  }
  async advances(ms = 600) { const a = (await this.state()).frames; await sleep(ms); return (await this.state()).frames > a; }
  async setViewport(width, height, deviceScaleFactor = 1, mobile = false) {
    await this.send('Emulation.setDeviceMetricsOverride', {
      width, height, deviceScaleFactor, mobile, screenWidth: width, screenHeight: height,
    });
  }
  async load(slug) {
    await this.send('Page.navigate', { url: `http://${origin}/#${slug}` });
    await sleep(500);
    for (let i = 0; i < 100; i += 1) {
      try {
        if (await this.eval('typeof window.__dmkShowcase !== "undefined"')) return;
      } catch { /* navigation in progress */ }
      await sleep(100);
    }
  }
}

const results = [];
async function scenario(name, fn) {
  const page = new Page();
  try { await page.open(); await fn(page); if (page.errors.length) throw new Error('console errors: ' + page.errors.join(' | ')); results.push([name, null]); }
  catch (e) { results.push([name, e.message]); }
}
const ok = (cond, msg) => { if (!cond) throw new Error(msg); };

const gbRom = join(site, gb.rom_url);
const slowRom = join(tmp, 'slow.gb');
copyFileSync(gbRom, slowRom);
const userRom = join(tmp, 'mine.gb');
copyFileSync(gbRom, userRom);

if (allowZoomFalseOnly) {
  // Non-pixel / wide target: zoom must be disabled and the canvas must stay at native resolution.
  for (const [w, h, dpr, mobile] of [[1280, 1000, 1, false], [390, 844, 2, true]]) {
    for (const sc of [snes, gb]) {
      if (!sc) continue;
      await scenario(`allow_zoom=false: ${sc.slug} at ${w}x${h}`, async (p) => {
        await p.setViewport(w, h, dpr, mobile);
        await p.load(sc.slug);
        await p.until('ready', async () => (await p.state()).ready === true);
        const check = await p.eval(`(() => {
          const btn = document.getElementById('btn-zoom');
          const c = document.getElementById(${sc.player === 'binjgb' ? '"gb-canvas"' : '"snes-canvas"'});
          return { disabled: btn.disabled, label: btn.textContent,
            w: c.getBoundingClientRect().width, h: c.getBoundingClientRect().height };
        })()`);
        ok(check.disabled === true, `${sc.slug}: #btn-zoom is not disabled`);
        ok(check.label === 'Zoom: Native (1x)', `${sc.slug}: unexpected zoom label ${check.label}`);
        const before = await p.state();
        await p.eval("document.getElementById('btn-zoom').click()");
        await sleep(150);
        const after = await p.state();
        ok(after.allowZoom === false && after.zoom === 1, `${sc.slug}: zoom changed despite allow_zoom=false`);
        const native = sc.player === 'binjgb' ? [160, 144] : [256, 224];
        ok(check.w <= native[0] + 1 && check.h <= native[1] + 1 &&
          Math.abs(Math.round(check.w * dpr) % native[0]) <= 1,
          `${sc.slug}: canvas is ${check.w}x${check.h} at dpr ${dpr}, expected <= native ${native[0]}x${native[1]} with integer device pixels`);
      });
    }
  }
} else {
  await scenario('computeCanvasFit honours dpr and responsive triggers', async (p) => {
    await p.load(gb.slug);
    await p.until('showcase api', async () => p.eval('typeof window.__dmkShowcase !== "undefined"'));
    await p.until('ready', async () => (await p.state()).ready === true);
    for (const dpr of [1, 1.25, 1.5, 2]) {
      const fit = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 300, ${dpr}, null, 'auto', false, true)`);
      ok(fit.useResponsiveFit === false && fit.scale === 1, `computeCanvasFit(300, ${dpr}) expected CSS scale 1: ${JSON.stringify(fit)}`);
      const zero = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 0, ${dpr}, null, 'auto', false, true)`);
      ok(zero.useResponsiveFit === false && zero.scale >= 1, `computeCanvasFit(0, ${dpr}) invalid: ${JSON.stringify(zero)}`);
    }
    // A max_integer_scale cap is a CSS factor, not a device-pixel multiple.
    const capped = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 1024, 2, 3, 3, false, true)`);
    ok(capped.scale === 3 && capped.width === '480px' && capped.height === '432px',
      `computeCanvasFit must cap at 3 CSS steps at dpr 2: ${JSON.stringify(capped)}`);
    const cappedRequest = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 1024, 2, 3, 99, false, true)`);
    ok(cappedRequest.scale === 3, `requested zoom above cap leaked through: ${JSON.stringify(cappedRequest)}`);
    const narrow = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 120, 1, 4, 'auto', true, true)`);
    ok(narrow.useResponsiveFit === true, 'narrow host should use responsive fit');
    const fitMode = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 300, 1, 4, 'fit', false, true)`);
    ok(fitMode.useResponsiveFit === true, 'fit mode should use responsive fit');
  });

  await scenario('zoom cycle and theater mode apply to both players and reset on no-player stage', async (p) => {
    await p.setViewport(1280, 1000, 1, false);
    for (const sc of [gb, snes]) {
      await p.load(sc.slug);
      await p.until('ready', async () => (await p.state()).ready === true);
      const start = await p.state();
      ok(start.zoom === start.allowZoom * 2 || start.zoom === 1,
        `${sc.slug}: default_scale not consumed (zoom=${start.zoom})`);
      const cycle = ["1x", "fit", "auto"];
      for (const step of cycle) {
        await p.eval("document.getElementById('btn-zoom').click()");
        await sleep(120);
      }
      const afterCycle = await p.state();
      ok(afterCycle.zoom === 1 || afterCycle.zoom === "fit" || afterCycle.zoom === "auto",
        `${sc.slug}: unexpected zoom after cycle ${JSON.stringify(afterCycle.zoom)}`);
      const beforeTheater = (await p.state()).theater;
      await p.eval("document.getElementById('btn-theater').click()");
      await sleep(150);
      const withTheater = await p.eval(`({
        theater: __dmkShowcase.state.theater,
        cls: document.querySelector('.workspace').classList.contains('theater-mode'),
        pressed: document.getElementById('btn-theater').getAttribute('aria-pressed'),
      })`);
      ok(withTheater.theater !== beforeTheater && withTheater.cls === withTheater.theater && withTheater.pressed === String(withTheater.theater),
        `${sc.slug}: theater did not toggle ${JSON.stringify(withTheater)} from ${beforeTheater}`);
      if (!withTheater.theater) {
        // Ensure the on-state also applies (e.g. after a zoom cycle auto-engaged it).
        await p.eval("document.getElementById('btn-theater').click()");
        await sleep(150);
        const on = await p.eval(`({
          theater: __dmkShowcase.state.theater,
          cls: document.querySelector('.workspace').classList.contains('theater-mode'),
        })`);
        ok(on.theater === true && on.cls === true, `${sc.slug}: theater cannot be turned on ${JSON.stringify(on)}`);
      }
    }
    const noneSc = manifest.showcases.find((s) => s.player === 'none');
    if (noneSc) {
      await p.load(noneSc.slug);
      await sleep(700);
      const cleared = await p.eval(`({
        theater: __dmkShowcase.state.theater,
        cls: document.querySelector('.workspace').classList.contains('theater-mode'),
        zoomHidden: document.getElementById('btn-zoom').classList.contains('hidden'),
      })`);
      ok(cleared.theater === false && cleared.cls === false && cleared.zoomHidden === true,
        `no-player stage did not reset theater/controls ${JSON.stringify(cleared)}`);
    }
  });

  await scenario('narrow viewport has no layout spill and SNES rotation settles', async (p) => {
    await p.setViewport(390, 844, 2, true);
    await p.load(snes.slug);
    await p.until('SNES running', async () => { const s = await p.state(); return s.backend === 'snes' && s.ready && s.frames > 0; });
    const noSpill = async (width) => {
      const metrics = await p.eval(`(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth,
        canvas: (() => { const c = document.getElementById('snes-canvas'); const host = c.parentElement;
          return { cw: c.getBoundingClientRect().width, pw: host.getBoundingClientRect().width }; })(),
        btnOverflow: [...document.querySelectorAll('.topbar-actions .btn')].filter((b) => {
          const r = b.getBoundingClientRect(); return r.width > 0 && (b.scrollWidth > b.clientWidth || b.scrollHeight > b.clientHeight);
        }).map((b) => b.id || b.textContent),
      }))()`);
      ok(metrics.scrollWidth <= width, `${width}px: document scrollWidth=${metrics.scrollWidth}`);
      ok(metrics.clientWidth <= width, `${width}px: document clientWidth=${metrics.clientWidth}`);
      ok(metrics.canvas.cw <= metrics.canvas.pw + 1, `${width}px: SNES canvas wider than its host`);
      ok(metrics.btnOverflow.length === 0, `${width}px: header buttons overflow ${JSON.stringify(metrics.btnOverflow)}`);
    };
    await noSpill(390);
    await p.setViewport(320, 640, 2, true);
    await sleep(400);
    await noSpill(320);
    await p.setViewport(844, 390, 2, true);
    await sleep(400);
    await p.until('frames advance after landscape', async () => p.advances(300));
    await noSpill(844);
    await p.setViewport(320, 640, 2, true);
    await sleep(500);
    await p.until('frames advance after returning to portrait', async () => p.advances(300));
    await noSpill(320);
    for (const sc of [gb, manifest.showcases.find((s) => s.player === 'none')].filter(Boolean)) {
      await p.load(sc.slug);
      await sleep(700);
      await noSpill(320);
    }
  });

for (const how of ['reset button', 'R key']) {
  await scenario(`upload a .gb over a SNES showcase, then ${how}`, async (p) => {
    await p.load(snes.slug);
    await p.until('SNES running', async () => { const s = await p.state(); return s.backend === 'snes' && s.ready && s.frames > 0; });
    ok(await p.advances(), 'SNES frame count (QA state) does not advance while SNES runs');
    await p.upload(userRom);
    await p.until('GB backend', async () => (await p.state()).backend === 'gb');
    const check = async (when) => {
      const l = await p.layout();
      ok(l.gbVisible, `${when}: Game Boy canvas is not visible`);
      ok(!l.snesVisible, `${when}: SNES stage still visible`);
      ok(l.activeTabs === 0, `${when}: stale cartridge tab still selected`);
      ok(!l.downloadShown, `${when}: stale download link still shown`);
      ok(await p.advances(), `${when}: Game Boy canvas is not running`);
    };
    await check('after upload');
    if (how === 'reset button') await p.eval("document.getElementById('btn-reset').click()"); else await p.key('KeyR', 'r');
    await sleep(500);
    await check('after ' + how);
  });
}

await scenario('GB to SNES with a delayed .sfc: Reset and R do not resurrect the Game Boy', async (p) => {
  await p.load(gb.slug);
  await p.until('GB running', async () => (await p.state()).backend === 'gb');
  await p.send('Fetch.enable', { patterns: [{ urlPattern: '*' + snes.rom_url.split('/').pop() }] });
  await p.eval(`document.querySelector('.cart-btn[data-slug="${snes.slug}"]').click()`);
  await p.until('.sfc request held', async () => p.paused.length > 0);
  await p.eval("document.getElementById('btn-reset').click()");
  await p.key('KeyR', 'r');
  await sleep(400);
  await p.send('Fetch.continueRequest', { requestId: p.paused[0] });
  await p.until('SNES running', async () => { const s = await p.state(); return s.backend === 'snes' && s.ready && s.frames > 0; });
  await sleep(600);
  const s = await p.state();
  ok(s.backend === 'snes', 'Game Boy was resurrected over the loading SNES cartridge: backend=' + s.backend);
  const l = await p.layout();
  ok(l.snesVisible && !l.gbVisible, 'SNES stage is not the visible one');
  ok(await p.advances(), 'QA frame count does not track the SNES');
});

await scenario('slow .gb file read does not land after a switch to SNES', async (p) => {
  await p.load(gb.slug);
  await p.until('GB running', async () => (await p.state()).backend === 'gb');
  await p.eval(`(() => { const orig = File.prototype.arrayBuffer;
    File.prototype.arrayBuffer = function () { return this.name === 'slow.gb' ? new Promise((r) => { window.__release = () => r(orig.call(this)); }) : orig.call(this); }; })()`);
  await p.upload(slowRom);
  await p.until('read pending', async () => p.eval('typeof window.__release === "function"'));
  await p.eval(`document.querySelector('.cart-btn[data-slug="${snes.slug}"]').click()`);
  await p.until('SNES running', async () => { const s = await p.state(); return s.backend === 'snes' && s.ready; });
  await p.eval('window.__release()');
  await sleep(800);
  const s = await p.state();
  ok(s.backend === 'snes', 'stale file read booted the Game Boy over the SNES: backend=' + s.backend);
  ok((await p.layout()).snesVisible, 'SNES stage hidden by stale upload');
});

for (const from of [gb, snes]) {
  if (!none || !from) continue;
  await scenario(`${from.slug} to the no-player ${none.slug}: emulator stops, Reset and R do not resurrect it`, async (p) => {
    await p.load(from.slug);
    await p.until('emulator running', async () => { const s = await p.state(); return s.ready && s.frames > 0; });
    await p.eval(`document.querySelector('.cart-btn[data-slug="${none.slug}"]').click()`);
    await p.until('no-player backend', async () => (await p.state()).backend === 'none');
    const check = async (when) => {
      const s = await p.state();
      ok(s.backend === 'none' && !s.ready, `${when}: an emulator is still or again running (backend=${s.backend})`);
      const l = await p.layout();
      ok(!l.gbVisible && !l.snesVisible, `${when}: a game canvas is still visible`);
      const f = await p.eval(`(() => { const v = (id) => { const e = document.getElementById(id); const r = e && e.getBoundingClientRect(); return Boolean(r && r.width > 0 && r.height > 0); };
        return { stage: v('clip-stage'), download: v('btn-download'), reset: v('btn-reset') }; })()`);
      ok(f.stage && f.download && !f.reset, `${when}: clip stage/download not shown correctly ${JSON.stringify(f)}`);
    };
    await check('after switch');
    await p.eval("document.getElementById('btn-reset').click()");
    await p.key('KeyR', 'r');
    await sleep(800);
    await check('after Reset and R');
  });
}

}

let failed = false;
for (const [name, err] of results) { console.log(`${err ? 'FAIL' : 'ok  '} ${name}${err ? '\n     ' + err : ''}`); if (err) failed = true; }
cleanup();
process.exit(failed ? 1 : 0);
