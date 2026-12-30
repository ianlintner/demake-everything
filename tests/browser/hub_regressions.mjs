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

const locked = manifest.showcases.filter(sc => sc.display_policy?.allow_zoom === false &&
    (sc.player === 'binjgb' || sc.player === 'lakesnes'));
if (allowZoomFalseOnly && !locked.length) throw new Error('no playable showcase with display_policy.allow_zoom === false');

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
    this.targetId = t.id;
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
  async click(selector) {
    const { x, y, hit } = await this.eval(`(async () => {
      const button = document.querySelector(${JSON.stringify(selector)});
      button.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
      await new Promise(requestAnimationFrame);
      const r = button.getBoundingClientRect();
      const x = r.left + r.width / 2, y = r.top + r.height / 2;
      return { x, y, hit: button.contains(document.elementFromPoint(x, y)) };
    })()`);
    if (!hit) throw new Error(`target obscured: ${selector}`);
    for (const type of ['mousePressed', 'mouseReleased']) {
      await this.send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 });
    }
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
  finally {
    // Retire each emulator before the next case; hidden tabs otherwise retain CPU and GPU resources.
    if (page.targetId) await fetch(`http://127.0.0.1:${port}/json/close/${page.targetId}`);
    page.ws?.close();
  }
}
const ok = (cond, msg) => { if (!cond) throw new Error(msg); };


