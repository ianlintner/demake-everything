#!/usr/bin/env node
// Mobile / desktop Chromium QA for the built static site (DevTools protocol, Node stdlib only).
//   python3 -m dmk web -o site
//   node tools/verify_web_mobile.mjs [--site site] [--out DIR] [--chromium PATH]
// Fresh CDP tab per scenario. Fails on console errors, uncaught exceptions, failed local
// requests, foreign network requests, real-width overflow/clipping, or any scenario problem.
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, resolve, normalize, sep } from 'node:path';

function findChromium() {
  const ok = (p) => { if (!p || !existsSync(p)) return false; try { realpathSync(p); } catch { return false; }
    try { const s = statSync(p); return s.isFile() && (s.mode & 0o111) !== 0; } catch { return false; } };
  if (process.env.DMK_CHROMIUM && ok(process.env.DMK_CHROMIUM)) return process.env.DMK_CHROMIUM;
  for (const n of ['chromium','chromium-browser','google-chrome','google-chrome-stable'])
    for (const d of [...(process.env.PATH ? process.env.PATH.split(':') : []), '/usr/bin','/usr/sbin','/usr/local/bin'])
      if (ok(join(d, n))) return join(d, n);
  const root = process.env.PLAYWRIGHT_BROWSERS_PATH || '/opt/playwright';
  try { if (!statSync(root).isDirectory()) return null; } catch { return null; }
  return readdirSync(root).filter((d) => /^chromium(?:_headless_shell)?-\d+$/.test(d))
    .sort((a,b) => Number(b.split('-').pop()) - Number(a.split('-').pop()) || b.localeCompare(a))
    .flatMap((s) => [join(root,s,'chrome-linux64','chrome'), join(root,s,'chrome-headless-shell-linux64','chrome-headless-shell')])
    .find(ok) ?? null;
}
const args = process.argv.slice(2);
const values = (n) => args.flatMap((a,i) => (a === n ? [args[i+1]] : []));
const site = resolve(values('--site')[0] ?? 'site');
const outDir = resolve(values('--out')[0] ?? join(tmpdir(), 'dmk-verify-web-mobile'));
const chromiumPath = values('--chromium')[0] ?? findChromium();
const MIN_FRAMES = 60, MIN_WATCH_MS = 1500, START_SETTLE_MS = 1000;
const MIN_STATIC_FRACTION = 0.02, TITLE_KEPT_AFTER_START = 0.5;
const fail = (m) => { throw new Error(m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
if (!existsSync(join(site,'index.html'))) fail(`no built site at ${site}`);
if (!chromiumPath) fail('chromium not found; pass --chromium PATH');
const manifest = JSON.parse(readFileSync(join(site,'manifest.json'),'utf8'));
const bySlug = (s) => manifest.showcases.find((x) => x.slug === s);
const playerOf = (sc) => sc.player ?? (sc.target_id === 'snes' ? 'lakesnes' : ['gameboy','gbc'].includes(sc.target_id) ? 'binjgb' : 'none');

const MIME = { '.html':'text/html','.js':'text/javascript','.css':'text/css','.json':'application/json','.wasm':'application/wasm','.png':'image/png','.gb':'application/octet-stream','.gbc':'application/octet-stream','.sfc':'application/octet-stream','.nes':'application/octet-stream','.mp4':'video/mp4' };
const server = createServer((req,res) => {
  if (req.url === '/favicon.ico') { res.writeHead(204); res.end(); return; }
  let p;
  try { p = normalize(decodeURIComponent(new URL(req.url,'http://x').pathname)); }
  catch { res.writeHead(400); res.end('bad request'); return; }
  if (p.endsWith('/')) p += 'index.html';
  const f = join(site,p);
  if (!f.startsWith(site+sep) || !existsSync(f) || !statSync(f).isFile()) { res.writeHead(404); res.end('not found'); return; }
  let real;
  try { real = realpathSync(f); } catch { res.writeHead(404); res.end('not found'); return; }
  const realSite = realpathSync(site);
  if (real !== realSite && !real.startsWith(realSite+sep)) { res.writeHead(403); res.end('forbidden'); return; }
  res.writeHead(200,{'content-type':MIME[extname(real)] ?? 'application/octet-stream','cache-control':'no-store'}); res.end(readFileSync(real));
});
await new Promise((r) => server.listen(0,'127.0.0.1',r));
const origin = `127.0.0.1:${server.address().port}`;

const profile = mkdtempSync(join(tmpdir(),'dmk-chromium-mobile-'));
const chrome = spawn(chromiumPath, ['--headless=new','--no-sandbox','--disable-gpu','--no-first-run','--mute-audio','--disable-extensions','--disable-sync','--disable-background-networking','--remote-debugging-port=0',`--user-data-dir=${profile}`,'--window-size=1280,1000','about:blank'], { stdio:'ignore' });
const cleanup = () => { try{chrome.kill('SIGKILL')}catch{} try{server.close()}catch{} try{rmSync(profile,{recursive:true,force:true})}catch{} };
process.on('exit', cleanup);
async function debuggerPort(){ const f=join(profile,'DevToolsActivePort'); for(let i=0;i<100;i++){ if(existsSync(f)) return Number(readFileSync(f,'utf8').split('\n')[0]); await sleep(100);} return fail('chromium did not start'); }

class Cdp {
  constructor(url){ this.id=0; this.pending=new Map(); this.handlers=[]; this.ws=new WebSocket(url); }
  async open(){ await new Promise((res,rej)=>{ const t=setTimeout(()=>rej(new Error('devtools socket open timeout')),15000); this.ws.onopen=()=>{clearTimeout(t);res()}; this.ws.onerror=()=>{clearTimeout(t);rej(new Error('devtools socket failed'))}; });
    this.ws.onmessage=(ev)=>{ let m; try{ m=JSON.parse(ev.data); }catch{ return; }
      if(m.id && this.pending.has(m.id)){ const {res,rej}=this.pending.get(m.id); this.pending.delete(m.id); m.error?rej(new Error(m.error.message)):res(m.result); }
      else if(m.method) for(const h of this.handlers) h(m.method,m.params); };
    this.ws.onclose=()=>{ for(const {rej} of this.pending.values()) rej(new Error('devtools socket closed')); this.pending.clear(); };
    this.ws.onerror=()=>{ for(const {rej} of this.pending.values()) rej(new Error('devtools socket error')); this.pending.clear(); }; }
  send(method,params={}){ const id=++this.id; const pr=new Promise((res,rej)=>{ const t=setTimeout(()=>{ this.pending.delete(id); rej(new Error(`CDP timeout (30s): ${method}`)); },30000); this.pending.set(id,{res:(v)=>{clearTimeout(t);res(v)},rej:(e)=>{clearTimeout(t);rej(e)}}); });
    try{ this.ws.send(JSON.stringify({id,method,params})); }catch(e){ this.pending.delete(id); return Promise.reject(e); } return pr; }
  on(h){ this.handlers.push(h); }
  async eval(expression){ const r=await this.send('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});
    if(r.exceptionDetails) fail('in-page evaluation failed: '+(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text)); return r.result.value; }
  close(){ try{this.ws.close()}catch{} }
}

const PAGE_HELPERS = `(() => {
  const state = {};
  const read = (id) => { const c=document.getElementById(id); return c.getContext('2d',{willReadFrequently:true}).getImageData(0,0,c.width,c.height).data; };
  const hash = (d) => { let h=2166136261; for(let i=0;i<d.length;i+=4){ h=Math.imul(h ^ d[i] ^ (d[i+1]<<8) ^ (d[i+2]<<16), 16777619); } return h>>>0; };
  const colors = (d) => { const s=new Set(); for(let i=0;i<d.length;i+=4) s.add((d[i]<<16)|(d[i+1]<<8)|d[i+2]); return s.size; };
  const learn = (d) => { if(!state.first){ state.first=new Uint8ClampedArray(d); state.stable=new Uint8Array(d.length/4).fill(1); return; }
    for(let i=0;i<d.length;i+=4) if(state.stable[i>>2] && (d[i]!==state.first[i]||d[i+1]!==state.first[i+1]||d[i+2]!==state.first[i+2])) state.stable[i>>2]=0; };
  const stillThere = (d) => { let n=0,same=0; for(let i=0;i<d.length;i+=4) if(state.stable[i>>2]){ n++; if(d[i]===state.first[i]&&d[i+1]===state.first[i+1]&&d[i+2]===state.first[i+2]) same++; } return {stable:n,total:d.length/4,kept:n?same/n:0}; };
  window.__verify = {
    watch: (id,minFrames,minMs,poolIt) => new Promise((resolve,reject)=>{ const t0=performance.now(); let frames=0; const seen=new Set();
      const tick=()=>{ try{ const d=read(id); frames++; seen.add(hash(d)); if(poolIt) learn(d);
        if(frames>=minFrames && performance.now()-t0>=minMs) resolve({frames,distinct:seen.size,colors:colors(d),ms:performance.now()-t0});
        else if(performance.now()-t0>30000) reject(new Error('watch timeout'));
        else requestAnimationFrame(tick); }catch(e){ reject(e); } };
      requestAnimationFrame(tick); }),
    judge: async (id,ms) => { await new Promise((r)=>setTimeout(r,ms)); await new Promise((r)=>requestAnimationFrame(()=>requestAnimationFrame(r))); const d=read(id); return {colors:colors(d),...stillThere(d)}; },
    // Sample through at least minEmulatedFrames of window.__dmkShowcase.state.frames
    // (learning the stable pool as we go), with a hard wall-clock timeout.
    watchFrames: (id,minEmulatedFrames,minMs,poolIt) => new Promise((resolve,reject)=>{ const t0=performance.now(); const f0=window.__dmkShowcase?__dmkShowcase.state.frames:0; let samples=0; const seen=new Set();
      const tick=()=>{ const d=read(id); samples++; seen.add(hash(d)); if(poolIt) learn(d);
        const delta=(window.__dmkShowcase?__dmkShowcase.state.frames:f0)-f0;
        if(delta>=minEmulatedFrames && performance.now()-t0>=minMs) resolve({frames:delta,samples,distinct:seen.size,colors:colors(d),ms:performance.now()-t0});
        else if(performance.now()-t0>30000) reject(new Error('watchFrames timeout: '+delta+'/'+minEmulatedFrames+' frames'));
        else requestAnimationFrame(tick); };
      requestAnimationFrame(tick); }),
    geometry: (id) => { const c=document.getElementById(id); const r=c.getBoundingClientRect(); return {w:c.width,h:c.height,cssW:r.width,cssH:r.height,dpr:devicePixelRatio,rendering:getComputedStyle(c).imageRendering,visible:r.width>0&&r.height>0}; },
    hashCanvas: (id) => ({ hash: hash(read(id)) }),
  };
  return true;
})()`;

// Test-side binjgb joyp observer: trap the window.Binjgb assignment itself so
// the factory can never be called unwrapped, then follow lazy Emscripten
// export replacement by re-wrapping whenever an export's function identity
// changes. Every call is forwarded verbatim to the real underlying function.
const JOYP_OBSERVER = `(() => {
  if (window.__joypObserver) return true;
  window.__joyp = {}; window.__joypCalls = [];
  const seen = new WeakMap(); // module -> Map(exportName -> originalFn)
  const wrapOne = (mod, k) => {
    const orig = mod[k]; if (typeof orig !== 'function' || orig.__joypWrap) return;
    const w = function (...a) { window.__joyp[k] = a[a.length-1]; window.__joypCalls.push([k, a[a.length-1]]); return orig.apply(this, a); };
    w.__joypWrap = true; mod[k] = w;
    let m = seen.get(mod); if (!m) { m = new Map(); seen.set(mod, m); }
    m.set(k, orig);
  };
  const wrap = (mod) => { if (!mod || (typeof mod !== 'object' && typeof mod !== 'function')) return;
    for (const k of Object.keys(mod).filter((x) => x.startsWith('_set_joyp_'))) {
      const cur = mod[k]; const m = seen.get(mod);
      if (cur && cur.__joypWrap) continue; // already ours
      if (m && m.has(k) && m.get(k) === cur) continue; // same underlying fn already wrapped
      wrapOne(mod, k);
    } };
  const wrapFactory = (origFactory) => {
    if (origFactory.__joypWrappedFactory) return origFactory;
    const wrapped = function (...a) { const p = origFactory.apply(this, a); Promise.resolve(p).then((mod)=>{ window.__binjgbMod = mod; wrap(mod); }).catch(()=>{}); return p; };
    wrapped.__joypWrappedFactory = true;
    return wrapped;
  };
  const track = () => { if (typeof window.Binjgb === 'function' && !window.Binjgb.__joypWrappedFactory) window.Binjgb = wrapFactory(window.Binjgb); if (window.__binjgbMod) wrap(window.__binjgbMod); };
  window.__joypObserver = setInterval(track, 20);
  // Intercept the \`var Binjgb = ...\` assignment from binjgb.js: a top-level
  // var writes through this setter, so the factory is wrapped before any
  // script (showcase.js) can call it.
  let stored = typeof window.Binjgb === 'function' ? window.Binjgb : undefined;
  try {
    Object.defineProperty(window, 'Binjgb', {
      configurable: true, enumerable: true,
      get() { return stored; },
      set(v) { stored = (typeof v === 'function' && !v.__joypWrappedFactory) ? wrapFactory(v) : v; },
    });
  } catch { /* fall back to the poller */ }
  if (typeof stored === 'function') window.Binjgb = stored;
  return true;
})()`;

async function openPage(port, {width,height,dpr=1,mobile=false,observeJoyp=false}={}) {
  const target = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`,{method:'PUT'})).json();
  const cdp = new Cdp(target.webSocketDebuggerUrl); await cdp.open();
  const problems = [];
  cdp.on((method,p) => {
    if (method==='Runtime.consoleAPICalled' && (p.type==='error'||p.type==='assert')) problems.push('console.'+p.type+': '+p.args.map((a)=>a.value??a.description??'').join(' '));
    else if (method==='Runtime.exceptionThrown') problems.push('uncaught exception: '+(p.exceptionDetails.exception?.description ?? p.exceptionDetails.text));
    else if (method==='Log.entryAdded' && p.entry.level==='error') problems.push('browser log error: '+p.entry.text+(p.entry.url?' '+p.entry.url:''));
    else if (method==='Network.loadingFailed') problems.push('failed local request: '+(p.errorText||'')+' '+(p.type||''));
    else if (method==='Network.responseReceived' && p.response.status>=400) problems.push(`HTTP ${p.response.status}: ${p.response.url}`);
    else if (method==='Network.requestWillBeSent' || method==='Network.webSocketCreated') { try{ const u=new URL(p.request?.url ?? p.url); if (/^(https?|wss?):$/.test(u.protocol) && u.host!==origin) problems.push('foreign network request: '+u.href); }catch{} }
  });
  for (const d of ['Runtime','Log','Network','Page']) await cdp.send(d+'.enable');
  await cdp.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:dpr,mobile});
  if (mobile) await cdp.send('Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:5});
  await cdp.send('Emulation.setFocusEmulationEnabled',{enabled:true});
  if (observeJoyp) await cdp.send('Page.addScriptToEvaluateOnNewDocument',{source:JOYP_OBSERVER});
  const close = async () => { cdp.close(); await fetch(`http://127.0.0.1:${port}/json/close/${target.id}`).catch(()=>{}); };
  return {cdp, problems, close};
}
async function shot(cdp, outDir, name){ const r=await cdp.send('Page.captureScreenshot',{format:'png'}); const f=join(outDir,name+'.png'); writeFileSync(f,Buffer.from(r.data,'base64')); return f; }
async function navigate(cdp, slug){ await cdp.send('Page.navigate',{url:`http://${origin}/#${slug}`}); }
async function waitReady(cdp, {timeoutMs=45000}={}) {
  const t0=Date.now();
  while(Date.now()-t0<timeoutMs){ const s=await cdp.eval('window.__dmkShowcase ? __dmkShowcase.state : null').catch(()=>null);
    if(s && s.ready && s.frames>0) return s; await sleep(300); }
  fail('player did not become ready in time');
}
async function waitFor(cdp, expr, {timeoutMs=20000, label='condition'}={}) { const t0=Date.now();
  while(Date.now()-t0<timeoutMs){ if(await cdp.eval(expr).catch(()=>false)) return true; await sleep(200); }
  fail(`timeout waiting for ${label}`); }
async function clickId(cdp,id){ await cdp.eval(`document.getElementById(${JSON.stringify(id)}).scrollIntoView({block:'center',inline:'nearest'})`); await sleep(150);
  const r=await cdp.eval(`(() => { const el=document.getElementById(${JSON.stringify(id)}); const r=el.getBoundingClientRect(); return {x:r.left+r.width/2, y:r.top+r.height/2, w:r.width, h:r.height, vis:r.width>0&&r.height>0}; })()`);
  if(!r.vis) fail(`#${id} not visible for click`);
  await cdp.send('Input.dispatchMouseEvent',{type:'mousePressed',x:r.x,y:r.y,button:'left',clickCount:1});
  await sleep(80); await cdp.send('Input.dispatchMouseEvent',{type:'mouseReleased',x:r.x,y:r.y,button:'left',clickCount:1}); await sleep(250); }
async function keyEvent(cdp, key, code, vk, {text='', down=true, up=true}={}) {
  if(down) await cdp.send('Input.dispatchKeyEvent',{type:'rawKeyDown',key,code,windowsVirtualKeyCode:vk,nativeVirtualKeyCode:vk,text});
  await sleep(120);
  if(up) await cdp.send('Input.dispatchKeyEvent',{type:'keyUp',key,code,windowsVirtualKeyCode:vk,nativeVirtualKeyCode:vk});
}
const KEY = { Enter:{key:'Enter',code:'Enter',vk:13,text:'\r'}, Escape:{key:'Escape',code:'Escape',vk:27}, KeyX:{key:'x',code:'KeyX',vk:88}, KeyJ:{key:'j',code:'KeyJ',vk:74}, ArrowRight:{key:'ArrowRight',code:'ArrowRight',vk:39}, KeyD:{key:'d',code:'KeyD',vk:68} };
async function touchAt(cdp, sel){ return cdp.eval(`(() => { const el=document.querySelector(${JSON.stringify(sel)}); el.scrollIntoView({block:'center',inline:'nearest'}); const r=el.getBoundingClientRect(); const vv=window.visualViewport||{}; return {x:Math.round(r.left+r.width/2-(vv.offsetLeft||0)), y:Math.round(r.top+r.height/2-(vv.offsetTop||0)), w:r.width, h:r.height, left:r.left, top:r.top}; })()`); }
async function tapElement(cdp, selector){
  await cdp.eval(`document.querySelector(${JSON.stringify(selector)}).scrollIntoView({block:'center',inline:'nearest'})`); await sleep(200);
  const info = await cdp.eval(`(() => { const el=document.querySelector(${JSON.stringify(selector)}); if(!el) return null; const r=el.getBoundingClientRect(); const vv=window.visualViewport||{}; const hit=document.elementFromPoint(r.left+r.width/2, r.top+r.height/2); return {width:r.width,height:r.height, x:Math.round(r.left+r.width/2-(vv.offsetLeft||0)), y:Math.round(r.top+r.height/2-(vv.offsetTop||0)), hitOk: hit===el || (hit && el.contains(hit))}; })()`);
  if(!info) fail(`tapElement: no element ${selector}`);
  if(info.width<44 || info.height<44) fail(`tapElement ${selector}: box ${info.width}x${info.height} < 44x44`);
  if(!info.hitOk) fail(`tapElement ${selector}: elementFromPoint does not resolve to element`);
  await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:info.x,y:info.y,id:1,radiusX:12,radiusY:12,force:1}]});
  await sleep(150);
  await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]}); await sleep(150);
  return info;
}
const touchStart = (cdp,tp) => cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[tp]});
const touchMove = (cdp,tps) => cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:tps});
const touchEnd = (cdp) => cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
const touchCancel = (cdp) => cdp.send('Input.dispatchTouchEvent',{type:'touchCancel',touchPoints:[]});
async function audit(cdp, requestedWidth, problems, {touch=false}={}) {
  const r = await cdp.eval(`(() => {
    const vis=(el)=>{ if(!el) return false; const r=el.getBoundingClientRect(); return r.width>0&&r.height>0&&getComputedStyle(el).visibility!=='hidden'&&getComputedStyle(el).display!=='none'; };
    const clipped=[]; const out=[];
    for(const sel of ['.topbar-actions .btn','.tab-btn','.showcase-header','.rom-badge','.meta-buttons','.pill-wrap','.console-column','.inspector-column','.card','[data-btn]','[data-snes-btn]']){
      document.querySelectorAll(sel).forEach((el)=>{ if(!vis(el)) return; const r=el.getBoundingClientRect(); if(r.left<0||r.right>${requestedWidth}) out.push(sel+'@'+Math.round(r.left)+'..'+Math.round(r.right)); }); }
    // Canvas must fit strictly inside its live parent, not just the viewport.
    const canvasFit=[]; for(const id of ['gb-canvas','snes-canvas']){ const c=document.getElementById(id); if(c && vis(c)){ const r=c.getBoundingClientRect(); const pr=c.parentElement.getBoundingClientRect(); if(r.left<pr.left-1||r.right>pr.right+1||r.top<pr.top-1||r.bottom>pr.bottom+1) canvasFit.push(id); } }
    let minTouch=Infinity, touchCount=0;
    if(${touch}) for(const sel of ['[data-btn]','[data-snes-btn]']) document.querySelectorAll(sel).forEach((el)=>{ if(!vis(el)) return; touchCount++; const r=el.getBoundingClientRect(); minTouch=Math.min(minTouch,r.width,r.height); });
    const btnOverflow=[]; document.querySelectorAll('.topbar-actions .btn').forEach((el)=>{ if(vis(el) && (el.scrollWidth>el.clientWidth||el.scrollHeight>el.clientHeight)) btnOverflow.push(el.id||el.textContent.trim()); });
    const de=document.documentElement;
    return {scrollWidth:de.scrollWidth, clientWidth:de.clientWidth, innerWidth:window.innerWidth, clipped:out, minTouchBoxPx:minTouch===Infinity?null:minTouch, touchCount, canvasFit, btnOverflow, bodyOverflow:getComputedStyle(document.body).overflowX};
  })()`);
  if(r.scrollWidth>requestedWidth) problems.push(`scrollWidth ${r.scrollWidth} > requested ${requestedWidth}`);
  if(r.clientWidth>requestedWidth) problems.push(`clientWidth ${r.clientWidth} > requested ${requestedWidth}`);
  if(r.innerWidth>requestedWidth) problems.push(`innerWidth ${r.innerWidth} > requested ${requestedWidth}`);
  if(r.clipped.length) problems.push('elements outside [0,'+requestedWidth+']: '+r.clipped.slice(0,6).join(', '));
  if(r.canvasFit.length) problems.push('canvas escapes its parent: '+r.canvasFit.join(','));
  if(r.btnOverflow.length) problems.push('topbar buttons overflow their box: '+r.btnOverflow.join(', '));
  if(touch && r.touchCount===0) problems.push('touch audit found no visible controller buttons at '+requestedWidth);
  return r;
}
async function state(cdp){ return cdp.eval('__dmkShowcase.state'); }
async function pressedMap(cdp, attr){ return cdp.eval(`[...document.querySelectorAll('[${attr}].pressed')].map(e=>e.dataset.${attr==='data-btn'?'btn':'snesBtn'})`); }
async function joyp(cdp, name){ return cdp.eval(`window.__joyp ? (window.__joyp['_set_joyp_${name}'] ?? null) : null`); }
const scenarios=[];
process.on('uncaughtException',(e)=>{ try{ mkdirSync(outDir,{recursive:true}); writeFileSync(join(outDir,'mobile-report.json'), JSON.stringify({ok:false,error:String(e && e.message || e),scenarios},null,2)); }catch{} cleanup(); process.exit(1); });
process.on('unhandledRejection',(e)=>{ try{ mkdirSync(outDir,{recursive:true}); writeFileSync(join(outDir,'mobile-report.json'), JSON.stringify({ok:false,error:String(e && e.message || e),scenarios},null,2)); }catch{} cleanup(); process.exit(1); });
function record(name, viewport, slug, info, problems){
  scenarios.push({name, viewport, slug, shell:info.shell??null, zoom:info.zoom??null, theater:info.theater??null, crt:info.crt??null, touchPad:info.touchPad??null, canvasCssW:info.canvasCssW??null, canvasCssH:info.canvasCssH??null, devW:info.devW??null, frames:info.frames??null, scrollWidth:info.scrollWidth??null, clientWidth:info.clientWidth??null, innerWidth:info.innerWidth??null, requestedWidth:viewport.width, clippedSelectors:info.clippedSelectors??[], minTouchBoxPx:info.minTouchBoxPx??null, problems});
  console.log(`== ${name} (${slug} @ ${viewport.width}x${viewport.height}) ${problems.length?'FAIL':'PASS'}`);
  for(const p of problems) console.log('  FAIL: '+p);
}
async function baseInfo(cdp, canvasId){ const geo=await cdp.eval(`__verify.geometry(${JSON.stringify(canvasId)})`); const st=await state(cdp); return {geo, st, canvasCssW:geo.cssW, canvasCssH:geo.cssH, devW:Math.round(geo.cssW*geo.dpr), frames:st.frames, zoom:st.zoom??null, theater:st.theater??null}; }

