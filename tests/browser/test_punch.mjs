#!/usr/bin/env node
// Headless browser proof for the punch room: no console errors, no foreign
// requests, sample load + submit produces output, keyboard and editor work.
// Built-ins only: node:http static server + raw CDP over WebSocket.
// Usage: node tests/browser/test_punch.mjs --site <dir> [--chromium <path>]
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, mkdtempSync, readFileSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, resolve, normalize, sep } from 'node:path';

const args = process.argv.slice(2);
const arg = (n, d) => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : d; };
const site = resolve(arg('--site', 'site'));
const chromiumPath = arg('--chromium') ?? ['chromium', 'chromium-browser', 'google-chrome']
  .map((n) => ['/usr/bin', '/usr/sbin', '/usr/local/bin'].map((d) => join(d, n)).find(existsSync)).find(Boolean);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ok = (cond, msg) => { if (!cond) throw new Error(msg); };
if (!chromiumPath || !existsSync(join(site, 'punch', 'index.html'))) {
  console.log('need chromium and a built site with punch/'); process.exit(2);
}

const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json' };
const server = createServer((req, res) => {
  const file = join(site, normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)).replace(/\/$/, '/index.html'));
  if (!file.startsWith(site + sep) || !existsSync(file) || !statSync(file).isFile()) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { 'content-type': MIME[extname(file)] ?? 'application/octet-stream', 'cache-control': 'no-store' });
  res.end(readFileSync(file));
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const origin = `127.0.0.1:${server.address().port}`;
const tmp = mkdtempSync(join(tmpdir(), 'dmk-punch-'));
const chrome = spawn(chromiumPath, ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run',
  '--mute-audio', '--remote-debugging-port=0', `--user-data-dir=${join(tmp, 'profile')}`, 'about:blank'],
{ stdio: 'ignore' });
const cleanup = () => { try { chrome.kill('SIGKILL'); } catch {} try { server.close(); } catch {} try { rmSync(tmp, { recursive: true, force: true }); } catch {} };
process.on('exit', cleanup);
let port = 0;
for (let i = 0; i < 100 && !port; i++) {
  const f = join(tmp, 'profile', 'DevToolsActivePort');
  if (existsSync(f)) port = Number(readFileSync(f, 'utf8').split('\n')[0]); else await sleep(100);
}
ok(port, 'chromium DevTools port never appeared');

const errors = [];
const foreign = new Set();
let id = 0;
const pending = new Map();
const ws = new WebSocket(`ws://127.0.0.1:${port}/devtools/page/${(await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json()).id}`);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) {
    const { res, rej } = pending.get(m.id); pending.delete(m.id);
    m.error ? rej(new Error(m.error.message)) : res(m.result);
  } else if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
    errors.push(m.params.args.map((a) => a.value ?? a.description).join(' '));
  } else if (m.method === 'Runtime.exceptionThrown') {
    errors.push(m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text);
  } else if (m.method === 'Network.requestWillBeSent') {
    const url = m.params.request.url;
    if (/^https?:/.test(url) && !url.startsWith(`http://${origin}/`) && !url.startsWith(`http://127.0.0.1:${port}/`)) foreign.add(url);
  }
};
const send = (method, params = {}) => { const n = ++id; ws.send(JSON.stringify({ id: n, method, params })); return new Promise((res, rej) => pending.set(n, { res, rej })); };
const evalJs = async (expression) => {
  const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
  return r.result.value;
};
for (const d of ['Runtime', 'Page', 'DOM', 'Network']) await send(d + '.enable');
await send('Emulation.setFocusEmulationEnabled', { enabled: true });
await send('Page.navigate', { url: `http://${origin}/punch/index.html` });
await sleep(700);

const state = () => evalJs('JSON.parse(JSON.stringify(window.__dmkPunch.state))');
ok(await evalJs('Boolean(window.__dmkPunch && document.querySelector("#keyboard button"))'), 'room did not boot');
ok((await evalJs('document.querySelectorAll("#keyboard button").length')) > 40, 'keyboard was not built');

// Physical typing onto the active card (keydown events, not input events).
await evalJs('document.activeElement && document.activeElement.blur()');
for (const [key, code, vk] of [['A', 'KeyA', 65], ['B', 'KeyB', 66]]) {
  await send('Input.dispatchKeyEvent', { type: 'rawKeyDown', key, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk });
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk });
}
await sleep(80);
let s = await state();
ok(s.hasCard && s.activeCard.text.startsWith('AB'), 'physical typing did not punch a card');

