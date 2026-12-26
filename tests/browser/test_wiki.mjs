#!/usr/bin/env node
// Headless browser proof for wiki search, deep links and keyboard ownership.
// Built-ins only: node:http static server + raw Chrome DevTools Protocol over WebSocket.
// Usage: node tests/browser/test_wiki.mjs --site <dir> [--chromium <path>]
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, mkdtempSync, readFileSync, realpathSync, rmSync, statSync, readdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, resolve, normalize, sep } from 'node:path';

// Resolve a browser from an explicit flag, the environment/PATH, or a Playwright
// browser directory. Built-in node:fs only; no third-party packages.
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
  for (const name of names) {
    for (const dir of dirs) {
      const p = join(dir, name);
      if (existsAndIsFile(p)) return p;
    }
  }
  const pwRoot = process.env.PLAYWRIGHT_BROWSERS_PATH || '/opt/playwright';
  try {
    if (!statSync(pwRoot).isDirectory()) return null;
  } catch { return null; }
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
const site = resolve(arg('--site', 'site'));
const explicitChromium = arg('--chromium');
if (args.includes('--chromium') && (!explicitChromium || explicitChromium.startsWith('--'))) {
  console.log('--chromium needs a browser path'); process.exit(2);
}
const chromiumPath = explicitChromium ?? findChromium();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ok = (cond, msg) => { if (!cond) throw new Error(msg); };
if (!chromiumPath || !existsSync(join(site, 'index.html'))) {
  console.log('need chromium and a built site'); process.exit(2);
}

const manifest = JSON.parse(readFileSync(join(site, 'manifest.json'), 'utf8'));
const gb = manifest.showcases.find((s) => s.target_id !== 'snes');
const snes = manifest.showcases.find((s) => s.target_id === 'snes');
ok(gb && snes, 'manifest needs one Game Boy and one SNES showcase');

const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.wasm': 'application/wasm', '.gb': 'application/octet-stream', '.sfc': 'application/octet-stream', '.png': 'image/png' };
const server = createServer((req, res) => {
  const file = join(site, normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)).replace(/\/$/, '/index.html'));
  if (!file.startsWith(site + sep) || !existsSync(file) || !statSync(file).isFile()) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { 'content-type': MIME[extname(file)] ?? 'application/octet-stream', 'cache-control': 'no-store' });
  res.end(readFileSync(file));
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const origin = `127.0.0.1:${server.address().port}`;
const tmp = mkdtempSync(join(tmpdir(), 'dmk-wiki-'));
const chrome = spawn(chromiumPath, ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run', '--mute-audio',
  '--remote-debugging-port=0', `--user-data-dir=${join(tmp, 'profile')}`, 'about:blank'], { stdio: 'ignore' });
const cleanup = () => { try { chrome.kill('SIGKILL'); } catch {} try { server.close(); } catch {} try { rmSync(tmp, { recursive: true, force: true }); } catch {} };
process.on('exit', cleanup);
let port = 0;
for (let i = 0; i < 100 && !port; i++) {
  const f = join(tmp, 'profile', 'DevToolsActivePort');
  if (existsSync(f)) port = Number(readFileSync(f, 'utf8').split('\n')[0]); else await sleep(100);
}
ok(port, 'chromium DevTools port never appeared');

