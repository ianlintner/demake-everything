#!/usr/bin/env node
// Headless-Chromium check of the built static site (DevTools protocol, no extra packages).
//
//   python3 -m dmk web -o site
//   node tools/verify_web_snes.mjs [--site site] [--out DIR] [--slug blockcraft-snes]... [--all] [--chromium PATH]
//
// For every showcase it fails on: a console error or uncaught exception; any network request to a host
// other than the local static server; a blank canvas; a canvas that does not change over 60 frames.
// For SNES showcases it also presses START with real key events and fails when, one second later, the
// picture is still the title screen. The BlockCraft title scrolls and cycles its palette (every frame
// differs), so "unchanged" cannot mean pixel-equal: instead the title's own static UI (pixels that never
// change across 1.5 s of title frames) must be gone. An idle control checks that it stays without input;
// --no-start-key skips the key and the run must then FAIL.
// Game Boy showcases sit on a static "press start" screen, so their change check may use a START key press.
// The page is driven only through input events; the canvas is merely read back to judge the result.
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, resolve, normalize, sep } from 'node:path';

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
const flag = (n) => args.includes(n);
const values = (n) => args.flatMap((a, i) => (a === n ? [args[i + 1]] : []));
const site = resolve(values('--site')[0] ?? 'site');
const outDir = resolve(values('--out')[0] ?? join(tmpdir(), 'dmk-verify-web'));
const chromiumPath = values('--chromium')[0] ?? findChromium();

const MIN_FRAMES = 60;          // rAF callbacks sampled for the "canvas changes" check
const MIN_WATCH_MS = 1500;      // ... and at least this long, so a slow blink is still seen
const START_SETTLE_MS = 1000;   // wait after START before judging the picture
const MIN_STATIC_FRACTION = 0.02; // the title must keep at least this share of pixels constant to be judged
const TITLE_KEPT_IDLE = 0.95;     // share of those pixels that must remain with no input (control)
const TITLE_KEPT_AFTER_START = 0.5; // ... and at most this share one second after START
const GBC_MIN_COLOURS = 4;        // a Game Boy Color ROM must show more distinct colours than a DMG's four shades

const fail = (msg) => { throw new Error(msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

if (!existsSync(join(site, 'index.html'))) fail(`no built site at ${site} (run: python3 -m dmk web -o site)`);
if (!chromiumPath) fail('chromium not found; pass --chromium PATH');
const manifest = JSON.parse(readFileSync(join(site, 'manifest.json'), 'utf8'));
let slugs = values('--slug');
if (flag('--all')) slugs = manifest.showcases.map((s) => s.slug);
if (!slugs.length) slugs = ['blockcraft-snes'];
for (const s of slugs) if (!manifest.showcases.some((x) => x.slug === s)) fail(`unknown showcase ${s}`);

// ---- local static server ----
const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
  '.wasm': 'application/wasm', '.png': 'image/png', '.gb': 'application/octet-stream', '.gbc': 'application/octet-stream',
  '.sfc': 'application/octet-stream', '.nes': 'application/octet-stream', '.mp4': 'video/mp4' };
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
const profile = mkdtempSync(join(tmpdir(), 'dmk-chromium-'));
const chrome = spawn(chromiumPath, ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run', '--mute-audio',
  '--disable-extensions', '--disable-sync', '--disable-background-networking', '--remote-debugging-port=0',
  `--user-data-dir=${profile}`, '--window-size=1280,1000', 'about:blank'], { stdio: 'ignore' });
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