mkdirSync(outDir,{recursive:true});
let port;
try { port = await debuggerPort(); } catch(e){ console.log('FAIL: '+e.message); process.exit(1); }

// ---------- Desktop 1280x1000 ----------
{
  const sc=bySlug('blockcraft-gb'); const {cdp,problems,close}=await openPage(port,{width:1280,height:1000,dpr:1,mobile:false});
  try{ await navigate(cdp,'blockcraft-gb'); await waitReady(cdp); await cdp.eval(PAGE_HELPERS);
    const a=await audit(cdp,1280,problems); const info=await baseInfo(cdp,'gb-canvas');
    if(!(info.canvasCssW>=320 && info.canvasCssH>=288)) problems.push(`GB fresh desktop canvas ${info.canvasCssW}x${info.canvasCssH}, expected 2x 320x288`);
    const seq=[]; for(let i=0;i<4;i++){ await clickId(cdp,'btn-zoom'); const g=await cdp.eval(`__verify.geometry('gb-canvas')`); seq.push([g.cssW,g.cssH]); }
    if(JSON.stringify(seq)!==JSON.stringify([[160,144],[320,288],[480,432],[640,576]])) problems.push('GB zoom sequence wrong: '+JSON.stringify(seq));
    const st=await state(cdp); if(st.theater!==true) problems.push('GB theater not auto-enabled at 3x+');
    await clickId(cdp,'btn-theater'); if((await state(cdp)).theater!==false) problems.push('leaving Theater failed');
    await shot(cdp,outDir,'desktop-gb'); record('desktop-gb',{width:1280,height:1000},'blockcraft-gb',{...info,scrollWidth:a.scrollWidth,clientWidth:a.clientWidth,innerWidth:a.innerWidth,clippedSelectors:a.clipped},problems);
  } finally{ await close(); }
}
{
  const sc=bySlug('blockcraft-snes'); const {cdp,problems,close}=await openPage(port,{width:1280,height:1000,dpr:1,mobile:false});
  try{ await navigate(cdp,'blockcraft-snes'); await waitReady(cdp); await cdp.eval(PAGE_HELPERS);
    const a=await audit(cdp,1280,problems); let info=await baseInfo(cdp,'snes-canvas');
    if(info.st.shell!=='tube_tv' || info.st.backend!=='snes') problems.push('SNES shell/backend wrong: shell='+info.st.shell+' backend='+info.st.backend);
    const padVis=await cdp.eval(`getComputedStyle(document.getElementById('snes-touch-pad')).display`); if(padVis!=='none') problems.push('SNES touch pad visible in desktop auto');
    if(info.st.zoom!=='auto') problems.push('fresh SNES zoom is '+info.st.zoom+', expected auto');
    const seq=[]; for(let i=0;i<2;i++){ await clickId(cdp,'btn-zoom'); const g=await cdp.eval(`__verify.geometry('snes-canvas')`); seq.push([g.cssW,g.cssH]); }
    if(JSON.stringify(seq)!==JSON.stringify([[256,224],[512,448]])) problems.push('SNES zoom sequence wrong: '+JSON.stringify(seq));
    const info2=await baseInfo(cdp,'snes-canvas');
    if(!(Math.abs(info2.canvasCssW-512)<1 && Math.abs(info2.canvasCssH-448)<1 && info2.devW%256===0)) problems.push(`SNES 2x geometry ${info2.canvasCssW}x${info2.canvasCssH} devW ${info2.devW}`);
    const crt0=await cdp.eval(`({d:document.getElementById('snes-stage').dataset.crt, vis:getComputedStyle(document.querySelector('.crt-overlay')).display!=='none', txt:document.getElementById('btn-crt').textContent, ap:document.getElementById('btn-crt').getAttribute('aria-pressed')})`);
    await clickId(cdp,'btn-crt'); const crt1=await cdp.eval(`({d:document.getElementById('snes-stage').dataset.crt, vis:getComputedStyle(document.querySelector('.crt-overlay')).display!=='none', txt:document.getElementById('btn-crt').textContent, ap:document.getElementById('btn-crt').getAttribute('aria-pressed')})`);
    await clickId(cdp,'btn-crt'); const crt2=await cdp.eval(`({d:document.getElementById('snes-stage').dataset.crt, vis:getComputedStyle(document.querySelector('.crt-overlay')).display!=='none', txt:document.getElementById('btn-crt').textContent, ap:document.getElementById('btn-crt').getAttribute('aria-pressed')})`);
    if(JSON.stringify(crt0)!==JSON.stringify({d:'subtle',vis:true,txt:'CRT: Subtle',ap:'true'})||JSON.stringify(crt1)!==JSON.stringify({d:'off',vis:false,txt:'CRT: Off',ap:'false'})||JSON.stringify(crt2)!==JSON.stringify(crt0)) problems.push('CRT overlay/label/aria sequence wrong: '+JSON.stringify([crt0,crt1,crt2]));
    // Drive the zoom cycle until state.zoom returns to 'auto' (theater
    // auto-enables at 3x), then toggle theater explicitly: off, then on
    // with auto scale -> 3x (768x672).
    for(let i=0;i<6 && (await state(cdp)).zoom!=='auto';i++) await clickId(cdp,'btn-zoom');
    await clickId(cdp,'btn-theater'); if((await state(cdp)).theater!==false) problems.push('SNES theater toggle-off failed');
    await clickId(cdp,'btn-theater'); info=await baseInfo(cdp,'snes-canvas');
    if(info.st.theater!==true || !(Math.abs(info.canvasCssW-768)<1 && info.devW%256===0)) problems.push(`SNES theater geometry ${info.canvasCssW}x${info.canvasCssH} theater=${info.st.theater}`);
    await shot(cdp,outDir,'desktop-snes'); record('desktop-snes',{width:1280,height:1000},'blockcraft-snes',{...info,scrollWidth:a.scrollWidth,clientWidth:a.clientWidth,innerWidth:a.innerWidth,clippedSelectors:a.clipped,crt:info.st.crt},problems);
  } finally{ await close(); }
}
// Breakpoint 920->921->942->943 + theater leave
{
  const {cdp,problems,close}=await openPage(port,{width:920,height:900,dpr:1,mobile:false});
  try{ await navigate(cdp,'blockcraft-snes'); await waitReady(cdp); await cdp.eval(PAGE_HELPERS);
    for(const w of [920,921,942,943]){ await cdp.send('Emulation.setDeviceMetricsOverride',{width:w,height:900,deviceScaleFactor:1,mobile:false}); await sleep(400); const a=await audit(cdp,w,problems); if(a.scrollWidth>w) problems.push(`breakpoint ${w}: scrollWidth ${a.scrollWidth}`); }
    await clickId(cdp,'btn-theater'); await sleep(300); const a=await audit(cdp,943,problems);
    await clickId(cdp,'btn-theater'); if((await state(cdp)).theater!==false) problems.push('theater leave failed at 943');
    const info=await baseInfo(cdp,'snes-canvas'); record('desktop-breakpoints',{width:943,height:900},'blockcraft-snes',{...info,scrollWidth:a.scrollWidth,clientWidth:a.clientWidth,innerWidth:a.innerWidth,clippedSelectors:a.clipped},problems);
  } finally{ await close(); }
}
if (bySlug('blockcraft-nes')) {
  const {cdp,problems,close}=await openPage(port,{width:1280,height:1000,dpr:1,mobile:false});
  try{ await navigate(cdp,'blockcraft-nes'); await sleep(2500); await cdp.eval(PAGE_HELPERS); const a=await audit(cdp,1280,problems);
    const st=await state(cdp);
    if(st.player!=='none'||st.backend!=='none') problems.push('NES player/backend not none: '+JSON.stringify(st));
    const hidden=await cdp.eval(`['snes-stage','btn-zoom','btn-theater','btn-crt','btn-touch-pad','btn-keys-help'].filter(id=>{const el=document.getElementById(id); return el && getComputedStyle(el).display!=='none';})`);
    const dmgVis=await cdp.eval(`(()=>{const el=document.querySelector('.dmg-shell'); return el && getComputedStyle(el).display!=='none';})()`);
    if(dmgVis) hidden.push('.dmg-shell');
    if(hidden.length) problems.push('NES hidden controls visible: '+hidden.join(','));
    const clip=await cdp.eval(`(()=>{const el=document.getElementById('clip-stage'); const r=el.getBoundingClientRect(); return r.width>0&&r.height>0;})()`);
    if(!clip) problems.push('#clip-stage not visible on NES');
    const dl=await cdp.eval(`(()=>{const a=document.querySelector('#btn-download[href$=".nes"]'); if(!a) return null; const r=a.getBoundingClientRect(); return {vis:r.width>0&&r.height>0, href:a.getAttribute('href')};})()`);
    if(!dl || !dl.vis) problems.push('NES .nes download link missing/hidden in #clip-stage');
    await sleep(1500); const st2=await state(cdp); if(st2.frames!==0) problems.push('NES started an emulator (frames='+st2.frames+')');
    record('desktop-nes',{width:1280,height:1000},'blockcraft-nes',{scrollWidth:a.scrollWidth,clientWidth:a.clientWidth,innerWidth:a.innerWidth,clippedSelectors:a.clipped},problems);
  } finally{ await close(); }
}