const globalErrors = [];
const externalHosts = new Set();
class Page {
  constructor(label) {
    this.label = label; this.id = 0; this.pending = new Map(); this.errors = [];
    this.paused = []; this.held = new Map();
  }
  async open() {
    const t = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json();
    this.ws = new WebSocket(t.webSocketDebuggerUrl);
    await new Promise((res, rej) => { this.ws.onopen = res; this.ws.onerror = rej; });
    this.ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && this.pending.has(m.id)) {
        const { res, rej } = this.pending.get(m.id); this.pending.delete(m.id);
        m.error ? rej(new Error(m.error.message)) : res(m.result);
      } else if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
        const text = m.params.args.map((a) => a.value ?? a.description).join(' ');
        this.errors.push(text); globalErrors.push(`${this.label}: ${text}`);
      } else if (m.method === 'Runtime.exceptionThrown') {
        const text = m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text;
        this.errors.push(text); globalErrors.push(`${this.label}: ${text}`);
      } else if (m.method === 'Network.requestWillBeSent') {
        const url = m.params.request.url;
        if (/^https?:/.test(url) && !url.startsWith(`http://${origin}/`) && !url.includes('127.0.0.1:' + port)) externalHosts.add(url);
      }
    };
    for (const d of ['Runtime', 'Page', 'DOM', 'Network']) await this.send(d + '.enable');
    await this.send('Emulation.setFocusEmulationEnabled', { enabled: true });
  }
  send(method, params = {}) { const id = ++this.id; this.ws.send(JSON.stringify({ id, method, params })); return new Promise((res, rej) => this.pending.set(id, { res, rej })); }
  async eval(expr) {
    const r = await this.send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
    return r.result.value;
  }
  state() { return this.eval('JSON.parse(JSON.stringify(__dmkShowcase.state))'); }
  async until(label, fn, ms = 15000) {
    const t0 = Date.now();
    for (;;) { const v = await fn(); if (v) return v; if (Date.now() - t0 > ms) throw new Error('timed out waiting for ' + label); await sleep(100); }
  }
  async load(hash = '', path = '/') {
    const url = `http://${origin}${path}${hash}`;
    if (this.currentUrl === url) {
      await this.send('Page.navigate', { url: 'about:blank' });
      await sleep(150);
    }
    await this.send('Page.navigate', { url });
    this.currentUrl = url;
    await sleep(400);
  }
  async hubReady(slug) {
    await this.until('hub boot', async () => await this.eval('Boolean(window.__dmkShowcase && __dmkShowcase.state.ready)'));
    await this.until('cartridge ' + slug, async () => (await this.state()).slug === slug);
  }
  async down(code, key, extra = {}) {
    const base = { key, code, windowsVirtualKeyCode: key === 'Tab' ? 9 : key.toUpperCase().charCodeAt(0), nativeVirtualKeyCode: key === 'Tab' ? 9 : key.toUpperCase().charCodeAt(0) };
    await this.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...base, ...extra });
  }
  async up(code, key, extra = {}) {
    const base = { key, code, windowsVirtualKeyCode: key === 'Tab' ? 9 : key.toUpperCase().charCodeAt(0), nativeVirtualKeyCode: key === 'Tab' ? 9 : key.toUpperCase().charCodeAt(0) };
    await this.send('Input.dispatchKeyEvent', { type: 'keyUp', ...base, ...extra });
  }
  async press(code, key) { await this.down(code, key); await this.up(code, key); }
  async tab() { await this.press('Tab', 'Tab'); await sleep(60); }
  async tabUntil(id, max = 12) {
    for (let i = 0; i < max; i++) {
      if (await this.active() === id) return true;
      await this.tab();
    }
    return this.active() === id;
  }
  async type(text) { await this.send('Input.insertText', { text }); await sleep(80); }
  async active() { return this.eval('document.activeElement && document.activeElement.id'); }
  async focusId() { return this.eval('document.activeElement && (document.activeElement.id || document.activeElement.tagName)'); }
  async click(selector) {
    await this.eval(`document.querySelector(${JSON.stringify(selector)}).scrollIntoView({block: 'center'})`);
    await sleep(60);
    const box = await this.eval(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return {x: r.x + r.width / 2, y: r.y + r.height / 2}; })()`);
    for (const type of ['mousePressed', 'mouseReleased']) await this.send('Input.dispatchMouseEvent', { type, x: box.x, y: box.y, button: 'left', clickCount: 1 });
    await sleep(80);
  }
}

const results = [];
async function scenario(name, fn) {
  const page = new Page(name);
  try { await page.open(); await fn(page); ok(page.errors.length === 0, 'console errors: ' + page.errors.join(' | ')); results.push([name, null]); }
  catch (e) { results.push([name, e.stack || e.message]); }
}

// ---- 1. Search algorithm, evaluated in the browser over a fixed in-memory index ----
const FIXTURES = [
  { id: 'card:blockcraft', title: 'BlockCraft', kind: 'card', url: 'cards/blockcraft.html', summary: 'a', keywords: ['blockcraft', 'gameboy'], text: 'blocks gameboy' },
  { id: 'card:alpha', title: 'Alpha', kind: 'card', url: 'cards/alpha.html', summary: 'b', keywords: ['beta', 'gamma'], text: 'alpha beta gamma' },
  { id: 'card:beta', title: 'Beta', kind: 'card', url: 'cards/beta.html', summary: 'c', keywords: ['alpha'], text: 'beta' },
  { id: 'guide:beta', title: 'Beta', kind: 'guide', url: 'beta.html', summary: 'd', keywords: [], text: 'beta' },
  { id: 'death:gamma', title: 'Gamma Death', kind: 'death', url: 'deaths/gamma.html', summary: 'e', keywords: ['alpha', 'beta'], text: 'nothing' },
];
await scenario('window.dmkSearchWiki ranking, normalization and cap', async (p) => {
  await p.load('', '/wiki/index.html');
  await p.until('wiki search script', async () => await p.eval('typeof window.dmkSearchWiki === "function"'));
  const search = (query, index = FIXTURES) => p.eval(`window.dmkSearchWiki(${JSON.stringify(index)}, ${JSON.stringify(query)})`).then((rows) => rows.map((r) => r.id));
  const eq = async (query, expected) => {
    const actual = await search(query);
    ok(JSON.stringify(actual) === JSON.stringify(expected), `${JSON.stringify(query)} => ${JSON.stringify(actual)}, expected ${JSON.stringify(expected)}`);
  };
  await eq('  BLOCKCRAFT  ', ['card:blockcraft']);
  await eq('BlockCraft', ['card:blockcraft']);
  await eq('blockcraft blockcraft', ['card:blockcraft']);
  await eq('alpha beta', ['card:alpha', 'card:beta', 'death:gamma']);
  await eq('beta', ['card:beta', 'guide:beta', 'card:alpha', 'death:gamma']);
  await eq('', []);
  await eq('   ', []);
  await eq('not-in-index', []);
  // Returned objects must be the originals, not wrappers.
  const original = await p.eval(`window.dmkSearchWiki(${JSON.stringify(FIXTURES)}, 'BLOCKCRAFT')[0] === undefined ? null : Object.keys(window.dmkSearchWiki(${JSON.stringify(FIXTURES)}, 'BLOCKCRAFT')[0]).sort().join(',')`);
  ok(original === 'id,keywords,kind,summary,text,title,url', 'result is not the original entry object: ' + original);
  const many = Array.from({ length: 32 }, (_, i) => ({ id: `card:x${String(i).padStart(2, '0')}`, title: 'X ' + i, kind: 'card', url: 'x.html', summary: '', keywords: ['match'], text: 'match' }));
  const capped = await search('match', many);
  ok(capped.length === 20, 'max-20 cap not applied: ' + capped.length);
});

// ---- 2. Both search UIs, fetch failure, zero external requests ----
await scenario('hub and wiki search UIs populate results from the generated index', async (p) => {
  await p.load('', '/');
  await p.until('hub index load', async () => await p.eval(`document.getElementById('hub-wiki-search-status').textContent !== 'Loading…'`));
  ok(await p.tabUntil('hub-wiki-search-input'), 'Tab could not reach the hub search input');
  await p.type('blockcraft');
  await p.until('hub results', async () => await p.eval(`document.querySelectorAll('#hub-wiki-search-results a').length > 0`));
  const hub = await p.eval(`({status: document.getElementById('hub-wiki-search-status').textContent,
    links: [...document.querySelectorAll('#hub-wiki-search-results a')].map((a) => a.getAttribute('href')),
    text: document.querySelector('#hub-wiki-search-results a').textContent})`);
  ok(/^\d+ results$/.test(hub.status), 'hub status wrong: ' + hub.status);
  ok(hub.links.every((h) => h.startsWith(`http://${origin}/wiki/`)), 'hub result href not resolved against wiki index: ' + hub.links.join(','));
  ok(hub.text.toLowerCase().includes('blockcraft'), 'hub result title missing');
  await p.load('', '/wiki/index.html');
  await p.until('wiki index load', async () => await p.eval(`document.getElementById('wiki-search-status').textContent !== 'Loading…' && document.getElementById('wiki-search-status').textContent !== 'Search unavailable'`));
  ok(await p.tabUntil('wiki-search-input'), 'Tab could not reach the wiki search input');
  await p.type('blockcraft');
  await p.until('wiki results', async () => await p.eval(`document.querySelectorAll('#wiki-search-results a').length > 0`));
  const wikiLinks = await p.eval(`[...document.querySelectorAll('#wiki-search-results a')].map((a) => a.getAttribute('href'))`);
  ok(wikiLinks.every((h) => h.startsWith(`http://${origin}/wiki/`)), 'wiki result href wrong: ' + wikiLinks.join(','));
  await p.type('zzzz-not-found');
  ok(await p.eval(`document.getElementById('wiki-search-status').textContent`) === 'No results', 'No results status missing');
});