// In-page helpers: read the canvas back (never drive the game).
const PAGE_HELPERS = `(() => {
  const state = {};
  const read = (id) => { const c = document.getElementById(id); return c.getContext('2d', { willReadFrequently: true }).getImageData(0, 0, c.width, c.height).data; };
  const hash = (d) => { let h = 2166136261; for (let i = 0; i < d.length; i += 4) { h = Math.imul(h ^ d[i] ^ (d[i + 1] << 8) ^ (d[i + 2] << 16), 16777619); } return h >>> 0; };
  const colors = (d) => { const s = new Set(); for (let i = 0; i < d.length; i += 4) s.add((d[i] << 16) | (d[i + 1] << 8) | d[i + 2]); return s.size; };
  // Title frames pooled before START: pixels that never changed across them are the title's static UI
  // (the dialog box and its text), whatever the scrolling and palette cycling background does.
  const learn = (d) => {
    if (!state.first) { state.first = new Uint8ClampedArray(d); state.stable = new Uint8Array(d.length / 4).fill(1); return; }
    for (let i = 0; i < d.length; i += 4) if (state.stable[i >> 2] && (d[i] !== state.first[i] || d[i + 1] !== state.first[i + 1] || d[i + 2] !== state.first[i + 2])) state.stable[i >> 2] = 0;
  };
  const stillThere = (d) => {
    let n = 0, same = 0;
    for (let i = 0; i < d.length; i += 4) if (state.stable[i >> 2]) { n++; if (d[i] === state.first[i] && d[i + 1] === state.first[i + 1] && d[i + 2] === state.first[i + 2]) same++; }
    return { stable: n, total: d.length / 4, kept: n ? same / n : 0 };
  };
  window.__verify = {
    // Sample the canvas on every animation frame; frames are pooled by distinct picture.
    watch: (id, minFrames, minMs, poolIt) => new Promise((resolve) => {
      const t0 = performance.now(); let frames = 0; const seen = new Set();
      const tick = () => {
        const d = read(id); frames++;
        const h = hash(d);
        seen.add(h);
        if (poolIt) learn(d);
        if (frames >= minFrames && performance.now() - t0 >= minMs) resolve({ frames, distinct: seen.size, colors: colors(d), ms: performance.now() - t0 });
        else requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    }),
    // Settle for ms, then compare the current picture against every pooled title frame.
    judge: async (id, ms) => {
      await new Promise((r) => setTimeout(r, ms));
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
      const d = read(id);
      return { colors: colors(d), ...stillThere(d) };
    },
    geometry: (id) => { const c = document.getElementById(id); const r = c.getBoundingClientRect();
      return { w: c.width, h: c.height, cssW: r.width, cssH: r.height, dpr: devicePixelRatio, rendering: getComputedStyle(c).imageRendering, visible: r.width > 0 && r.height > 0 }; },
  };
  return true;
})()`;

// Same fallback the hub uses when a manifest entry has no `player`.
const playerOf = (sc) => sc.player ?? (sc.target_id === 'snes' ? 'lakesnes' : ['gameboy', 'gbc'].includes(sc.target_id) ? 'binjgb' : 'none');

// Targets with no browser core: the page must show the download + clip stage and start no emulator.
async function checkNoPlayerStage(cdp, sc, problems, info, shot) {
  const stage = await cdp.eval(`(() => {
    const vis = (el) => { if (!el) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden'; };
    const dl = document.getElementById('btn-download'), video = document.getElementById('clip-video'), sheet = document.getElementById('clip-sheet');
    return { clipStage: vis(document.getElementById('clip-stage')), gb: vis(document.getElementById('gb-canvas')),
      snes: vis(document.getElementById('snes-canvas')), backend: __dmkShowcase.state.backend, ready: __dmkShowcase.state.ready,
      download: vis(dl), downloadText: dl.textContent.trim(), downloadHref: dl.getAttribute('href'),
      video: vis(video), videoSrc: video ? video.getAttribute('src') : null, videoError: video && video.error ? video.error.code : null,
      sheet: vis(sheet),
      emulatorButtons: ['btn-audio', 'btn-palette', 'btn-pause', 'btn-reset'].filter((id) => vis(document.getElementById(id))) };
  })()`);
  info.no_player = stage;
  if (!stage.clipStage) problems.push('#clip-stage is not visible');
  if (stage.gb) problems.push('#gb-canvas is visible on a no-player showcase');
  if (stage.snes) problems.push('#snes-canvas is visible on a no-player showcase');
  if (stage.backend !== 'none') problems.push(`state.backend is "${stage.backend}", expected "none"`);
  if (stage.ready) problems.push('an emulator is running on a no-player showcase');
  if (!stage.download) problems.push('#btn-download is not visible');
  if (stage.downloadText !== `Download ${sc.rom_ext}`) problems.push(`download button reads "${stage.downloadText}", expected "Download ${sc.rom_ext}"`);
  const romResp = await cdp.eval(`fetch(${JSON.stringify(stage.downloadHref)}).then((r) => r.ok ? r.arrayBuffer().then((b) => b.byteLength) : -r.status)`);
  if (!(romResp > 0)) problems.push(`download link ${stage.downloadHref} does not serve a ROM (${romResp})`);
  if (sc.clip_url) {
    if (!stage.video) problems.push('#clip-video is not visible although the showcase has a clip_url');
    else {
      // The clip file itself must be a real MP4 (ISO BMFF `ftyp` box). Whether this Chromium build can decode
      // H.264 is a property of the build (open-source Chromium cannot), so a decode error is reported, not failed.
      const head = await cdp.eval(`fetch(${JSON.stringify('./' + sc.clip_url)}).then((r) => r.ok ? r.arrayBuffer().then((b) => Array.from(new Uint8Array(b).slice(4, 12))) : [])`);
      if (String.fromCharCode(...head.slice(0, 4)) !== 'ftyp') problems.push(`${sc.clip_url} is not a served MP4 (no ftyp box)`);
      if (stage.videoError) info.clip_decode_note = `MediaError ${stage.videoError} (decoder not available in this Chromium build)`;
    }
  } else if (sc.contact_sheet_url && !stage.sheet) problems.push('no clip: the contact sheet fallback is not visible');
  if (stage.emulatorButtons.length) problems.push('emulator-only buttons are visible: ' + stage.emulatorButtons.join(', '));
  // Reset must stay a no-op: the R key may not boot anything.
  const key = { key: 'r', code: 'KeyR', windowsVirtualKeyCode: 82 };
  await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...key });
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...key });
  await sleep(300);
  const after = await cdp.eval('__dmkShowcase.state');
  if (after.backend !== 'none' || after.ready) problems.push(`R key started an emulator (backend ${after.backend})`);
  info.screenshots = [await shot('no-player')];
}