if (allowZoomFalseOnly) {
  // Non-pixel / wide target: zoom must be disabled and the canvas must stay at native resolution.
  for (const [w, h, dpr, mobile] of [[1280, 1000, 1, false], [390, 844, 2, true]]) {
    for (const sc of locked) {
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
        ok(!before.allowZoom && before.zoom === 1, `${sc.slug}: wrong native zoom before click`);
        await p.click('#btn-zoom');
        await sleep(150);
        const after = await p.state();
        ok(after.allowZoom === false && after.zoom === 1, `${sc.slug}: zoom changed despite allow_zoom=false`);
        const native = sc.player === 'binjgb' ? [160, 144] : [256, 224];
        ok(Math.round(check.w) === native[0] && Math.round(check.h) === native[1],
          `${sc.slug}: canvas is ${check.w}x${check.h}, expected native ${native[0]}x${native[1]}`);
      });
    }
  }
} else {
  const gbRom = join(site, gb.rom_url);
  const slowRom = join(tmp, 'slow.gb');
  copyFileSync(gbRom, slowRom);
  const userRom = join(tmp, 'mine.gb');
  copyFileSync(gbRom, userRom);

  // Measure the visible canvas, not just the requested scale or a hidden sibling.
  const screen = async (p, sc) => {
    const id = sc === snes ? 'snes-canvas' : 'gb-canvas';
    const m = await p.eval(`(() => {
      const c = document.getElementById('${id}');
      const r = c.getBoundingClientRect();
      return { w: r.width, h: r.height, host: c.parentElement.clientWidth, dpr: devicePixelRatio };
    })()`);
    const [w, h] = sc === snes ? [256, 224] : [160, 144];
    ok(m.w > 0 && m.w <= m.host + .5 && Math.abs(m.w * h / w - m.h) < .1,
      `${id} hidden, stretched or clipped: ${JSON.stringify(m)}`);
    return m;
  };

  await scenario('fractional DPR fits the live handheld and SNES canvases', async (p) => {
    await p.setViewport(320, 640, 1.5, true);
    await p.load(gb.slug);
    await p.until('GB ready', async () => (await p.state()).ready);
    await p.click('#btn-zoom');
    for (const sc of [gb, snes]) {
      if (sc === snes) {
        await p.click(`.cart-btn[data-slug="${sc.slug}"]`);
        await p.until('SNES ready', async () => (await p.state()).backend === 'snes');
      }
      const [w, h] = sc === gb ? [160, 144] : [256, 224];
      for (const [width, dpr] of [[320, 1.5], [1280, 1.25], [1280, 1.5], [1280, 2]]) {
        await p.setViewport(width, width === 320 ? 640 : 1000, dpr, width === 320);
        await p.eval('new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))))');
        const m = await screen(p, sc);
        const factor = Math.floor(dpr);
        ok(m.dpr === dpr && (await p.state()).zoom === 1, `expected 1x at DPR ${dpr}`);
        if (m.host >= w) {
          ok(Math.abs(m.w * dpr - w * factor) < .1 && Math.abs(m.h * dpr - h * factor) < .1,
            `${sc.slug} wrong device pixels: ${JSON.stringify(m)}`);
        } else {
          ok(Math.abs(m.w - m.host) < .5, `undersized ${sc.slug}: ${JSON.stringify(m)}`);
        }
      }
    }
  });

  // Low-density DPR matrix on the desktop 1280x1000 package. A fresh context
  // per (DPR, mode); GB first, then SNES: 6 DPRs x 2 modes x 2 players = 24
  // real-canvas observations. Modes: explicit 1x through the real zoom
  // control (Auto -> 1), and a response-only cloned manifest with
  // allow_zoom=false (default_scale and max_integer_scale forced to 1) --
  // the ROMs are never modified. DPR overrides are CDP device metrics; no
  // claim is made that they reproduce real user zoom.
  // Ample hosts assert native backing dimensions, aspect, no host/page
  // spill, advancing frames, and rect * actual DPR ~= native *
  // max(1, floor(DPR)) per axis. Sub-unit DPRs exercise the one-device-
  // pixel floor: the CSS size then exceeds the nominal native size (e.g.
  // SNES at DPR 0.9: 256x224 device pixels, ~284.44x248.89 CSS px), which
  // is the documented exception to a CSS-only limit -- all eight such
  // cases must still fit the host.
  const subUnitExceedances = { count: 0 };
  const observe1x = async (p, sc, dpr, expectLock) => {
    const id = sc === snes ? 'snes-canvas' : 'gb-canvas';
    const [nw, nh] = sc === snes ? [256, 224] : [160, 144];
    const framesBefore = (await p.state()).frames;
    let state = await p.state();
    // The first frames can land before the rAF loop settles; require an
    // advance over a fresh window, retrying briefly instead of asserting
    // on a stale read.
    for (let attempt = 0; attempt < 3 && state.frames <= framesBefore; attempt += 1) {
      await sleep(300);
      state = await p.state();
    }
    ok(state.frames > framesBefore, `${sc.slug} at DPR ${dpr}: frames not advancing (${framesBefore} -> ${state.frames})`);
    const m = await p.eval(`(() => {
      const c = document.getElementById('${id}');
      const r = c.getBoundingClientRect();
      const host = c.parentElement.getBoundingClientRect();
      return { w: r.width, h: r.height, bw: c.width, bh: c.height, hostW: c.parentElement.clientWidth,
        hostRight: host.right, right: r.right, hostBottom: host.bottom, bottom: r.bottom,
        hostLeft: host.left, left: r.left, hostTop: host.top, top: r.top,
        styleW: c.style.width, styleH: c.style.height,
        dpr: devicePixelRatio, scrollWidth: document.documentElement.scrollWidth, innerWidth: innerWidth };
    })()`);
    ok(m.bw === nw && m.bh === nh, `${sc.slug} at DPR ${dpr}: backing ${m.bw}x${m.bh}, expected native ${nw}x${nh}`);
    ok(Math.abs(m.dpr - dpr) < 1e-5, `${sc.slug}: devicePixelRatio ${m.dpr}, expected ${dpr} (CDP float error)`);
    ok(state.zoom === 1, `${sc.slug} at DPR ${dpr} (${expectLock ? 'locked' : 'manual'}): zoom ${state.zoom}, expected 1`);
    ok(state.allowZoom === !expectLock, `${sc.slug} at DPR ${dpr}: allowZoom ${state.allowZoom}, locked=${expectLock}`);
    const btn = await p.eval(`({ disabled: document.getElementById('btn-zoom').disabled, label: document.getElementById('btn-zoom').textContent })`);
    if (expectLock) {
      ok(btn.disabled === true && btn.label === 'Zoom: Native (1x)',
        `${sc.slug} at DPR ${dpr}: locked zoom button ${JSON.stringify(btn)}`);
      // Clicking a locked control must not change zoom through the real button.
      await p.click('#btn-zoom');
      const lockedAfter = await p.state();
      ok(lockedAfter.zoom === 1 && lockedAfter.allowZoom === false,
        `${sc.slug} at DPR ${dpr}: zoom moved after clicking a locked button: ${JSON.stringify(lockedAfter)}`);
    } else {
      ok(btn.disabled === false, `${sc.slug} at DPR ${dpr}: manual zoom button is disabled: ${JSON.stringify(btn)}`);
      ok(btn.label === 'Zoom: 1x', `${sc.slug} at DPR ${dpr}: manual 1x label is ${btn.label}`);
      // The button must be a real control: clicking 1x advances the cycle to
      // 2x, and clicking through the cycle returns to Auto. This proves the
      // achieved 1x came from the control, not an inherited preference.
      await p.click('#btn-zoom');
      const advanced = await p.state();
      ok(advanced.zoom === 2, `${sc.slug} at DPR ${dpr}: clicking manual 1x did not advance (zoom ${JSON.stringify(advanced.zoom)})`);
      for (let i = 0; i < sc.display_policy.max_integer_scale + 1; i += 1) await p.click('#btn-zoom');
      const cycled = await p.state();
      ok(cycled.zoom === 1, `${sc.slug} at DPR ${dpr}: zoom cycle did not return to 1x (zoom ${JSON.stringify(cycled.zoom)})`);
    }
    // Compare against the *actual* reported DPR: CDP hands back e.g.
    // 0.8999999761581421 for a 0.9 override. The requested CSS dimensions
    // are asserted at 1e-5 relative directly (style + rect within quantized
    // layout tolerance); DPR >= 1 keeps the pre-existing 0.1 px tolerance.
    const multiple = Math.max(1, Math.floor(m.dpr));
    const rectQuant = dpr < 1 ? dpr / 64 : 0.1;
    // Requested (inline-style) CSS dimensions at 1e-5 relative -- the
    // renderer computes these from the same DPR, so they must match
    // exactly up to float formatting. The measured rect is quantized
    // to 1/64 CSS px by layout, so it gets the quantization allowance.
    ok(Math.abs(parseFloat(m.styleW) - (nw * multiple) / m.dpr) <= 1e-5 * ((nw * multiple) / m.dpr) &&
      Math.abs(parseFloat(m.styleH) - (nh * multiple) / m.dpr) <= 1e-5 * ((nh * multiple) / m.dpr),
      `${sc.slug} at DPR ${dpr}: inline size ${m.styleW}x${m.styleH}, expected ${(nw * multiple) / m.dpr}x${(nh * multiple) / m.dpr}px`);
    ok(Math.abs(m.w - (nw * multiple) / m.dpr) <= rectQuant &&
      Math.abs(m.h - (nh * multiple) / m.dpr) <= rectQuant,
      `${sc.slug} at DPR ${dpr}: quantized rect ${m.w}x${m.h}, requested ${(nw * multiple) / m.dpr}x${(nh * multiple) / m.dpr}`);
    ok(Math.abs(m.h - (m.w * nh) / nw) <= 0.1,
      `${sc.slug} at DPR ${dpr}: aspect distorted: ${JSON.stringify(m)}`);
    ok(m.w > 0 && m.h > 0, `${sc.slug} at DPR ${dpr}: canvas collapsed: ${JSON.stringify(m)}`);
    ok(m.w <= m.hostW + .5 && m.right <= m.hostRight + .5 && m.bottom <= m.hostBottom + .5 &&
      m.left >= m.hostLeft - .5 && m.top >= m.hostTop - .5,
      `${sc.slug} at DPR ${dpr}: canvas spills its host: ${JSON.stringify(m)}`);
    ok(m.scrollWidth <= m.innerWidth, `${sc.slug} at DPR ${dpr}: page spills viewport: ${JSON.stringify(m)}`);
    if (dpr < 1) {
      // Negative control: a floor(dpr) device multiple is 0 here, so the
      // one-device-pixel floor must be visible -- a wrong device multiple
      // (floor(dpr) = 0) would make the requested-width assertion
      // (native * 1 at DPR 0.9 => 284.44 CSS px) fail by >1 CSS px. With
      // m.dpr reported by CDP, assert the wrong multiple is rejected.
      ok(Math.abs(m.w * m.dpr - nw * Math.floor(dpr)) > 1e-5 * nw,
        `${sc.slug} at DPR ${dpr}: device width matches the rejected floor(dpr) multiple`);
      ok(m.w > nw && m.h > nh,
        `${sc.slug} at DPR ${dpr}: expected the floor to exceed nominal CSS size, got ${m.w}x${m.h}`);
      subUnitExceedances.count += 1;
    }
    return m;
  };
  for (const dpr of [0.75, 0.9, 1, 1.25, 1.5, 2]) {
    for (const mode of ['manual-1x', 'allow-zoom-false']) {
      await scenario(`low-density ${mode} at DPR ${dpr}: GB then SNES`, async (p) => {
        await p.setViewport(1280, 1000, dpr, false);
        if (mode === 'allow-zoom-false') {
          const catalog = structuredClone(manifest);
          for (const sc of [gb, snes]) {
            const entry = catalog.showcases.find((s) => s.slug === sc.slug);
            Object.assign(entry.display_policy, { allow_zoom: false, max_integer_scale: 1, default_scale: 1 });
          }
          await p.send('Fetch.enable', { patterns: [{ urlPattern: '*/manifest.json' }] });
          await p.load(gb.slug);
          await p.until('manifest held', async () => p.paused.length > 0);
          await p.send('Fetch.fulfillRequest', { requestId: p.paused[0], responseCode: 200,
            responseHeaders: [{ name: 'Content-Type', value: 'application/json' }],
            body: Buffer.from(JSON.stringify(catalog)).toString('base64') });
        } else {
          await p.load(gb.slug);
        }
        await p.until('GB running', async () => (await p.state()).backend === 'gb' && (await p.state()).frames > 0);
        if (mode === 'manual-1x') {
          const st = await p.state();
          ok(st.allowZoom && st.zoom === 'auto', `GB at DPR ${dpr}: expected Auto on entry, got ${JSON.stringify(st)}`);
          await p.click('#btn-zoom');
          await p.until('GB 1x', async () => (await p.state()).zoom === 1);
        }
        await observe1x(p, gb, dpr, mode === 'allow-zoom-false');
        await p.click(`.cart-btn[data-slug="${snes.slug}"]`);
        await p.until('SNES running', async () => (await p.state()).backend === 'snes' && (await p.state()).frames > 0);
        if (mode === 'manual-1x') {
          // The manual preference may carry from GB (1x is compatible with
          // SNES max 3). Prove the control itself works for SNES: force
          // one click and require a state change from whatever carried,
          // then cycle back to 1x -- never accept an inherited 1x as proof.
          const before = (await p.state()).zoom;
          await p.click('#btn-zoom');
          const afterFirst = (await p.state()).zoom;
          ok(afterFirst !== before,
            `SNES at DPR ${dpr}: zoom button did not change state (${JSON.stringify(before)} -> ${JSON.stringify(afterFirst)})`);
          for (let i = 0; i < 10 && (await p.state()).zoom !== 1; i += 1) await p.click('#btn-zoom');
          ok((await p.state()).zoom === 1, `SNES at DPR ${dpr}: cycle did not return to 1x`);
        }
        await observe1x(p, snes, dpr, mode === 'allow-zoom-false');
      });
    }
  }
  if (subUnitExceedances.count !== 8)
    results.push(['low-density sub-unit exceedance count', `expected exactly eight sub-unit CSS exceedances, counted ${subUnitExceedances.count}`]);
  // Constrained host, separately: the one-device-pixel floor only applies
  // when the host fits it; a host narrower than the picture must fall back
  // to the responsive fit (width 100%, aspect preserved), even at DPR < 1.
  await scenario('low-density constrained host falls back to responsive fit', async (p) => {
    await p.setViewport(1280, 1000, 0.9, false);
    await p.load(gb.slug);
    await p.until('GB running', async () => (await p.state()).backend === 'gb' && (await p.state()).frames > 0);
    for (const sc of [gb, snes]) {
      if (sc === snes) {
        await p.click(`.cart-btn[data-slug="${sc.slug}"]`);
        await p.until('SNES running', async () => (await p.state()).backend === 'snes' && (await p.state()).frames > 0);
      }
      const id = sc === snes ? 'snes-canvas' : 'gb-canvas';
      const [nw, nh] = sc === snes ? [256, 224] : [160, 144];
      await p.eval(`(() => { const c = document.getElementById('${id}'); c.parentElement.style.maxWidth = '120px'; return true; })()`);
      await p.eval('new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))))');
      const m = await p.eval(`(() => {
        const c = document.getElementById('${id}'); const r = c.getBoundingClientRect();
        return { w: r.width, h: r.height, host: c.parentElement.clientWidth, style: c.style.width };
      })()`);
      ok(m.host > 0 && m.w > 0 && m.h > 0 && m.host < nw && m.w <= m.host + .5 && m.style === '100%' && Math.abs(m.h - (m.w * nh) / nw) <= .1,
        `${sc.slug} constrained at DPR 0.9: expected responsive fit, got ${JSON.stringify(m)}`);
      await p.eval(`(() => { const c = document.getElementById('${id}'); c.parentElement.style.maxWidth = ''; return true; })()`);
      await p.eval('new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))))');
      const restored = await p.eval(`(() => {
        const c = document.getElementById('${id}'); const r = c.getBoundingClientRect();
        return { w: r.width, h: r.height, host: c.parentElement.clientWidth };
      })()`);
      ok(restored.host >= nw && restored.w > 0 && restored.h > 0 && restored.w > nw && Math.abs(restored.h - (restored.w * nh) / nw) <= .1,
        `${sc.slug} ample host at DPR 0.9: floor not restored: ${JSON.stringify(restored)}`);
    }
  });

  for (const sc of [gb, snes]) {
    await scenario(`${sc.slug} keeps its proportions while the bezel shrinks`, async (p) => {
      await p.setViewport(1280, 1000, 2, false);
      await p.load(sc.slug);
      await p.until('running', async () => (await p.state()).frames > 0);
      const before = await screen(p, sc);
      // Force layout in the same turn, before a resize event or observer can run.
      const now = await p.eval(`(() => {
        const c = document.getElementById('${sc === snes ? 'snes' : 'gb'}-canvas');
        const host = c.parentElement;
        host.style.maxWidth = (c.width + 48) + 'px';
        const { width, height } = c.getBoundingClientRect();
        return { width, height, host: host.clientWidth, w: c.width, h: c.height };
      })()`);
      ok(before.w > now.host && now.host > now.w && now.width > 0 && now.width <= now.host + .5,
        `expected a constrained canvas: ${JSON.stringify({ before, now })}`);
      ok(Math.abs(now.width * now.h / now.w - now.height) < .1, `distorted during resize: ${JSON.stringify(now)}`);
      // No viewport or density change: the host alone must trigger an integer refit.
      await p.eval('new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))))');
      const after = await screen(p, sc);
      ok(after.w === now.w && after.h === now.h, `wrong settled size: ${JSON.stringify(after)}`);
    });
  }

  await scenario('theater increases the screen space on a phone and in landscape', async (p) => {
    await p.setViewport(390, 844, 2, true);
    await p.load(snes.slug);
    await p.until('SNES ready', async () => (await p.state()).backend === 'snes');
    for (const [w, h] of [[390, 844], [844, 390]]) {
      await p.setViewport(w, h, 2, true);
      await p.until('emulator advancing', async () => p.advances(200));
      const before = await screen(p, snes);
      await p.click('#btn-theater');
      const after = await screen(p, snes);
      ok(after.host > before.host && after.w > before.w,
        `${w}: Theater did not enlarge the picture (${before.w} to ${after.w})`);
      await p.click('#btn-theater');
      ok((await screen(p, snes)).w === before.w, 'theater toggle did not restore the original picture');
    }
  });

  await scenario('inspector renders non-bitmap displays; a local file does not inherit the TV policy', async (p) => {
    const catalog = structuredClone(manifest);
    const handheld = catalog.showcases.find(s => s.slug === gb.slug);
    const tv = catalog.showcases.find(s => s.slug === snes.slug);
    // Valid metadata variants injected into a private copy; the served cartridges never change.
    handheld.display_policy.default_scale = 1;
    Object.assign(tv.display_policy, { allow_zoom: false, max_integer_scale: 1, default_scale: 1 });
    const fixtures = [
      [{ ui_paradigm: 'line_printer', columns: 72, charset: 'ascii-upper' }, '72 cols'],
      [{ ui_paradigm: 'segment_lcd', segments: ['A', 'B', 'C'] }, '3 segments'],
      [{ ui_paradigm: 'vector', width: 1024, height: 768, persistence: 'storage' }, '1024×768 · storage'],
    ];
    for (const [i, [display]] of fixtures.entries()) {
      catalog.showcases.push({ ...handheld, slug: `display-${i}`, player: 'none', display });
    }
    await p.send('Fetch.enable', { patterns: [{ urlPattern: '*/manifest.json' }] });
    await p.load(gb.slug);
    await p.until('manifest held', async () => p.paused.length > 0);
    await p.send('Fetch.fulfillRequest', { requestId: p.paused[0], responseCode: 200,
      responseHeaders: [{ name: 'Content-Type', value: 'application/json' }],
      body: Buffer.from(JSON.stringify(catalog)).toString('base64') });
    await p.until('GB running', async () => (await p.state()).backend === 'gb');
    ok((await p.state()).zoom === 'auto', 'a manifest hint must not override Auto');
    await p.click('#btn-zoom');
    await p.click(`.cart-btn[data-slug="${snes.slug}"]`);
    await p.until('locked TV', async () => (await p.state()).backend === 'snes');
    ok(!(await p.state()).allowZoom && (await p.state()).zoom === 1, 'zoom did not lock');
    await p.upload(userRom);
    await p.until('upload running', async () => (await p.state()).backend === 'gb');
    const s = await p.state();
    ok(s.shell === 'handheld' && s.allowZoom && s.zoom === 'auto' && !s.slug, 'unsafe policy carry-over');
    ok(await p.eval(`!document.getElementById('btn-zoom').disabled && !location.hash`), 'stale URL or zoom lock');
    for (const [i, [, expected]] of fixtures.entries()) {
      await p.click(`.cart-btn[data-slug="display-${i}"]`);
      const label = await p.eval(`document.querySelectorAll('#panel-controls .spec-v')[1].textContent`);
      ok(label === expected, `expected ${expected}, got ${label}`);
    }
  });

  await scenario('computeCanvasFit honours dpr and responsive triggers', async (p) => {
    await p.load(gb.slug);
    await p.until('showcase api', async () => p.eval('typeof window.__dmkShowcase !== "undefined"'));
    await p.until('ready', async () => (await p.state()).ready === true);
    for (const dpr of [1, 1.25, 1.5, 2]) {
      for (const width of [0, 300]) {
        const cap = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, ${width}, ${dpr}, 1, 'auto', false, true)`);
        const pixels = dpr === 2 ? 2 : 1;
        ok(cap.scale === pixels && cap.width === `${160 * pixels / dpr}px` && cap.height === `${144 * pixels / dpr}px` &&
          cap.aspectRatio === '' && !cap.useResponsiveFit, `capped (${width}, ${dpr}): ${JSON.stringify(cap)}`);
      }
      const fit = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 300, ${dpr}, null, 'auto', false, true)`);
      const scale = Math.floor((300 * dpr) / 160);
      ok(fit.useResponsiveFit === false && fit.scale === scale, `computeCanvasFit(300, ${dpr}) expected scale ${scale}: ${JSON.stringify(fit)}`);
      const zero = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 0, ${dpr}, null, 'auto', false, true)`);
      ok(zero.useResponsiveFit === false && zero.scale >= 1, `computeCanvasFit(0, ${dpr}) invalid: ${JSON.stringify(zero)}`);
    }
    const capped = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 1024, 2, 3, 3, false, true)`);
    ok(capped.scale === 6 && capped.width === '480px' && capped.height === '432px',
       `3 CSS steps at DPR 2 must equal 6 device pixels: ${JSON.stringify(capped)}`);
    const above = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 1024, 2, 3, 99, false, true)`);
    ok(above.scale === 6 && above.width === capped.width, 'requested zoom exceeded max');
    const below = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 120, 1, 1, 'auto', false, true)`);
    ok(below.useResponsiveFit && below.width === '100%' && below.height === 'auto' &&
      below.aspectRatio === '160 / 144' && below.scale === null, 'native-only canvas must be able to shrink');
    const narrow = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 120, 1, 4, 'auto', true, true)`);
    ok(narrow.useResponsiveFit === true, 'narrow host should use responsive fit');
    const fitMode = await p.eval(`__dmkShowcase.computeCanvasFit(160, 144, 300, 1, 4, 'fit', false, true)`);
    ok(fitMode.useResponsiveFit === true, 'fit mode should use responsive fit');
  });

  await scenario('zoom cycle and theater mode apply to both players and reset on no-player stage', async (p) => {
    await p.setViewport(1280, 1000, 1, false);
    await p.load(gb.slug);
    for (const sc of [gb, snes]) {
      if (sc !== gb) await p.click(`.cart-btn[data-slug="${sc.slug}"]`);
      await p.until(sc.slug, async () => { const s = await p.state(); return s.slug === sc.slug && s.ready && s.frames > 0; });
      const initial = await p.state();
      const normal = await screen(p, sc);
      ok(initial.allowZoom && initial.zoom === 'auto' && !initial.theater, `${sc.slug}: not Auto on entry`);
      const cycle = [...Array.from({ length: sc.display_policy.max_integer_scale }, (_, i) => i + 1), 'fit', 'auto'];
      for (const step of cycle) {
        await p.click('#btn-zoom');
        const state = await p.state();
        ok(state.zoom === step, `${sc.slug}: expected ${step}, got ${state.zoom}`);
        if (typeof step === 'number') {
          const m = await screen(p, sc);
          ok(state.theater === (step >= 3), `${sc.slug}: wrong theater at ${step}`);
          ok(m.w === (sc === snes ? 256 : 160) * step, `${sc.slug}: ${step}x rendered at ${m.w}`);
        }
      }
      for (const enabled of [false, true, false]) {
        await p.click('#btn-theater');
        const result = await p.eval(`({
          theater: __dmkShowcase.state.theater,
          cls: document.querySelector('.workspace').classList.contains('theater-mode'),
          pressed: document.getElementById('btn-theater').getAttribute('aria-pressed'),
        })`);
        const m = await screen(p, sc);
        ok(enabled ? m.w > normal.w : m.w === normal.w, `${sc.slug}: theater did not resize the real canvas`);
        ok(result.theater === enabled && result.cls === enabled && result.pressed === String(enabled),
          `${sc.slug}: theater control and layout disagree: ${JSON.stringify(result)}`);
      }
    }
    if (none) {
      await p.click('#btn-theater');
      await p.click(`.cart-btn[data-slug="${none.slug}"]`);
      await p.until('clip', async () => (await p.state()).backend === 'none');
      const cleared = await p.eval(`({
        theater: __dmkShowcase.state.theater,
        cls: document.querySelector('.workspace').classList.contains('theater-mode'),
        zoomHidden: document.getElementById('btn-zoom').classList.contains('hidden'),
      })`);
      ok(!cleared.theater && !cleared.cls && cleared.zoomHidden, `clip state ${JSON.stringify(cleared)}`);
    }
  });

  await scenario('the selected cart owns the pending download and stale HTTP errors stay hidden', async (p) => {
    await p.load(snes.slug);
    await p.until('SNES playing', async () => (await p.state()).backend === 'snes');
    await p.send('Fetch.enable', { patterns: [{ urlPattern: '*' + gb.rom_url }] });
    await p.click(`.cart-btn[data-slug="${gb.slug}"]`);
    await p.until('GB cartridge held', async () => p.paused.length > 0);
    const selection = () => p.eval(`(() => {
      const link = document.getElementById('btn-download');
      return { active: document.querySelector('.cart-btn.active')?.dataset.slug, hash: location.hash,
        path: new URL(link.href).pathname, file: link.download, label: link.textContent };
    })()`);
    const pending = await selection();
    await p.click(`.cart-btn[data-slug="${snes.slug}"]`);
    await p.until('SNES restarted', async () => (await p.state()).backend === 'snes');
    await p.send('Fetch.fulfillRequest', { requestId: p.paused[0], responseCode: 404, body: '' });
    await p.until('GB failure delivered', async () => p.eval(`performance.getEntriesByType('resource').some(e =>
      e.name.endsWith(${JSON.stringify(gb.rom_url)}) && e.responseEnd > 0)`));
    ok(await p.advances(), 'emulation stopped after a stale GB failure');
    ok(await p.eval(`document.getElementById('emu-overlay').classList.contains('hidden')`), 'stale GB error shown');
    for (const [info, sc] of [[pending, gb], [await selection(), snes]]) {
      ok(info.active === sc.slug && info.hash === '#' + sc.slug && info.path === '/' + sc.rom_url &&
        info.file === sc.rom_filename && info.label === 'Download ' + sc.rom_ext,
        `${sc.slug}: tab, hash and download disagree: ${JSON.stringify(info)}`);
    }
  });

  await scenario('a late GB core cannot change the SNES URL', async (p) => {
    await p.send('Fetch.enable', { patterns: [{ urlPattern: '*/vendor/binjgb.wasm' }] });
    await p.load(gb.slug);
    await p.until('GB core held', async () => p.paused.length > 0);
    await p.click(`.cart-btn[data-slug="${snes.slug}"]`);
    await p.until('SNES playing', async () => (await p.state()).backend === 'snes');
    await p.send('Fetch.continueRequest', { requestId: p.paused[0] });
    await p.until('GB response received', async () => p.eval(`performance.getEntriesByType('resource').some(e =>
      e.name.endsWith('/vendor/binjgb.wasm') && e.responseEnd > 0)`));
    ok(await p.advances(), 'SNES frames stopped after GB response');
    const end = await p.state();
    ok(end.backend === 'snes' && end.slug === snes.slug && await p.eval('location.hash') === '#' + snes.slug,
       'tab, player and URL disagree after delayed core');
  });

  await scenario('narrow viewport has no layout spill and SNES rotation settles', async (p) => {
    await p.setViewport(390, 844, 2, true);
    await p.load(snes.slug);
    await p.until('SNES running', async () => { const s = await p.state(); return s.backend === 'snes' && s.ready && s.frames > 0; });
    const noSpill = async (width, sc = snes) => {
      if (sc !== none) await screen(p, sc);
      const metrics = await p.eval(`(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth,
        btnOverflow: [...document.querySelectorAll('.topbar-actions .btn')].filter((b) => {
          const r = b.getBoundingClientRect(); return r.width > 0 && (b.scrollWidth > b.clientWidth || b.scrollHeight > b.clientHeight);
        }).map((b) => b.id || b.textContent),
      }))()`);
      ok(metrics.scrollWidth <= width, `${width}px: document scrollWidth=${metrics.scrollWidth}`);
      ok(metrics.clientWidth <= width, `${width}px: document clientWidth=${metrics.clientWidth}`);
      ok(metrics.btnOverflow.length === 0, `${width}px: header buttons overflow ${JSON.stringify(metrics.btnOverflow)}`);
    };
    await p.setViewport(921, 775, 2, false);
    await noSpill(921);
    await p.setViewport(390, 844, 2, true);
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
    for (const sc of [gb, manifest.showcases.find((s) => s.target_id === 'gbc'), none].filter(Boolean)) {
      await p.click(`.cart-btn[data-slug="${sc.slug}"]`);
      await p.until(sc.slug, async () => {
        const s = await p.state();
        return s.slug === sc.slug && (sc === none ? s.backend === 'none' : s.backend === 'gb' && s.ready);
      });
      await noSpill(320, sc);
    }
  });

for (const how of ['reset button', 'R key']) {
  await scenario(`upload a .gb over a SNES showcase, then ${how}`, async (p) => {
    await p.load(snes.slug);
    await p.until('SNES running', async () => { const s = await p.state(); return s.backend === 'snes' && s.ready && s.frames > 0; });
    ok(await p.advances(), 'SNES frame count (QA state) does not advance while SNES runs');
    await p.click('#btn-zoom');
    await p.upload(userRom);
    await p.until('GB backend', async () => (await p.state()).backend === 'gb');
    const uploaded = await p.state();
    ok(uploaded.shell === 'handheld' && uploaded.zoom === 1, 'upload kept prior shell or lost zoom');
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