await scenario('a failed index fetch reports Search unavailable without breaking the emulator', async (p) => {
  await p.send('Page.addScriptToEvaluateOnNewDocument', { source: `(() => { const real = window.fetch.bind(window);
    window.fetch = (url, ...rest) => String(url).includes('search-index.json') ? Promise.reject(new Error('offline index')) : real(url, ...rest); })()` });
  await p.load('#' + gb.slug, '/');
  await p.until('search failure', async () => await p.eval(`document.getElementById('hub-wiki-search-status').textContent === 'Search unavailable'`));
  await p.until('emulator still boots', async () => await p.eval('Boolean(window.__dmkShowcase && __dmkShowcase.state.ready)'));
  await p.type('blockcraft');
  ok(await p.eval(`document.querySelectorAll('#hub-wiki-search-results li').length`) === 0, 'results rendered after fetch failure');
});

// ---- 3. Keyboard ownership from initial document.body focus ----
await scenario('Tab traverses search, Enter never presses Start/Select, Escape releases the canvas', async (p) => {
  await p.load('#' + gb.slug, '/');
  await p.hubReady(gb.slug);
  await p.until('hub index ready', async () => await p.eval(`document.getElementById('hub-wiki-search-status').textContent !== 'Loading…'`));
  ok(await p.eval('document.activeElement === document.body'), 'initial focus is not document.body');
  ok(await p.tabUntil('hub-wiki-search-input'), 'first Tab did not reach search input: ' + await p.focusId());
  await p.type('blockcraft');
  await p.until('populated results', async () => await p.eval(`document.querySelectorAll('#hub-wiki-search-results a').length > 0`));
  const first = await p.eval(`document.querySelector('#hub-wiki-search-results a').getAttribute('href')`);
  ok(first.includes('/wiki/cards/'), 'first result is not a help card: ' + first);
  let state = await p.state();
  ok(!state.gbButtons.includes('start') && !state.gbButtons.includes('select'), 'GB Start/Select held while navigating');
  ok(state.snesKeyMask === 0, 'SNES mask held while navigating');
  await p.tab();
  ok((await p.eval(`document.activeElement.tagName`)) === 'A', 'Tab from input did not reach a result anchor before Enter');
  await p.press('Enter', 'Enter'); // activate the focused result anchor
  await sleep(400);
  ok((await p.eval('location.pathname')).endsWith('/wiki/index.html') || (await p.eval('location.href')).includes('/wiki/cards/'), 'Enter on result did not navigate');
  // Back to the hub for the rest of the traversal, still from body focus.
  await p.load('#' + gb.slug, '/');
  await p.hubReady(gb.slug);
  await p.until('hub index ready again', async () => await p.eval(`document.getElementById('hub-wiki-search-status').textContent !== 'Loading…'`));
  ok(await p.tabUntil('hub-wiki-search-input'), 'Tab from body did not reach search input');
  await p.type('blockcraft');
  await p.until('results again', async () => await p.eval(`document.querySelectorAll('#hub-wiki-search-results a').length > 0`));
  await p.tab();
  ok((await p.eval(`document.activeElement.tagName`)) === 'A', 'Tab from search input did not reach a result anchor');
  let hops = 0;
  while (hops < 40 && await p.eval(`document.activeElement.id !== 'nav-wiki'`)) { await p.tab(); hops += 1; }
  ok(await p.active() === 'nav-wiki', 'Tab traversal never reached #nav-wiki after ' + hops + ' hops');
  state = await p.state();
  ok(state.gbButtons.length === 0 && state.snesKeyMask === 0, 'navigation moved a game control: ' + JSON.stringify(state));
  await p.press('Enter', 'Enter');
  await p.until('wiki opened via nav link', async () => (await p.eval('location.pathname')).endsWith('/wiki/index.html'));
  ok(await p.eval(`getComputedStyle(document.getElementById('wiki-search')).display !== 'none'`), 'wiki search hidden');

  // Clicking the GB canvas focuses it; Tab there is a GB Select press, Tab outside is native.
  await p.load('#' + gb.slug, '/');
  await p.hubReady(gb.slug);
  await p.click('#gb-canvas');
  ok(await p.active() === 'gb-canvas', 'click did not focus #gb-canvas');
  await p.down('Tab', 'Tab');
  ok((await p.state()).gbButtons.includes('select'), 'Tab on focused GB canvas did not press Select');
  await p.up('Tab', 'Tab');
  ok((await p.state()).gbButtons.length === 0, 'Tab keyUp did not release Select');
  await p.down('ArrowUp', 'ArrowUp');
  ok((await p.state()).gbButtons.includes('up'), 'ArrowUp did not press GB Up');
  await p.press('Escape', 'Escape');
  ok(await p.active() !== 'gb-canvas', 'Escape did not blur GB canvas');
  ok((await p.state()).gbButtons.length === 0, 'Escape did not release held GB button');
  await p.load('#' + gb.slug, '/');
  await p.hubReady(gb.slug);
  ok(await p.tabUntil('hub-wiki-search-input'), 'Tab from body did not reach search input');
  await p.tab();
  ok((await p.state()).gbButtons.length === 0, 'Tab outside #gb-canvas pressed Select');

  // Regression: a keyup delivered to an excluded control must release only that
  // key, never clear other still-held buttons. Dispatch a synthetic keyup on the
  // search input (its target is the input, and it bubbles to window) while the
  // canvas stays focused: holding a direction key while an unrelated key is
  // released in a control must leave the direction key held.
  await p.click('#gb-canvas');
  ok(await p.active() === 'gb-canvas', 'click did not focus #gb-canvas');
  await p.down('ArrowUp', 'ArrowUp');
  ok((await p.state()).gbButtons.includes('up'), 'ArrowUp did not press GB Up');
  await p.eval(`(() => { const input = document.getElementById('hub-wiki-search-input');
    input.dispatchEvent(new KeyboardEvent('keyup', { code: 'KeyA', bubbles: true }));
    return true; })()`);
  ok((await p.state()).gbButtons.includes('up'), 'keyup targeting a control cleared a held GB button (over-clear regression)');
  await p.up('ArrowUp', 'ArrowUp'); // the actual held key released
  ok((await p.state()).gbButtons.length === 0, 'ArrowUp release did not clear the held button');
});

