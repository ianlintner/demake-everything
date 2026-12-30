#!/usr/bin/env node
// Headless-Chromium proof for web/mesh/ (CDP, no packages).
//   node tools/verify_web_mesh.mjs --site site --out DIR [--chromium PATH] [--check-hub]
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, resolve, normalize, sep } from 'node:path';

const args = process.argv.slice(2);
const values = (n) => args.flatMap((a, i) => (a === n ? [args[i + 1]] : []));
const site = resolve(values('--site')[0] ?? 'site');
const outDir = resolve(values('--out')[0] ?? join(tmpdir(), 'dmk-verify-mesh'));
const chromiumPath = values('--chromium')[0] ?? process.env.DMK_CHROMIUM ?? ['chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable']
  .map((n) => ['/usr/bin', '/usr/sbin', '/usr/local/bin'].map((d) => join(d, n)).find(existsSync)).find(Boolean);
const checkHub = args.includes('--check-hub');
const fail = (m) => { throw new Error(m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
if (!existsSync(join(site, 'mesh', 'index.html'))) fail(`no built mesh room at ${join(site, 'mesh')}`);
if (!chromiumPath) fail('chromium not found; pass --chromium PATH');
mkdirSync(outDir, { recursive: true });

const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.png': 'image/png', '.md': 'text/markdown', '.wasm': 'application/wasm', '.gb': 'application/octet-stream', '.sfc': 'application/octet-stream' };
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

const profile = mkdtempSync(join(tmpdir(), 'dmk-chromium-mesh-'));
const chrome = spawn(chromiumPath, ['--headless=new', '--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader',
  '--enable-unsafe-swiftshader', '--no-first-run', '--mute-audio', '--disable-extensions', '--disable-sync',
  '--disable-background-networking', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
  '--window-size=1280,900', 'about:blank'], { stdio: 'ignore' });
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
  async open() { await new Promise((res, rej) => { this.ws.onopen = res; this.ws.onerror = () => rej(new Error('devtools socket failed')); });
    this.ws.onmessage = (ev) => { const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) { const { res, rej } = this.pending.get(msg.id); this.pending.delete(msg.id);
        msg.error ? rej(new Error(msg.error.message)) : res(msg.result); }
      else if (msg.method) for (const h of this.handlers) h(msg.method, msg.params); }; }
  send(method, params = {}) { const id = ++this.id; this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((res, rej) => this.pending.set(id, { res, rej })); }
  on(h) { this.handlers.push(h); }
  async eval(expression) { const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) fail('in-page evaluation failed: ' + (r.exceptionDetails.exception?.description ?? r.exceptionDetails.text));
    return r.result.value; }
  close() { this.ws.close(); }
}
async function waitFor(cdp, expression, ms = 8000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { if (await cdp.eval(expression)) return true; await sleep(80); }
  return false;
}
const PAGE = `(() => { window.__v = {
  state: () => window.__dmkMesh.state,
  canvasVisible: () => { const c = document.getElementById('mesh-canvas'); return c.style.display !== 'none' && c.getBoundingClientRect().width > 0; },
  sheet: () => { const i = document.getElementById('dkc-sheet-img'); return { display: i.style.display, w: i.naturalWidth, h: i.naturalHeight }; },
  crt: () => document.getElementById('stage-wrap').classList.contains('crt-on'),
  budget: () => document.getElementById('budget-panel').textContent,
  demoValue: () => document.getElementById('demo-select').value,
  overflow: () => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth, cw: document.getElementById('mesh-canvas').getBoundingClientRect().width }),
  capture: () => { const c = document.getElementById('mesh-canvas'); const d = document.createElement('canvas');
    d.width = c.width; d.height = c.height; const ctx = d.getContext('2d'); ctx.drawImage(c, 0, 0);
    const px = Array.from(ctx.getImageData(0, 0, c.width, c.height).data);
    window.__lastPix = px; const set = new Set();
    for (let i = 0; i < px.length; i += 4) set.add(px[i] + ',' + px[i + 1] + ',' + px[i + 2]);
    return { distinct: set.size }; },
  diffVsLast: () => { const c = document.getElementById('mesh-canvas'); const d = document.createElement('canvas');
    d.width = c.width; d.height = c.height; const ctx = d.getContext('2d'); ctx.drawImage(c, 0, 0);
    const px = Array.from(ctx.getImageData(0, 0, c.width, c.height).data);
    const last = window.__lastPix || []; let diff = 0;
    for (let i = 0; i < px.length; i += 4) if (px[i] !== last[i] || px[i + 1] !== last[i + 1] || px[i + 2] !== last[i + 2]) diff++;
    const ratio = diff / (c.width * c.height); window.__lastPix = px; return ratio; },
}; return true; })()`;
async function openPage(port, problems, { url, width = 1280, height = 900, mobile = false, expectViewer = true } = {}) {
  const target = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json();
  const cdp = new Cdp(target.webSocketDebuggerUrl); await cdp.open();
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
  await cdp.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile });
  await cdp.send('Emulation.setFocusEmulationEnabled', { enabled: true });
  await cdp.send('Page.navigate', { url: `http://${origin}${url}` });
  if (expectViewer) { if (!(await waitFor(cdp, 'Boolean(window.__dmkMesh)'))) fail('viewer did not start'); }
  else if (!(await waitFor(cdp, 'Boolean(document.querySelector("#nav-mesh"))'))) fail('hub did not start');
  await cdp.eval(PAGE);
  return { cdp, target };
}
async function closePage(port, cdp, target) { cdp.close(); await fetch(`http://127.0.0.1:${port}/json/close/${target.id}`).catch(() => {}); }
async function shot(cdp, name) { const r = await cdp.send('Page.captureScreenshot', { format: 'png' });
  const file = join(outDir, name); writeFileSync(file, Buffer.from(r.data, 'base64')); return file; }