async function checkShowcase(portHttp, sc, report) {
  const player = playerOf(sc);
  const isSnes = player === 'lakesnes';
  const canvasId = isSnes ? 'snes-canvas' : 'gb-canvas';
  const problems = [];
  const info = { slug: sc.slug, target: sc.target_id };

  const target = await (await fetch(`http://127.0.0.1:${portHttp}/json/new?about:blank`, { method: 'PUT' })).json();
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
    }
  });
  for (const d of ['Runtime', 'Log', 'Network', 'Page']) await cdp.send(d + '.enable');
  await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 1000, deviceScaleFactor: 1, mobile: false });
  await cdp.send('Emulation.setFocusEmulationEnabled', { enabled: true });

  const shot = async (name) => {
    const r = await cdp.send('Page.captureScreenshot', { format: 'png' });
    const file = join(outDir, `${sc.slug}-${name}.png`);
    writeFileSync(file, Buffer.from(r.data, 'base64'));
    report(`  screenshot: ${file}`);
    return file;
  };

  await cdp.send('Page.navigate', { url: `http://${origin}/#${sc.slug}` });
  // Wait for the hub to boot the cartridge (canvas has pixels), without touching the game.
  await sleep(2000);
  await cdp.eval(PAGE_HELPERS);

  if (player === 'none') {
    await checkNoPlayerStage(cdp, sc, problems, info, shot);
    cdp.close();
    await fetch(`http://127.0.0.1:${portHttp}/json/close/${target.id}`).catch(() => {});
    info.problems = problems;
    return info;
  }

  const geo = await cdp.eval(`__verify.geometry(${JSON.stringify(canvasId)})`);
  if (!geo.visible) problems.push(`${canvasId} is not visible`);
  if (isSnes) {
    if (geo.w !== 256 || geo.h !== 224) problems.push(`snes canvas is ${geo.w}x${geo.h}, expected 256x224`);
    const devW = Math.round(geo.cssW * geo.dpr);
    if (devW % 256 !== 0) problems.push(`snes canvas is ${devW} device px wide: not an integer multiple of 256`);
    if (!/pixelated|crisp-edges/.test(geo.rendering)) problems.push(`image-rendering is "${geo.rendering}", not crisp`);
  }

  const watch = await cdp.eval(`__verify.watch(${JSON.stringify(canvasId)}, ${MIN_FRAMES}, ${MIN_WATCH_MS}, ${isSnes})`);
  Object.assign(info, { frames_sampled: watch.frames, distinct_pictures: watch.distinct, colors: watch.colors });
  if (watch.colors < 2) problems.push(`canvas is blank (${watch.colors} colour)`);
  let changed = watch.distinct >= 2;
  if (isSnes && !changed) problems.push(`canvas did not change over ${watch.frames} frames`);
  const titleShot = await shot(isSnes ? 'title' : 'running');

  if (isSnes) {
    // Idle control: with no input the title's static UI must still be on screen.
    const idle = await cdp.eval(`__verify.judge(${JSON.stringify(canvasId)}, ${START_SETTLE_MS})`);
    info.title_static_pixels = idle.stable;
    info.idle_title_kept = Number(idle.kept.toFixed(3));
    if (idle.stable < MIN_STATIC_FRACTION * idle.total)
      problems.push(`title has too little static UI (${idle.stable} px) to tell it from the game`);
    if (idle.kept < TITLE_KEPT_IDLE)
      problems.push(`idle control: only ${idle.kept.toFixed(3)} of the title's static pixels remain without input (need ${TITLE_KEPT_IDLE})`);

    const key = { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 };
    if (!flag('--no-start-key')) { // --no-start-key is a negative control: the run must then FAIL
      await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...key, text: '\r' });
      await sleep(150);
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...key });
    }
    const after = await cdp.eval(`__verify.judge(${JSON.stringify(canvasId)}, ${START_SETTLE_MS})`);
    info.after_start_title_kept = Number(after.kept.toFixed(3));
    info.after_start_colors = after.colors;
    if (after.colors < 2) problems.push('canvas is blank after START');
    if (after.kept > TITLE_KEPT_AFTER_START)
      problems.push(`canvas unchanged one second after START: ${after.kept.toFixed(3)} of the title's static pixels are still there (need <= ${TITLE_KEPT_AFTER_START})`);
    info.screenshots = [titleShot, await shot('after-start')];
  } else {
    if (!changed) {
      // Static title: a real START press must make the picture move (watched for 60 frames).
      const key = { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 };
      await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...key, text: '\r' });
      await sleep(150);
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...key });
      const again = await cdp.eval(`__verify.watch(${JSON.stringify(canvasId)}, ${MIN_FRAMES}, ${MIN_WATCH_MS}, false)`);
      info.after_start_distinct_pictures = again.distinct;
      info.static_title_then_start = true;
      changed = again.distinct >= 2;
    }
    if (!changed) problems.push('canvas did not change over 60 frames, nor after a START key press');
    info.screenshots = [titleShot];
    if (sc.target_id === 'gbc') {
      // A Game Boy Color ROM must draw in real colour: more than 4 distinct colours on the title or after START.
      let best = watch.colors;
      if (best <= GBC_MIN_COLOURS) {
        const key = { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 };
        await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...key, text: '\r' });
        await sleep(150);
        await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...key });
        best = Math.max(best, (await cdp.eval(`__verify.judge(${JSON.stringify(canvasId)}, ${START_SETTLE_MS})`)).colors);
      }
      info.gbc_colours = best;
      if (best <= GBC_MIN_COLOURS) problems.push(`gbc canvas shows only ${best} distinct colours (need more than ${GBC_MIN_COLOURS})`);
      const palette = await cdp.eval("getComputedStyle(document.getElementById('btn-palette')).display");
      if (palette !== 'none') problems.push('the DMG palette button is visible for a Game Boy Color ROM');
    }
  }

  cdp.close();
  await fetch(`http://127.0.0.1:${portHttp}/json/close/${target.id}`).catch(() => {});
  info.problems = problems;
  return info;
}

mkdirSync(outDir, { recursive: true });
let failed = false;
try {
  const port = await debuggerPort();
  for (const slug of slugs) {
    const sc = manifest.showcases.find((s) => s.slug === slug);
    console.log(`== ${slug} (${sc.target_id}, player ${playerOf(sc)})`);
    const info = await Promise.race([
      checkShowcase(port, sc, (l) => console.log(l)),
      sleep(60000).then(() => fail(`${slug}: timed out`)),
    ]);
    const { problems, screenshots, ...rest } = info;
    console.log('  ' + JSON.stringify(rest));
    if (problems.length) { failed = true; for (const p of problems) console.log('  FAIL: ' + p); } else console.log('  PASS');
  }
} catch (err) {
  failed = true;
  console.log('FAIL: ' + err.message);
}
cleanup();
console.log(failed ? 'verify_web_snes: FAILED' : 'verify_web_snes: all checks passed');
process.exit(failed ? 1 : 0);