await scenario('SNES focus, Escape and Enter on a result never move joypad bits', async (p) => {
  await p.load('#' + snes.slug, '/');
  await p.hubReady(snes.slug);
  await p.until('SNES running', async () => await p.eval('__dmkShowcase.state.frames > 0'));
  ok(await p.eval('document.activeElement === document.body'), 'initial SNES focus is not body');
  await p.click('#snes-canvas');
  ok(await p.active() === 'snes-canvas', 'click did not focus #snes-canvas');
  await p.down('ArrowRight', 'ArrowRight');
  ok((await p.state()).snesKeyMask === 128, 'ArrowRight did not set the SNES right bit');
  await p.press('Escape', 'Escape');
  ok(await p.active() !== 'snes-canvas', 'Escape did not blur SNES canvas');
  ok((await p.state()).snesKeyMask === 0, 'Escape did not clear SNES key mask');
  // Native Tab away from a focused SNES canvas must not press a button. This
  // assertion is meaningful precisely because Tab is NOT a joypad key: assert
  // that fact AND that a real key still binds while the canvas is focused, so a
  // regression that swallows focus traversal is caught rather than vacuous.
  await p.click('#snes-canvas');
  ok(await p.eval('Object.keys(DmkSnes.KEY_TO_BIT).includes("Tab")') === false, 'Tab is unexpectedly mapped to a SNES joypad bit');
  await p.down('ArrowRight', 'ArrowRight');
  ok((await p.state()).snesKeyMask === 128, 'ArrowRight on focused SNES canvas did not set the right bit');
  await p.up('ArrowRight', 'ArrowRight');
  ok((await p.state()).snesKeyMask === 0, 'ArrowRight release did not clear the right bit');
  await p.tab();
  ok(await p.active() !== 'snes-canvas', 'Tab did not leave #snes-canvas');
  ok((await p.state()).snesKeyMask === 0, 'Tab pressed a SNES button');
  // Enter on a search result with a SNES cartridge selected.
  await p.load('#' + snes.slug, '/');
  await p.hubReady(snes.slug);
  await p.until('SNES hub index ready', async () => await p.eval(`document.getElementById('hub-wiki-search-status').textContent !== 'Loading…'`));
  ok(await p.tabUntil('hub-wiki-search-input'), 'Tab did not reach search input on the SNES cartridge');
  await p.type('blockcraft');
  await p.until('SNES results', async () => await p.eval(`document.querySelectorAll('#hub-wiki-search-results a').length > 0`));
  ok((await p.state()).snesKeyMask === 0, 'search typing moved SNES joypad');
  await p.tab();
  ok((await p.eval(`document.activeElement.tagName`)) === 'A', 'Tab did not reach a result anchor on the SNES cartridge');
  await p.press('Enter', 'Enter');
  await sleep(400);
  ok((await p.eval('location.href')).includes('/wiki/'), 'Enter on result did not navigate from SNES cartridge');
  ok(await p.eval('typeof window.__dmkShowcase === "undefined" || (__dmkShowcase.state.snesKeyMask === 0 && __dmkShowcase.state.gbButtons.length === 0)'), 'navigation pressed a game button');
});