// ---------- Mobile 390x844 ----------
for (const slug of ['blockcraft-gb','blockcraft-snes']) {
  const canvasId = slug.endsWith('snes') ? 'snes-canvas' : 'gb-canvas';
  const {cdp,problems,close}=await openPage(port,{width:390,height:844,dpr:2,mobile:true});
  try{ await navigate(cdp,slug); await waitReady(cdp); await cdp.eval(PAGE_HELPERS);
    const a=await audit(cdp,390,problems,{touch:true}); const info=await baseInfo(cdp,canvasId);
    const minNative = slug.endsWith('snes') ? 256 : 160;
    if(!(info.canvasCssW>minNative)) problems.push(`${canvasId} cssW ${info.canvasCssW} not > ${minNative}`);
    if(!/pixelated|crisp-edges/.test(info.geo.rendering)) problems.push('image-rendering not crisp: '+info.geo.rendering);
    if(slug.endsWith('snes')){ const pad=await cdp.eval(`getComputedStyle(document.getElementById('snes-touch-pad')).display`); if(pad==='none') problems.push('SNES touch pad hidden on mobile auto'); }
    if(a.minTouchBoxPx!==null && a.minTouchBoxPx<44) problems.push('min touch box '+a.minTouchBoxPx+' < 44');
    // key legends collapsed by default, toggled by #btn-keys-help
    const legendSel = slug.endsWith('snes') ? '.snes-keys' : '.kbd-bar';
    const before=await cdp.eval(`({vis:getComputedStyle(document.querySelector(${JSON.stringify(legendSel)})).display!=='none', exp:document.getElementById('btn-keys-help').getAttribute('aria-expanded')})`);
    await tapElement(cdp,'#btn-keys-help');
    const after=await cdp.eval(`({vis:getComputedStyle(document.querySelector(${JSON.stringify(legendSel)})).display!=='none', exp:document.getElementById('btn-keys-help').getAttribute('aria-expanded')})`);
    if(before.vis || before.exp!=='false' || !after.vis || after.exp!=='true') problems.push('keys legend toggle failed: '+JSON.stringify([before,after]));
    await tapElement(cdp,'#btn-keys-help');
    const closed=await cdp.eval(`({vis:getComputedStyle(document.querySelector(${JSON.stringify(legendSel)})).display!=='none', exp:document.getElementById('btn-keys-help').getAttribute('aria-expanded')})`);
    if(closed.vis || closed.exp!=='false') problems.push('keys legend did not close: '+JSON.stringify(closed));
    if(slug==='blockcraft-gb'){
      const beforeHash=(await cdp.eval(`__verify.hashCanvas('gb-canvas')`)).hash;
      await tapElement(cdp,'[data-btn="start"]');
      const w=await cdp.eval(`__verify.watch('gb-canvas',30,800,false)`);
      const afterHash=(await cdp.eval(`__verify.hashCanvas('gb-canvas')`)).hash;
      if(afterHash===beforeHash && w.distinct<2) problems.push('GB touch START changed nothing');
      if((await pressedMap(cdp,'data-btn')).length) problems.push('GB .pressed left after START tap');
    } else {
      // Title pool: sample THROUGH >=256 emulated frames (learning stable
      // pixels throughout), on a nonblank advancing canvas, with min wall time.
      const w=await cdp.eval(`__verify.watchFrames('snes-canvas',256,${MIN_WATCH_MS},true)`);
      if(w.colors<2 || w.distinct<2) problems.push('SNES title pool blank/static');
      if(w.frames<256) problems.push('SNES title pool covered only '+w.frames+' emulated frames');
      if(w.samples<w.frames*0.25) problems.push('SNES title pool sampled only '+w.samples+' frames for '+w.frames+' emulated frames');
      const idle=await cdp.eval(`__verify.judge('snes-canvas',${START_SETTLE_MS})`);
      if(!(idle.stable>=MIN_STATIC_FRACTION*idle.total && idle.kept>0.5)) problems.push(`SNES idle title check failed stable=${idle.stable} kept=${idle.kept}`);
      await tapElement(cdp,'[data-snes-btn="start"]');
      const after=await cdp.eval(`__verify.judge('snes-canvas',${START_SETTLE_MS})`);
      if(after.kept>TITLE_KEPT_AFTER_START) problems.push(`SNES title still kept ${after.kept} after START`);
      // D-pad slide + multitouch A
      await cdp.eval(`document.querySelector('.snes-dpad').scrollIntoView({block:'center',inline:'nearest'})`); await sleep(200);
      const aPt=await touchAt(cdp,'[data-snes-btn="a"]'); const cPt=await touchAt(cdp,'.snes-dpad-center');
      const lPt=await touchAt(cdp,'[data-snes-btn="left"]'); const rPt=await touchAt(cdp,'[data-snes-btn="right"]');
      await touchStart(cdp,{x:aPt.x,y:aPt.y,id:1,radiusX:12,radiusY:12,force:1});
      await touchStart(cdp,{x:cPt.x,y:cPt.y,id:2,radiusX:12,radiusY:12,force:1}); await sleep(150);
      await touchMove(cdp,[{x:aPt.x,y:aPt.y,id:1,radiusX:12,radiusY:12,force:1},{x:lPt.x,y:lPt.y,id:2,radiusX:12,radiusY:12,force:1}]); await sleep(200);
      let pm=await pressedMap(cdp,'data-snes-btn'); if(!pm.includes('left')||!pm.includes('a')) problems.push('slide to left lost A/left: '+pm);
      await touchMove(cdp,[{x:aPt.x,y:aPt.y,id:1,radiusX:12,radiusY:12,force:1},{x:rPt.x,y:rPt.y,id:2,radiusX:12,radiusY:12,force:1}]); await sleep(200);
      pm=await pressedMap(cdp,'data-snes-btn'); if(!pm.includes('right')||pm.includes('left')||!pm.includes('a')) problems.push('slide to right wrong: '+pm);
      await touchEnd(cdp); await sleep(200);
      if((await pressedMap(cdp,'data-snes-btn')).length) problems.push('SNES .pressed left after multitouch end');
      // Live rotation 390x844 -> 844x390 -> 390x844 -> 320x640: audit and
      // canvas-parent fit at EVERY stop, with advancing frames between stops.
      const framesBefore=(await state(cdp)).frames;
      await cdp.send('Emulation.setDeviceMetricsOverride',{width:844,height:390,deviceScaleFactor:2,mobile:true}); await sleep(600);
      const land=await audit(cdp,844,problems,{touch:true});
      const lg=await cdp.eval(`__verify.geometry('snes-canvas')`); const parentWv=await cdp.eval(`document.getElementById('snes-canvas').parentElement.clientWidth`);
      if(lg.cssW>parentWv) problems.push(`landscape canvas ${lg.cssW} > parent ${parentWv}`);
      if((await state(cdp)).frames<=framesBefore) problems.push('SNES frames did not advance after rotation');
      const infoLand=await baseInfo(cdp,'snes-canvas');
      record('mobile-390-snes-landscape',{width:844,height:390},slug,{...infoLand,scrollWidth:land.scrollWidth,clientWidth:land.clientWidth,innerWidth:land.innerWidth,clippedSelectors:land.clipped,minTouchBoxPx:land.minTouchBoxPx},problems);
      await cdp.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:2,mobile:true}); await sleep(600);
      const back=await audit(cdp,390,problems,{touch:true});
      if((await state(cdp)).frames<=framesBefore) problems.push('SNES frames did not advance returning to portrait');
      await cdp.send('Emulation.setDeviceMetricsOverride',{width:320,height:640,deviceScaleFactor:2,mobile:true}); await sleep(600);
      const narrow=await audit(cdp,320,problems,{touch:true});
      const info2=await baseInfo(cdp,canvasId);
      record('mobile-390-snes-rotation',{width:390,height:844},slug,{...info2,scrollWidth:back.scrollWidth,clientWidth:back.clientWidth,innerWidth:back.innerWidth,clippedSelectors:back.clipped,minTouchBoxPx:back.minTouchBoxPx},problems);
      record('mobile-320-snes-rotation',{width:320,height:640},slug,{...info2,scrollWidth:narrow.scrollWidth,clientWidth:narrow.clientWidth,innerWidth:narrow.innerWidth,clippedSelectors:narrow.clipped,minTouchBoxPx:narrow.minTouchBoxPx},problems);
      continue;
    }
    await shot(cdp,outDir,'mobile-390-'+slug);
    record('mobile-390',{width:390,height:844},slug,{...info,scrollWidth:a.scrollWidth,clientWidth:a.clientWidth,innerWidth:a.innerWidth,clippedSelectors:a.clipped,minTouchBoxPx:a.minTouchBoxPx},problems);
  } finally{ await close(); }
}