async function click(cdp, sel) { const ok = await cdp.eval(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return false; e.click(); return true; })()`);
  if (!ok) fail(`no element ${sel}`); }
async function drag(cdp, x0, y0, x1, y1) {
  const r = await cdp.eval(`(() => { const b = document.getElementById('mesh-canvas').getBoundingClientRect(); return { x: b.x, y: b.y, w: b.width, h: b.height }; })()`);
  const sx = r.x + r.w * x0, sy = r.y + r.h * y0, ex = r.x + r.w * x1, ey = r.y + r.h * y1;
  await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: sx, y: sy, button: 'left', buttons: 1, clickCount: 1 });
  for (let i = 1; i <= 8; i++) await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: sx + (ex - sx) * i / 8, y: sy + (ey - sy) * i / 8, button: 'left', buttons: 1 });
  await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: ex, y: ey, button: 'left', buttons: 0, clickCount: 1 });
  await sleep(200);
}

async function hover(cdp, x0, y0, x1, y1) {
  const r = await cdp.eval(`(() => { const b = document.getElementById('mesh-canvas').getBoundingClientRect(); return { x: b.x, y: b.y, w: b.width, h: b.height }; })()`);
  for (const [fx, fy] of [[x0, y0], [(x0 + x1) / 2, (y0 + y1) / 2], [x1, y1]])
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: r.x + r.w * fx, y: r.y + r.h * fy, button: 'none', buttons: 0 });
  await sleep(150);
}
const problems = [];
const port = await debuggerPort();
let consoleErrors = 0;

// --- Forced webgl2 full flow ---
{
  const { cdp, target } = await openPage(port, problems, { url: '/mesh/index.html?backend=webgl2' });
  if (!(await waitFor(cdp, 'window.__dmkMesh.state.loaded && window.__dmkMesh.state.frames > 0'))) fail('webgl2: not loaded');
  const st = await cdp.eval('window.__v.state()');
  if (st.rendererBackend !== 'webgl2') fail('webgl2: backend=' + st.rendererBackend);
  if (st.demoId !== 'retro_totem_ps1' || st.mode !== 'ps1') fail('webgl2: unexpected default ' + JSON.stringify(st));
  const cap = await cdp.eval('window.__v.capture()');
  if (cap.distinct <= 8) fail('webgl2: canvas blank distinct=' + cap.distinct);
  // Hover without pointerdown must not orbit.
  const hov0 = await cdp.eval('window.__v.state()');
  await hover(cdp, 0.2, 0.5, 0.8, 0.5);
  const hov1 = await cdp.eval('window.__v.state()');
  if (hov1.yaw !== hov0.yaw || hov1.pitch !== hov0.pitch) fail('webgl2: hover orbited camera ' + JSON.stringify({ hov0, hov1 }));
  await shot(cdp, 'mesh_desktop_ps1.png');
  await click(cdp, '#mode-n64');
  if (!(await waitFor(cdp, 'window.__dmkMesh.state.demoId === "retro_totem_n64" && window.__dmkMesh.state.frames > 2'))) fail('webgl2: n64 not loaded');
  const ratio = await cdp.eval('window.__v.diffVsLast()');
  if (!(ratio > 0.005)) fail('webgl2: PS1->N64 diffRatio ' + ratio);
  const st2 = await cdp.eval('window.__v.state()');
  if (st2.maxTexBytes !== 4096) fail('webgl2: n64 maxTexBytes ' + st2.maxTexBytes);
  if (!String(await cdp.eval('window.__v.budget()')).includes('4096')) fail('webgl2: budget HUD lacks 4096');
  await shot(cdp, 'mesh_desktop_n64.png');
  const yaw0 = st2.yaw;
  await drag(cdp, 0.3, 0.5, 0.7, 0.4);
  const st3 = await cdp.eval('window.__v.state()');
  if (Math.abs(st3.yaw - yaw0) < 1e-6) fail('webgl2: drag did not change yaw');
  const dragRatio = await cdp.eval('window.__v.diffVsLast()');
  if (!(dragRatio > 0.01)) fail('webgl2: drag diffRatio ' + dragRatio);
  await click(cdp, '#toggle-crt');
  if (!(await cdp.eval('window.__v.crt()'))) fail('webgl2: CRT toggle did not add .crt-on');
  await shot(cdp, 'mesh_desktop_crt.png');
  await click(cdp, '#mode-dkc');
  if (!(await waitFor(cdp, 'window.__dmkMesh.state.demoId === "retro_totem_dkc"'))) fail('webgl2: dkc not loaded');
  const sheet = await cdp.eval('window.__v.sheet()');
  if (sheet.w !== 256 || sheet.h !== 128) fail('webgl2: dkc sheet ' + JSON.stringify(sheet));
  // Upload crate glb + report
  const doc = await cdp.send('DOM.getDocument');
  const node = await cdp.send('DOM.querySelector', { nodeId: doc.root.nodeId, selector: '#mesh-upload' });
  await cdp.send('DOM.setFileInputFiles', { files: [join(site, 'mesh', 'demos', 'lowpoly_crate_ps1.glb'), join(site, 'mesh', 'demos', 'lowpoly_crate_ps1_report.json')], nodeId: node.nodeId });
  if (!(await waitFor(cdp, 'window.__dmkMesh.state.sourceKind === "upload" && window.__dmkMesh.state.loaded && window.__dmkMesh.state.frames > 0'))) fail('webgl2: upload not applied');
  const stU = await cdp.eval('window.__v.state()');
  if (stU.mode !== 'ps1') fail('webgl2: upload mode ' + stU.mode);
  // Report-applied proof: HUD/state must reflect the uploaded JSON, not parser fallbacks.
  const rep = JSON.parse(readFileSync(join(site, 'mesh', 'demos', 'lowpoly_crate_ps1_report.json'), 'utf8'));
  const repBudget = String(await cdp.eval('window.__v.budget()'));
  if (stU.tris !== rep.tris || stU.texBytes !== rep.tex_bytes || stU.maxTexBytes !== rep.max_tex_bytes || stU.usedColors !== rep.used_colors)
    fail('webgl2: upload report not applied to state ' + JSON.stringify({ stU, rep }));
  if (!repBudget.includes(`${rep.tris} / ${rep.max_tris}`) || !repBudget.includes(`${rep.tex_bytes} / ${rep.max_tex_bytes}`) || !repBudget.includes(`${rep.used_colors} / ${rep.max_colors}`))
    fail('webgl2: upload report not applied to budget HUD: ' + repBudget);
  if (!(await cdp.eval('window.__v.canvasVisible()'))) fail('webgl2: upload did not exit DKC view');
  await closePage(port, cdp, target);
}
// --- Forced webgl (WebGL1) ---
{
  const { cdp, target } = await openPage(port, problems, { url: '/mesh/index.html?backend=webgl' });
  if (!(await waitFor(cdp, 'window.__dmkMesh.state.loaded && window.__dmkMesh.state.frames > 0'))) fail('webgl: not loaded');
  const st = await cdp.eval('window.__v.state()');
  if (st.rendererBackend !== 'webgl') fail('webgl: backend=' + st.rendererBackend);
  if ((await cdp.eval('window.__v.capture()')).distinct <= 8) fail('webgl: blank canvas');
  await click(cdp, '#mode-n64');
  if (!(await waitFor(cdp, 'window.__dmkMesh.state.demoId === "retro_totem_n64" && window.__dmkMesh.state.frames > 2'))) fail('webgl: n64 not loaded');
  if (!((await cdp.eval('window.__v.diffVsLast()')) > 0.005)) fail('webgl: PS1->N64 diff too small');
  await closePage(port, cdp, target);
}
// --- Forced software2d ---
{
  const { cdp, target } = await openPage(port, problems, { url: '/mesh/index.html?backend=software2d' });
  if (!(await waitFor(cdp, 'window.__dmkMesh.state.loaded && window.__dmkMesh.state.frames > 0'))) fail('software2d: not loaded');
  const st = await cdp.eval('window.__v.state()');
  if (st.rendererBackend !== 'software2d') fail('software2d: backend=' + st.rendererBackend);
  if ((await cdp.eval('window.__v.capture()')).distinct <= 8) fail('software2d: blank canvas');
  await click(cdp, '#mode-n64');
  if (!(await waitFor(cdp, 'window.__dmkMesh.state.demoId === "retro_totem_n64" && window.__dmkMesh.state.frames > 2'))) fail('software2d: n64 not loaded');
  if (!((await cdp.eval('window.__v.diffVsLast()')) > 0.005)) fail('software2d: PS1->N64 diff too small');
  await closePage(port, cdp, target);
}
// --- Mobile viewports ---
for (const [w, h] of [[320, 640], [390, 844]]) {
  const { cdp, target } = await openPage(port, problems, { url: '/mesh/index.html?backend=software2d', width: w, height: h, mobile: true });
  if (!(await waitFor(cdp, 'window.__dmkMesh.state.loaded'))) fail(`mobile ${w}: not loaded`);
  const ov = await cdp.eval('window.__v.overflow()');
  if (ov.sw > ov.iw) fail(`mobile ${w}: horizontal overflow ${JSON.stringify(ov)}`);
  if (!(ov.cw <= ov.iw)) fail(`mobile ${w}: canvas wider than viewport ${JSON.stringify(ov)}`);
  if (w === 320) await shot(cdp, 'mesh_mobile_320.png');
  await closePage(port, cdp, target);
}
// --- Hub navigation ---
if (checkHub) {
  for (const w of [320, 390]) {
    const { cdp, target } = await openPage(port, problems, { url: '/', width: w, height: w === 320 ? 640 : 844, mobile: true, expectViewer: false });
    const info = await cdp.eval(`(() => {
      const ids = ['#nav-wiki', '#nav-mesh', '#nav-tty', '#nav-punch'];
      return ids.map((s) => { const e = document.querySelector(s); const r = e ? e.getBoundingClientRect() : null;
        return { id: s, href: e?.getAttribute('href'), visible: !!r && r.width > 0 && r.height > 0 }; }); })()`);
    for (const entry of info) if (!entry.visible) fail(`hub ${w}: ${entry.id} not visible`);
    if (info[1].href !== './mesh/index.html' || info[2].href !== './tty/' || info[3].href !== './punch/') fail(`hub ${w}: bad hrefs ${JSON.stringify(info)}`);
    // Tab order: focus first, then Tab through.
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab' });
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab' });
    const order = [];
    for (let i = 0; i < 12; i++) {
      const id = await cdp.eval('document.activeElement?.id || ""');
      if (['nav-wiki', 'nav-mesh', 'nav-tty', 'nav-punch'].includes(id) && !order.includes(id)) order.push(id);
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab' });
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab' });
      await sleep(50);
    }
    const pos = ['nav-wiki', 'nav-mesh', 'nav-tty', 'nav-punch'].map((id) => order.indexOf(id));
    if (pos.some((p) => p < 0) || !(pos[0] < pos[1] && pos[1] < pos[2] && pos[2] < pos[3]))
      fail(`hub ${w}: tab order ${JSON.stringify(order)}`);
    // Real click on #nav-mesh (scroll into view first: Tab focus scrolls it off-screen).
    await cdp.eval('document.querySelector("#nav-mesh").scrollIntoView({ block: "center" })');
    await sleep(120);
    const rect = await cdp.eval(`(() => { const r = document.querySelector('#nav-mesh').getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`);
    await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: rect.x, y: rect.y, button: 'left', buttons: 1, clickCount: 1 });
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: rect.x, y: rect.y, button: 'left', buttons: 0, clickCount: 1 });
    if (!(await waitFor(cdp, 'Boolean(window.__dmkMesh) && window.__dmkMesh.state.loaded'))) fail(`hub ${w}: click on #nav-mesh did not load viewer`);
    await cdp.eval(PAGE);
    await closePage(port, cdp, target);
  }
  // TTY and punch links remain clickable (navigate away from hub).
  for (const [sel, needle] of [['#nav-tty', '/tty/'], ['#nav-punch', '/punch/']]) {
    const { cdp, target } = await openPage(port, problems, { url: '/', width: 1280, height: 900, expectViewer: false });
    await click(cdp, sel);
    if (!(await waitFor(cdp, `location.pathname.includes(${JSON.stringify(needle)})`, 5000))) fail(`hub: ${sel} did not navigate to ${needle}`);
    await closePage(port, cdp, target);
  }
}
consoleErrors = problems.filter((p) => p.startsWith('console.') || p.includes('uncaught') || p.includes('browser log')).length;
const foreign = problems.filter((p) => p.includes('foreign host')).length;
await finish();
if (problems.length) { console.error(problems.join('\n')); fail(`mesh verification problems (${problems.length})`); }
console.log('backendsVerified=webgl2,webgl,software2d consoleErrors=0 foreignRequests=0');
console.log(`screenshots=${join(outDir)}`);