// ---- 4. Deep links, help card buttons, mixed-controls inspector ----
await scenario('legacy and showcase= deep links, empty hash and help-card buttons', async (p) => {
  await p.load('#' + snes.slug, '/');
  await p.hubReady(snes.slug);
  ok((await p.state()).slug === snes.slug, 'legacy deep link failed');
  await p.eval(`window.location.hash = '#showcase=${gb.slug}'`);
  await p.until('hashchange to GB', async () => (await p.state()).slug === gb.slug);
  await p.until('legacy hash written', async () => (await p.eval('location.hash')) === '#' + gb.slug);
  await p.eval(`window.location.hash = '#showcase=${snes.slug}'`);
  await p.until('hashchange to SNES', async () => (await p.state()).slug === snes.slug);
  await p.eval(`window.location.hash = '#unknown-showcase'`);
  await p.until('unknown slug fallback', async () => (await p.state()).slug === manifest.showcases[0].slug);
  await p.eval(`window.location.hash = ''`);
  await sleep(300);
  ok((await p.state()).slug === manifest.showcases[0].slug, 'empty hash changed the cartridge');
  await p.load('#showcase=' + gb.slug, '/');
  await p.hubReady(gb.slug);
  ok((await p.state()).slug === gb.slug, 'showcase= deep link failed');
  const help = async (slug) => {
    await p.eval(`window.__dmkShowcase.selectShowcase(${JSON.stringify(slug)})`);
    await sleep(300);
    return p.eval(`({hidden: document.getElementById('btn-help-card').classList.contains('hidden'), href: document.getElementById('btn-help-card').getAttribute('href')})`);
  };
  const gbHelp = await help(gb.slug);
  const snesHelp = await help(snes.slug);
  ok(!gbHelp.hidden && gbHelp.href.includes(gb.slug), 'GB help-card button wrong: ' + JSON.stringify(gbHelp));
  ok(!snesHelp.hidden && snesHelp.href.includes(snes.slug), 'SNES help-card button wrong: ' + JSON.stringify(snesHelp));
  ok(gbHelp.href !== snesHelp.href, 'help-card href did not change with the cartridge');
  const mixed = manifest.showcases.find((s) => s.slug === 'mixed-controls-showcase');
  if (mixed) {
    await p.eval(`window.__dmkShowcase.selectShowcase('mixed-controls-showcase')`);
    await p.until('mixed inspector', async () => await p.eval(`document.querySelectorAll('#panel-controls tbody tr').length >= 4`));
    await p.eval(`document.querySelector('.tab-btn[data-tab="controls"]').click()`);
    const headers = await p.eval(`[...document.querySelectorAll('#panel-controls thead th')].map((th) => th.textContent.trim())`);
    ok(headers.includes('Input') && headers.includes('Type') && headers.includes('Action'), 'Input/Type/Action column headers missing: ' + headers.join(','));
    const rows = await p.eval(`[...document.querySelectorAll('#panel-controls tbody tr')].map((tr) => [...tr.children].map((td) => td.textContent.trim()).join('|'))`);
    for (const kind of ['button', 'key', 'pointer', 'text']) {
      ok(rows.some((r) => r.split('|')[1] === kind), 'mixed-controls inspector missing ' + kind + ' row: ' + rows.join(','));
    }
  }
});