// ---------- Handheld ownership (GB + GBC at 320 & 390, observed + control) ----------
// One shared step sequence, run twice per profile: once with the joyp
// observer installed (assert BOTH .pressed and observed core _set_joyp_*
// calls at every transition) and once on an untouched page (assert .pressed
// identically, proving the observer does not change behaviour).
async function ownershipSteps(cdp, problems, observed){
  const joy = async (n) => observed ? await joyp(cdp,n) : null;
  const expect = async (label, pressedCheck, coreCheck) => {
    const pm = await pressedMap(cdp,'data-btn');
    if(pressedCheck && !pressedCheck(pm)) problems.push(label+': .pressed='+JSON.stringify(pm));
    if(observed && coreCheck) for(const [k,v] of Object.entries(coreCheck)){ const got=await joy(k); if(got!==v) problems.push(label+`: core ${k}=${got}, expected ${v}`); }
  };
  const aPt=await touchAt(cdp,'[data-btn="a"]');
  // 1. Hold A (touch id1), slide second touch Left->Right
  await touchStart(cdp,{x:aPt.x,y:aPt.y,id:1,radiusX:12,radiusY:12,force:1}); await sleep(150);
  await expect('A touch down', (pm)=>pm.includes('a'), {A:1});
  const dPt=await touchAt(cdp,'.dpad-center'); await touchStart(cdp,{x:dPt.x,y:dPt.y,id:2,radiusX:12,radiusY:12,force:1}); await sleep(150);
  const lPt=await touchAt(cdp,'[data-btn="left"]'); await touchMove(cdp,[{x:aPt.x,y:aPt.y,id:1},{x:lPt.x,y:lPt.y,id:2}]); await sleep(200);
  await expect('slide to Left', (pm)=>pm.includes('left')&&pm.includes('a'), {left:1, A:1});
  const rPt=await touchAt(cdp,'[data-btn="right"]'); await touchMove(cdp,[{x:aPt.x,y:aPt.y,id:1},{x:rPt.x,y:rPt.y,id:2}]); await sleep(200);
  await expect('slide to Right', (pm)=>pm.includes('right')&&!pm.includes('left')&&pm.includes('a'), {left:0, right:1, A:1});
  await touchEnd(cdp); await sleep(200);
  await expect('release all', (pm)=>pm.length===0, {A:0, right:0});
  // 2. dpad-center -> Left -> touchCancel
  await touchStart(cdp,{x:dPt.x,y:dPt.y,id:2,radiusX:12,radiusY:12,force:1}); await sleep(150);
  await touchMove(cdp,[{x:lPt.x,y:lPt.y,id:2}]); await sleep(200);
  await expect('slide to Left pre-cancel', (pm)=>pm.includes('left'), {left:1});
  await touchCancel(cdp); await sleep(200);
  await expect('after touchCancel', (pm)=>!pm.includes('left'), {left:0});
  // 3a. Keyboard+touch A, both orders, plus two-key A
  await cdp.eval(`document.getElementById('gb-canvas').focus()`);
  await keyEvent(cdp,'x','KeyX',88,{up:false}); await touchStart(cdp,{x:aPt.x,y:aPt.y,id:1}); await sleep(150);
  await keyEvent(cdp,'x','KeyX',88,{down:false}); await sleep(150);
  await expect('keyboard released first (touch A)', (pm)=>pm.includes('a'), {A:1});
  await touchEnd(cdp); await sleep(150);
  await expect('touch A released second', (pm)=>!pm.includes('a'), {A:0});
  await touchStart(cdp,{x:aPt.x,y:aPt.y,id:1}); await keyEvent(cdp,'x','KeyX',88,{up:false}); await sleep(150);
  await touchEnd(cdp); await sleep(150);
  await expect('touch released first (keyboard A)', (pm)=>pm.includes('a'), {A:1});
  await keyEvent(cdp,'x','KeyX',88,{down:false}); await sleep(150);
  await expect('keyboard A released second', (pm)=>!pm.includes('a'), {A:0});
  await keyEvent(cdp,'x','KeyX',88,{up:false}); await keyEvent(cdp,'j','KeyJ',74,{up:false}); await sleep(150);
  await expect('both A keys down', (pm)=>pm.includes('a'), {A:1});
  await keyEvent(cdp,'x','KeyX',88,{down:false}); await sleep(150);
  await expect('one A key released', (pm)=>pm.includes('a'), {A:1});
  await keyEvent(cdp,'j','KeyJ',74,{down:false}); await sleep(150);
  await expect('both A keys released', (pm)=>!pm.includes('a'), {A:0});
  // 3b. ArrowRight + KeyD mapped to Right, both orders
  await keyEvent(cdp,'ArrowRight','ArrowRight',39,{up:false}); await touchStart(cdp,{x:rPt.x,y:rPt.y,id:1}); await sleep(150);
  await touchEnd(cdp); await sleep(150);
  await expect('Right touch-first release', (pm)=>pm.includes('right'), {right:1});
  await keyEvent(cdp,'ArrowRight','ArrowRight',39,{down:false}); await sleep(150);
  await expect('Right keyboard released second', (pm)=>!pm.includes('right'), {right:0});
  await keyEvent(cdp,'d','KeyD',68,{up:false}); await touchStart(cdp,{x:rPt.x,y:rPt.y,id:1}); await sleep(150);
  await keyEvent(cdp,'d','KeyD',68,{down:false}); await sleep(150);
  await expect('Right keyboard-first release', (pm)=>pm.includes('right'), {right:1});
  await touchEnd(cdp); await sleep(150);
  await expect('Right touch released second', (pm)=>!pm.includes('right'), {right:0});
  // 4. Escape while holding touch B, checked BEFORE the finger lifts
  const bPt=await touchAt(cdp,'[data-btn="b"]'); await cdp.eval(`document.getElementById('gb-canvas').focus()`);
  await touchStart(cdp,{x:bPt.x,y:bPt.y,id:1}); await sleep(200);
  await expect('B touch down pre-Escape', (pm)=>pm.includes('b'), {B:1});
  await cdp.send('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27,nativeVirtualKeyCode:27}); await sleep(200);
  await expect('Escape while finger still down', (pm)=>!pm.includes('b'), {B:0});
  await touchMove(cdp,[{x:lPt.x,y:lPt.y,id:1}]); await sleep(200);
  await expect('still-down finger must not re-latch', (pm)=>pm.length===0, {B:0, left:0});
  await touchEnd(cdp); await sleep(150);
  await expect('B clean lift', (pm)=>pm.length===0, {B:0});
  // 5. Escape with wiki results open AND canvas focused + key held: the
  // search-clear branch must not swallow the input release.
  await cdp.eval(`document.getElementById('hub-wiki-search-input').focus(); document.getElementById('hub-wiki-search-input').value='Game Boy'; document.getElementById('hub-wiki-search-input').dispatchEvent(new Event('input',{bubbles:true}));`);
  await sleep(500);
  if(!(await cdp.eval(`document.getElementById('hub-wiki-search-results').children.length`))) problems.push('Escape+search: results did not open for setup');
  await cdp.eval(`document.getElementById('gb-canvas').focus()`);
  await keyEvent(cdp,'x','KeyX',88,{up:false}); await sleep(150);
  await expect('KeyX held with results open', (pm)=>pm.includes('a'), {A:1});
  await cdp.send('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27,nativeVirtualKeyCode:27}); await sleep(200);
  await expect('Escape with results open releases key', (pm)=>!pm.includes('a'), {A:0});
  if(await cdp.eval(`document.getElementById('hub-wiki-search-results').children.length`)) problems.push('Escape with results open did not clear results');
  await keyEvent(cdp,'x','KeyX',88,{down:false});
}
async function ownershipScenario(slug, width, height){
  // Observed run
  const problems=[];
  const opened=await openPage(port,{width,height,dpr:2,mobile:true,observeJoyp:true});
  const {cdp,close}=opened; problems.push(...opened.problems);
  try{ await navigate(cdp,slug); await waitReady(cdp); await cdp.eval(PAGE_HELPERS);
    await waitFor(cdp,`window.__joyp!==undefined && !!window.__binjgbMod && Object.keys(window.__binjgbMod).some(k=>k.startsWith('_set_joyp_') && window.__binjgbMod[k].__joypWrap)`,{label:'joyp-wrapped core',timeoutMs:45000});
    // Liveness probe: a real key cycle must produce an observed core call,
    // proving the wrapper is live (not merely present) before the cases run.
    await cdp.eval(`document.getElementById('gb-canvas').focus()`);
    await keyEvent(cdp,'x','KeyX',88); await sleep(100);
    if(!await cdp.eval(`window.__joypCalls.some(([k])=>k==='_set_joyp_A')`)) problems.push('joyp observer never saw a _set_joyp_A call (wrapper not live)');
    await ownershipSteps(cdp, problems, true);
    const a=await audit(cdp,width,problems,{touch:true}); const info=await baseInfo(cdp,'gb-canvas');
    record('ownership-observed',{width,height},slug,{...info,scrollWidth:a.scrollWidth,clientWidth:a.clientWidth,innerWidth:a.innerWidth,clippedSelectors:a.clipped,minTouchBoxPx:a.minTouchBoxPx},problems);
  } catch(e){ problems.push('ownership exception: '+e.message); record('ownership-observed',{width,height},slug,{},problems); }
  finally{ await close(); }
  // Control run: untouched factory, same inputs, .pressed-only agreement
  const cproblems=[];
  const openedC=await openPage(port,{width,height,dpr:2,mobile:true});
  const {cdp:cdpC,close:closeC}=openedC; cproblems.push(...openedC.problems);
  try{ await navigate(cdpC,slug); await waitReady(cdpC); await cdpC.eval(PAGE_HELPERS);
    await ownershipSteps(cdpC, cproblems, false);
    record('ownership-control',{width,height},slug,{},cproblems);
  } catch(e){ cproblems.push('control exception: '+e.message); record('ownership-control',{width,height},slug,{},cproblems); }
  finally{ await closeC(); }
}
for (const slug of ['blockcraft-gb','blockcraft-gbc']) for (const [w,h] of [[320,640],[390,844]]) await ownershipScenario(slug,w,h);

// ---------- Narrow 360/320 layout + hitboxes ----------
for (const slug of ['blockcraft-gb','blockcraft-gbc','blockcraft-snes']) {
  for (const [w,h] of [[360,800],[320,640]]) {
    const {cdp,problems,close}=await openPage(port,{width:w,height:h,dpr:2,mobile:true});
    try{ await navigate(cdp,slug); await waitReady(cdp); await cdp.eval(PAGE_HELPERS);
      const a=await audit(cdp,w,problems,{touch:true});
      if(a.minTouchBoxPx!==null && a.minTouchBoxPx<44) problems.push('min touch box '+a.minTouchBoxPx+' < 44 at '+w);
      const canvasId=slug.endsWith('snes')?'snes-canvas':'gb-canvas'; const info=await baseInfo(cdp,canvasId);
      record('narrow-'+w,{width:w,height:h},slug,{...info,scrollWidth:a.scrollWidth,clientWidth:a.clientWidth,innerWidth:a.innerWidth,clippedSelectors:a.clipped,minTouchBoxPx:a.minTouchBoxPx},problems);
    } finally{ await close(); }
  }
}
if (bySlug('blockcraft-nes')) {
  for (const [w,h] of [[360,800],[320,640]]) {
  const {cdp,problems,close}=await openPage(port,{width:w,height:h,dpr:2,mobile:true});
  try{ await navigate(cdp,'blockcraft-nes'); await sleep(2000); const a=await audit(cdp,w,problems,{touch:false});
    const st=await state(cdp); if(st.player!=='none') problems.push('NES player not none at '+w+': '+JSON.stringify(st));
    const dl=await cdp.eval(`(()=>{const a=document.querySelector('#btn-download[href$=".nes"]'); if(!a) return null; const r=a.getBoundingClientRect(); return r.width>0&&r.height>0;})()`);
    if(!dl) problems.push('NES .nes download link missing/hidden at '+w);
    record('narrow-'+w+'-nes',{width:w,height:h},'blockcraft-nes',{scrollWidth:a.scrollWidth,clientWidth:a.clientWidth,innerWidth:a.innerWidth,clippedSelectors:a.clipped},problems);
  } finally{ await close(); }
  }
}

// ---------- Wiki search (320 + 844 landscape, open-results) & room navigation ----------
async function typeSearch(cdp){
  await cdp.eval(`document.getElementById('hub-wiki-search-input').focus()`);
  await cdp.send('Input.insertText',{text:'Game Boy'});
  await sleep(700);
}
async function openResultsCheck(cdp, width, problems){
  const chk=await cdp.eval(`(() => {
    const ul=document.getElementById('hub-wiki-search-results');
    const hitCenter=(el)=>{ const r=el.getBoundingClientRect(); const h=document.elementFromPoint(r.left+r.width/2, r.top+r.height/2); return h===el || (h && el.contains(h)); };
    const last=ul.querySelector('li:last-child a');
    let lastVisible=false; if(last){ last.scrollIntoView({block:'nearest'}); const r=last.getBoundingClientRect(); lastVisible = r.top>=0 && r.bottom<=window.innerHeight && r.left>=0 && r.right<=${width}; }
    return {count:ul.children.length, pos:getComputedStyle(ul).position, ttyHit:hitCenter(document.getElementById('nav-tty')), punchHit:hitCenter(document.getElementById('nav-punch')), lastVisible, scrollWidth:document.documentElement.scrollWidth, innerWidth:window.innerWidth};
  })()`);
  if(!chk.count) problems.push(`wiki search returned no results for "Game Boy" @${width}`);
  if(chk.pos!=='static') problems.push(`wiki results not in-flow @${width} (position=${chk.pos})`);
  if(!chk.ttyHit) problems.push(`open wiki results cover #nav-tty hit center @${width}`);
  if(!chk.punchHit) problems.push(`open wiki results cover #nav-punch hit center @${width}`);
  if(!chk.lastVisible) problems.push(`last wiki result not reachable @${width}`);
  if(chk.scrollWidth>width) problems.push(`wiki search widened document to ${chk.scrollWidth} @${width}`);
  if(chk.innerWidth>width) problems.push(`innerWidth ${chk.innerWidth} > requested ${width}`);
  return chk;
}
for (const [w,h] of [[320,640],[844,390]]) {
  const {cdp,problems,close}=await openPage(port,{width:w,height:h,dpr:2,mobile:true});
  try{ await navigate(cdp,'blockcraft-gb'); await sleep(1500); await cdp.eval(PAGE_HELPERS);
    await typeSearch(cdp);
    await openResultsCheck(cdp,w,problems);
    // Enter in the input must not navigate or throw; results stay open.
    await keyEvent(cdp,'Enter','Enter',13,{text:'\r'}); await sleep(300);
    if(!await cdp.eval(`document.getElementById('hub-wiki-search-results').children.length`)) problems.push('Enter cleared wiki results @'+w);
    if(!(await cdp.eval('location.hash')).startsWith('#blockcraft')) problems.push('Enter navigated away @'+w);
    // Tab moves focus to the first wiki result link.
    await keyEvent(cdp,'Tab','Tab',9); await sleep(200);
    const foc=await cdp.eval(`(()=>{const a=document.activeElement; return a ? {tag:a.tagName, id:a.id||'', inResults:!!(a && a.closest && a.closest('#hub-wiki-search-results'))} : null;})()`);
    if(!foc || foc.tag!=='A' || !foc.inResults) problems.push('Tab did not land on a wiki result link @'+w+' (focus='+JSON.stringify(foc)+')');
    await keyEvent(cdp,'Escape','Escape',27); await sleep(300);
    const afterEsc=await cdp.eval(`document.getElementById('hub-wiki-search-results').children.length`);
    if(afterEsc!==0) problems.push('Escape did not clear wiki results @'+w);
    const a=await audit(cdp,w,problems,{touch:true});
    record(`mobile-${w}-search`,{width:w,height:h},'blockcraft-gb',{scrollWidth:a.scrollWidth,clientWidth:a.clientWidth,innerWidth:a.innerWidth,clippedSelectors:a.clipped,minTouchBoxPx:a.minTouchBoxPx},problems);
  } finally{ await close(); }
}
// Room navigation: trusted tap AND keyboard (focus + Enter) per destination.
for (const [navId,path,mode] of [['nav-tty','./tty/','tap'],['nav-punch','./punch/','tap'],['nav-tty','./tty/','keys'],['nav-punch','./punch/','keys']]) {
  const {cdp,problems,close}=await openPage(port,{width:320,height:640,dpr:2,mobile:true});
  try{ await navigate(cdp,'blockcraft-gb'); await sleep(1200);
    if(mode==='tap'){ await tapElement(cdp,'#'+navId); }
    else { await cdp.eval(`document.getElementById('${navId}').focus()`); await sleep(150);
      await keyEvent(cdp,'Enter','Enter',13,{text:'\r'}); }
    await sleep(1200);
    const url=await cdp.eval('location.pathname'); const title=await cdp.eval('document.title');
    if(!url.endsWith(path.replace('./',''))) problems.push(`${navId} (${mode}) navigated to ${url}, expected ${path}`);
    if(!title) problems.push(`${navId} (${mode}) destination has no title`);
    await shot(cdp,outDir,`mobile-320-${navId}-${mode}`);
    record(`mobile-320-room-${navId}-${mode}`,{width:320,height:640},'blockcraft-gb',{},problems);
  } finally{ await close(); }
}

// Enter on a focused wiki result link navigates to the wiki page.
{
  const {cdp,problems,close}=await openPage(port,{width:320,height:640,dpr:2,mobile:true});
  try{ await navigate(cdp,'blockcraft-gb'); await sleep(1200); await typeSearch(cdp);
    const ok=await cdp.eval(`(()=>{const a=document.querySelector('#hub-wiki-search-results li a'); if(!a) return false; a.focus(); return document.activeElement===a;})()`);
    if(!ok) problems.push('Enter-on-result: no result link to focus');
    await keyEvent(cdp,'Enter','Enter',13,{text:'\\r'}); await sleep(1200);
    const path=await cdp.eval('location.pathname');
    if(!path.includes('wiki')) problems.push('Enter on wiki result link went to '+path+', expected wiki');
    record('mobile-320-search-enter-link',{width:320,height:640},'blockcraft-gb',{},problems);
  } finally{ await close(); }
}
// ---------- Delayed GB WASM: switch to SNES while binjgb.wasm pending ----------
{
  const {cdp,problems,close}=await openPage(port,{width:1280,height:1000,dpr:1,mobile:false});
  try{
    let pending=null, completed=false;
    cdp.on((m,p)=>{ if(m==='Fetch.requestPaused' && p.request.url.includes('binjgb.wasm') && !pending){ pending=p; }
      else if(m==='Network.responseReceived' && pending && p.response?.url?.includes('binjgb.wasm')) completed=true; });
    await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*binjgb.wasm'}]});
    await navigate(cdp,'blockcraft-gb');
    for(let i=0;i<100 && !pending;i++) await sleep(200);
    if(!pending) problems.push('delayed-WASM: binjgb.wasm was never intercepted (race not created)');
    await navigate(cdp,'blockcraft-snes'); await waitReady(cdp,{timeoutMs:45000});
    const st1=await state(cdp); if(st1.player!=='lakesnes'||st1.slug!=='blockcraft-snes') problems.push('SNES not running after switch during pending GB WASM: '+JSON.stringify(st1));
    if(!pending) throw new Error('no pending binjgb.wasm to release');
    await cdp.send('Fetch.continueRequest',{requestId:pending.requestId});
    for(let i=0;i<50 && !completed;i++) await sleep(200);
    if(!completed) problems.push('delayed-WASM: released response never completed');
    await sleep(2500);
    const st2=await state(cdp);
    if(st2.slug!=='blockcraft-snes' || st2.player!=='lakesnes') problems.push('delayed GB WASM resurrected GB: '+JSON.stringify(st2));
    if(st2.frames<=st1.frames) problems.push(`SNES frames did not advance after delayed release: ${st1.frames} -> ${st2.frames}`);
    const hash=await cdp.eval('location.hash'); if(hash!=='#blockcraft-snes') problems.push('URL hash drifted after delayed response: '+hash);
    // Reload: hash, active cart and advancing frames must still agree.
    await navigate(cdp,'blockcraft-snes'); const st3=await waitReady(cdp,{timeoutMs:45000}); await sleep(1000);
    const st4=await state(cdp);
    if(st3.slug!=='blockcraft-snes'||st3.player!=='lakesnes'||st4.frames<=st3.frames) problems.push(`after reload agreement broken: ${JSON.stringify(st3)} -> frames ${st4.frames}`);
    if(await cdp.eval('location.hash')!=='#blockcraft-snes') problems.push('URL hash drifted after reload');
    record('delayed-wasm-switch',{width:1280,height:1000},'blockcraft-snes',{},problems);
  } catch(e){ record('delayed-wasm-switch',{width:1280,height:1000},'blockcraft-snes',{},['delayed-wasm exception: '+e.message]); }
  finally{ await close(); }
}
// Control: delayed GB ROM (binjgb.wasm held) still boots GB normally on release.
{
  const gbRom=bySlug('blockcraft-gb')?.rom_url;
  if(!gbRom){ record('delayed-rom-control',{width:1280,height:1000},'blockcraft-gb',{},['no GB rom_url in manifest']); }
  else {
  const {cdp,problems,close}=await openPage(port,{width:1280,height:1000,dpr:1,mobile:false});
  try{
    let pending=null, completed=false;
    cdp.on((m,p)=>{ if(m==='Fetch.requestPaused' && p.request.url.includes('binjgb.wasm') && !pending){ pending=p; }
      else if(m==='Network.responseReceived' && pending && p.response?.url?.includes('binjgb.wasm')) completed=true; });
    await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*binjgb.wasm'}]});
    await navigate(cdp,'blockcraft-gb');
    for(let i=0;i<100 && !pending;i++) await sleep(200);
    if(!pending) problems.push('delayed-rom control: binjgb.wasm never intercepted');
    if(pending) await cdp.send('Fetch.continueRequest',{requestId:pending.requestId});
    for(let i=0;i<50 && !completed;i++) await sleep(200);
    const st=await waitReady(cdp,{timeoutMs:45000}); await sleep(1000);
    if(st.slug!=='blockcraft-gb'||st.player!=='binjgb') problems.push('delayed-rom control did not boot GB: '+JSON.stringify(st));
    if((await state(cdp)).frames<=st.frames) problems.push('delayed-rom control frames not advancing');
    record('delayed-rom-control',{width:1280,height:1000},'blockcraft-gb',{},problems);
  } catch(e){ record('delayed-rom-control',{width:1280,height:1000},'blockcraft-gb',{},['delayed-rom control exception: '+e.message]); }
  finally{ await close(); }
  }
}

const ok = scenarios.length>0 && scenarios.every((s)=>s.problems.length===0);
writeFileSync(join(outDir,'mobile-report.json'), JSON.stringify({ok, scenarios}, null, 2));
cleanup();
console.log(ok ? 'verify_web_mobile: all checks passed' : 'verify_web_mobile: FAILED');
process.exit(ok ? 0 : 1);