// Load a sample and submit it.
await evalJs('document.querySelector("#sample-select").value = "HELLO"; document.querySelector("#sample-load").click()');
await sleep(120);
s = await state();
ok(s.cards.length >= 3, 'sample deck not loaded');
ok(s.activeCard.text.startsWith('AB'), 'loading lost the in-progress card');
await evalJs('document.querySelector("#submit-job").click()');
await sleep(120);
s = await state();
ok(/RC=\d+/.test(s.printerPreview) && s.diagnostics.length > 0, 'job produced no output or diagnostics');
ok(s.jobStatus === 'paused' && s.speed === '1x', 'submit did not prepare a paced job');

// CARD-ROOM:4 printer controls: instant speed drains the queue and paints green-bar ink.
await evalJs('document.querySelector("[data-speed=\'instant\']").click(); document.querySelector("#job-run").click()');
await sleep(150);
s = await state();
ok(s.jobStatus === 'done' && s.printerLines > 0 && s.printerPages >= 1, 'printer did not receive lines');
ok(s.speed === 'instant' && /RC=0000/.test(s.returnCodeText), 'speed / return code not published');
const painted = await evalJs('(() => { const c = document.querySelector("#fanfold-canvas"); const d = c.getContext("2d").getImageData(0, 0, c.width, Math.min(c.height, 64)).data; let n = 0; for (let i = 0; i < d.length; i += 4) if (d[i] !== d[0] || d[i+1] !== d[1] || d[i+2] !== d[2]) n++; return { w: c.width, h: c.height, varied: n }; })()');
ok(painted.w === 848 && painted.varied > 100, 'fanfold canvas is blank or the wrong width');
await evalJs('document.querySelector("#job-reset").click()');
ok((await state()).printerLines === 0, 'Reset did not clear the roll');

// Tear-off exports: Blob downloads stay client-side and produce real file bytes.
await evalJs('document.querySelector("#sample-load").click(); document.querySelector("#submit-job").click(); document.querySelector("[data-speed=\'instant\']").click(); document.querySelector("#job-run").click()');
await sleep(100);
await evalJs(`window.__tear = []; const old = URL.createObjectURL.bind(URL); URL.createObjectURL = (b) => { window.__tear.push(b); return old(b); };`);
for (const kind of ['txt', 'png', 'pdf']) await evalJs(`document.querySelector("#export-${kind}").click()`);
const tears = await evalJs(`Promise.all(window.__tear.map(async (b) => ({ type: b.type, size: b.size, head: Array.from(new Uint8Array(await b.slice(0, 8).arrayBuffer())), text: b.type === 'application/pdf' ? new TextDecoder().decode(await b.arrayBuffer()) : '' })))`);
ok(tears.length === 3, 'three tear-off downloads not offered');
ok(tears[0].type.startsWith('text/plain') && tears[0].size > 20, '.txt blob empty');
ok(tears[1].type === 'image/png' && tears[1].head.slice(0, 4).join(',') === '137,80,78,71', '.png blob is not a PNG');
ok(tears[2].type === 'application/pdf' && tears[2].head.slice(0, 4).join(',') === '37,80,68,70' && tears[2].text.startsWith('%PDF-1.4'), '.pdf blob is not a PDF');
ok(tears[2].text.includes('FORTRAN IV BATCH') && !tears[2].text.includes('[object Object]'), '.pdf blob has no printed lines');
await evalJs('document.querySelector("#job-reset").click()');

// Click a keypunch button, then switch to editor mode and edit the source.
await evalJs('document.querySelector("[data-action=\'feed\']").click()');
await sleep(80);
ok((await state()).hasCard, 'FEED did not leave a card in the punch');
await evalJs('document.querySelector("#mode-editor").click(); document.querySelector("#source-editor").value = "HELLO\\n"; document.querySelector("#source-editor").dispatchEvent(new Event("input", { bubbles: true }))');
await sleep(120);
s = await state();
ok(s.mode === 'editor' && s.cards.length === 1, 'editor mode did not re-punch the deck');
ok((await evalJs('document.querySelector("#editor-ruler").textContent.length')) === 80, 'column ruler missing');

ok(errors.length === 0, 'console errors: ' + errors.join(' | '));
ok(foreign.size === 0, 'foreign requests: ' + [...foreign].join(' | '));
console.log(`PUNCH OK: cards=${s.cards.length} output=${s.printerPreview.length}B diagnostics=${s.diagnostics.length}B consoleErrors=0 foreignRequests=0`);
ws.close();
cleanup();
process.exit(0);