// ---- 5. Print styles on a standalone help card ----
await scenario('help card prints without chrome', async (p) => {
  const slug = manifest.showcases[0].slug;
  await p.load('', `/wiki/cards/${slug}.html`);
  await p.until('help card rendered', async () => await p.eval('Boolean(document.querySelector(".help-card"))'));
  await p.send('Emulation.setEmulatedMedia', { media: 'print' });
  const printed = await p.eval(`({card: getComputedStyle(document.querySelector('.help-card')).display,
    nav: getComputedStyle(document.querySelector('.help-card-nav')).display,
    search: document.querySelector('#wiki-search') ? getComputedStyle(document.querySelector('#wiki-search')).display : 'none'})`);
  ok(printed.card !== 'none' && printed.card !== 'hidden', 'help card hidden in print: ' + JSON.stringify(printed));
  ok(printed.nav === 'none', 'help-card-nav visible in print: ' + JSON.stringify(printed));
  ok(printed.search === 'none', 'wiki search visible in print: ' + JSON.stringify(printed));
  await p.send('Emulation.setEmulatedMedia', { media: 'screen' });
});

let failed = false;
for (const [name, err] of results) { console.log(`${err ? 'FAIL' : 'ok  '} ${name}${err ? '\n     ' + err : ''}`); if (err) failed = true; }
if (globalErrors.length) { console.log('FAIL global errors:\n     ' + globalErrors.join('\n     ')); failed = true; }
if (externalHosts.size) { console.log('FAIL external requests:\n     ' + [...externalHosts].join('\n     ')); failed = true; }
cleanup();
process.exit(failed ? 1 : 0);
