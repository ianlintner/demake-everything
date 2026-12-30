/* viewer.js — demo/upload state machine, orbit input, budget HUD. */
import { parseGlb } from "./glb.js";
import { createRenderer } from "./renderer.js";

const PRESETS = {
  ps1: { jitter: true, affineUv: true, filterMode: "nearest" },
  n64: { jitter: false, affineUv: false, filterMode: "n64_3point" },
  dkc: { jitter: false, affineUv: false, filterMode: "nearest" },
};
const $ = (id) => document.getElementById(id);

export function createViewer() {
  const backend = new URLSearchParams(location.search).get("backend") || "auto";
  const renderer = createRenderer($("mesh-canvas"), { preferredBackend: backend });
  const state = {
    loaded: false, sourceKind: "demo", demoId: "", meshKey: null, mode: "ps1",
    rendererBackend: renderer.backend, crt: false, jitter: true, affineUv: true,
    yaw: 0.6, pitch: 0.35, zoom: 1, tris: 0, verts: 0, texBytes: 0, maxTexBytes: 0,
    usedColors: 0, maxColors: 0, maxTris: 0, texWidth: 0, texHeight: 0,
    filterMode: "nearest", ok: false, frames: 0, demos: [], uploadPngUrl: null,
  };
  let current = null; // {parsed, image, pixels}
  let loadToken = 0;
  const clearUploadPng = () => {
    if (state.uploadPngUrl) { try { URL.revokeObjectURL(state.uploadPngUrl); } catch {} state.uploadPngUrl = null; }
    state._uploadReport = null;
  };

  const draw = () => {
    if (current) {
      renderer.draw({ yaw: state.yaw, pitch: state.pitch, zoom: state.zoom,
        jitter: state.jitter, affineUv: state.affineUv, filterMode: state.filterMode,
        target: current.parsed.bounds.center, radius: current.parsed.bounds.radius });
      state.frames = renderer.frames;
    }
  };
  const applyPreset = (mode) => {
    Object.assign(state, PRESETS[mode] || PRESETS.ps1);
    for (const m of ["ps1", "n64", "dkc"]) {
      const b = $("mode-" + m); if (b) b.classList.toggle("active", m === mode);
    }
  };
  const showCanvas = () => {
    $("mesh-canvas").style.display = "";
    $("dkc-sheet-img").style.display = "none";
    $("dkc-empty-note").style.display = "none";
  };
  const num = (v, dflt = 0) => (typeof v === "number" && Number.isFinite(v) ? v : dflt);
  const updateBudget = (report, parsed) => {
    const src = report || parsed?.extras || null;
    const r = (src && typeof src === "object") ? src : {};
    state.tris = num(r.tris ?? r.triCount, parsed?.triCount ?? 0);
    state.verts = num(r.verts ?? r.vertCount, parsed?.vertCount ?? 0);
    state.texWidth = num(r.tex_width); state.texHeight = num(r.tex_height);
    state.texBytes = num(r.tex_bytes); state.maxTexBytes = num(r.max_tex_bytes);
    state.usedColors = num(r.used_colors); state.maxColors = num(r.max_colors);
    state.maxTris = num(r.max_tris);
    const hasLimits = Boolean(state.maxTris || state.maxTexBytes || state.maxColors);
    state.ok = r.ok !== false && hasLimits
      && (!state.maxTris || state.tris <= state.maxTris)
      && (!state.maxTexBytes || state.texBytes <= state.maxTexBytes)
      && (!state.maxColors || state.usedColors <= state.maxColors);
    // filterMode is owned by the preset (applyPreset), never by report data.
    const p = $("budget-panel");
    if (!p) return;
    p.replaceChildren();
    const span = (text, cls) => { const el = document.createElement("span"); el.textContent = text; if (cls) el.className = cls; return el; };
    p.append(span(`${state.tris} / ${state.maxTris} tris`), document.createTextNode(" "),
      span(`${state.texWidth} x ${state.texHeight} tex`), document.createTextNode(" "),
      span(`${state.texBytes} / ${state.maxTexBytes} tex bytes`), document.createTextNode(" "),
      span(`${state.usedColors} / ${state.maxColors} colors`), document.createTextNode(" "),
      span(`filter: ${state.filterMode}`), document.createTextNode(" "),
      span(`affine_uv: ${state.affineUv}`), document.createTextNode(" "));
    const badge = document.createElement("strong");
    badge.className = state.ok ? "pass" : "fail"; badge.textContent = state.ok ? "PASS" : "FAIL";
    p.appendChild(badge);
  };
  const decodePng = async (bytes) => {
    if (bytes.byteLength > 8 * 1024 * 1024) throw new Error("png too large");
    const url = URL.createObjectURL(new Blob([bytes], { type: "image/png" }));
    const img = new Image(); img.src = url;
    try {
      await img.decode();
      if (!img.naturalWidth || !img.naturalHeight || img.naturalWidth > 2048 || img.naturalHeight > 2048) throw new Error("png dimensions out of range");
      const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
      const ctx = c.getContext("2d"); ctx.drawImage(img, 0, 0);
      const pixels = ctx.getImageData(0, 0, c.width, c.height);
      return { image: img, pixels, url };
    } catch (e) { try { URL.revokeObjectURL(url); } catch {} throw e; }
  };
  const loadParsed = async (parsed, token = loadToken) => {
    let image = null, pixels = null, embeddedUrl = null;
    if (parsed.pngBytes) { const d = await decodePng(parsed.pngBytes); if (token !== loadToken) { try { URL.revokeObjectURL(d.url); } catch {} return false; } image = d.image; pixels = d.pixels; embeddedUrl = d.url; }
    if (token !== loadToken) { if (embeddedUrl) try { URL.revokeObjectURL(embeddedUrl); } catch {} return false; }
    renderer.setScene(parsed, image, pixels);
    current = { parsed, image, pixels };
    if (embeddedUrl) try { URL.revokeObjectURL(embeddedUrl); } catch {} // image already decoded/uploaded
    draw();
    return true;
  };
  const loadDemo = async (demo) => {
    const token = ++loadToken;
    const glbRes = await fetch(`./demos/${demo.glb}`); if (!glbRes.ok) throw new Error("glb fetch failed");
    const parsed = parseGlb(await glbRes.arrayBuffer());
    const repRes = await fetch(`./demos/${demo.report}`);
    const report = repRes.ok ? await repRes.json() : null;
    if (token !== loadToken) return;
    clearUploadPng();
    if (!(await loadParsed(parsed, token))) return;
    state._lastReport = report;
    state.sourceKind = "demo"; state.demoId = demo.id; state.meshKey = demo.meshKey; state.mode = demo.preset;
    state.loaded = true;
    applyPreset(demo.preset);
    updateBudget(report, parsed);
    if (demo.preset === "dkc" && demo.spriteSheet) {
      $("mesh-canvas").style.display = "none";
      const img = $("dkc-sheet-img"); img.style.display = ""; img.src = `./demos/${demo.spriteSheet}`;
      $("dkc-empty-note").style.display = "none";
    } else showCanvas();
    draw();
  };
  const selectDemo = (id) => {
    const demo = state.demos.find((d) => d.id === id);
    if (demo) { $("demo-select").value = id; return loadDemo(demo); }
    return Promise.resolve();
  };
  const goMode = async (target) => {
    if (state.sourceKind === "demo") {
      let demo = state.demos.find((d) => d.meshKey === state.meshKey && d.preset === target)
        || state.demos.find((d) => d.preset === target);
      if (demo) return selectDemo(demo.id);
      return;
    }
    state.mode = target;
    if (target === "dkc") {
      $("mesh-canvas").style.display = "none";
      if (state.uploadPngUrl) {
        const img = $("dkc-sheet-img"); img.style.display = ""; img.src = state.uploadPngUrl;
        $("dkc-empty-note").style.display = "none";
      } else {
        $("dkc-sheet-img").style.display = "none";
        $("dkc-empty-note").style.display = "";
      }
    } else {
      showCanvas();
    }
    applyPreset(target);
    updateBudget(state._uploadReport || null, current?.parsed || null);
    draw();
  };
  const handleFiles = async (files) => {
    const token = ++loadToken;
    const list = [...files];
    let parsed = null, report = null, pngBytes = null;
    for (const f of list) {
      const name = f.name.toLowerCase();
      if (name.endsWith(".glb")) parsed = parseGlb(await f.arrayBuffer());
      else if (name.endsWith(".json")) { try { report = JSON.parse(await f.text()); if (!report || typeof report !== "object" || Array.isArray(report)) report = null; } catch { report = null; } }
      else if (name.endsWith(".png")) pngBytes = new Uint8Array(await f.arrayBuffer());
    }
    if (!parsed || token !== loadToken) return;
    clearUploadPng();
    let mode = report?.preset || parsed.extras?.preset || "ps1";
    if (!["ps1", "n64", "dkc"].includes(mode)) mode = "ps1";
    if (mode === "dkc" && !pngBytes) mode = "ps1";
    if (!(await loadParsed(parsed, token))) return;
    state.sourceKind = "upload"; state.demoId = "upload"; state.meshKey = null; state._uploadReport = report; state._lastReport = report;
    state.mode = mode;
    if (pngBytes) { const d = await decodePng(pngBytes); if (token !== loadToken) { try { URL.revokeObjectURL(d.url); } catch {} return; } state.uploadPngUrl = d.url; }
    state.loaded = true;
    updateBudget(report, parsed);
    if (mode === "dkc" && pngBytes && state.uploadPngUrl) {
      $("mesh-canvas").style.display = "none";
      const img = $("dkc-sheet-img"); img.style.display = ""; img.src = state.uploadPngUrl;
      $("dkc-empty-note").style.display = "none";
    } else showCanvas();
    applyPreset(mode);
    updateBudget(report, parsed);
    draw();
  };

  // Wiring
  $("demo-select").addEventListener("change", (e) => { selectDemo(e.target.value).catch(console.error); });
  for (const m of ["ps1", "n64", "dkc"]) $("mode-" + m).addEventListener("click", () => goMode(m).catch(console.error));
  $("toggle-crt").addEventListener("click", () => {
    state.crt = !state.crt; $("stage-wrap").classList.toggle("crt-on", state.crt);
    $("toggle-crt").setAttribute("aria-pressed", String(state.crt));
  });
  const refreshBudget = () => updateBudget(state.sourceKind === "upload" ? (state._uploadReport || null) : (state._lastReport || null), current?.parsed || null);
  $("toggle-jitter").addEventListener("click", () => { state.jitter = !state.jitter; draw(); });
  $("toggle-affine").addEventListener("click", () => { state.affineUv = !state.affineUv; refreshBudget(); draw(); });
  $("btn-reset-cam").addEventListener("click", () => { state.yaw = 0.6; state.pitch = 0.35; state.zoom = 1; draw(); });
  $("mesh-upload").addEventListener("change", (e) => { handleFiles(e.target.files).catch(console.error); e.target.value = ""; });
  const wrap = $("stage-wrap");
  wrap.addEventListener("dragover", (e) => e.preventDefault());
  wrap.addEventListener("drop", (e) => { e.preventDefault(); if (e.dataTransfer?.files.length) handleFiles(e.dataTransfer.files).catch(console.error); });

  const canvas = $("mesh-canvas");
  canvas.tabIndex = 0;
  // Pointer map: single pointer orbits; two pointers pinch-zoom only, never orbit.
  const pointers = new Map();
  let pinchDist = 0;
  const endPointer = (e) => {
    pointers.delete(e.pointerId);
    if (pointers.size < 2) pinchDist = 0;
    if (pointers.size === 1) {
      const [id] = [...pointers.keys()];
      const p = pointers.get(id); lastX = p.clientX; lastY = p.clientY;
    }
  };
  let lastX = 0, lastY = 0;
  canvas.addEventListener("pointerdown", (e) => {
    pointers.set(e.pointerId, { clientX: e.clientX, clientY: e.clientY });
    if (pointers.size === 1) { lastX = e.clientX; lastY = e.clientY; }
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener("pointermove", (e) => {
    const prev = pointers.get(e.pointerId);
    if (!prev) return; // hover without pointerdown must not orbit
    pointers.set(e.pointerId, { clientX: e.clientX, clientY: e.clientY });
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const d = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
      if (pinchDist) state.zoom = Math.max(0.4, Math.min(3, state.zoom * pinchDist / Math.max(1, d)));
      pinchDist = d; draw(); return;
    }
    if (!prev) return;
    state.yaw += (e.clientX - lastX) * 0.01;
    state.pitch = Math.max(-1.4, Math.min(1.4, state.pitch + (e.clientY - lastY) * 0.01));
    lastX = e.clientX; lastY = e.clientY; draw();
  });
  canvas.addEventListener("pointerup", endPointer);
  canvas.addEventListener("pointercancel", endPointer);
  canvas.addEventListener("wheel", (e) => { e.preventDefault(); state.zoom = Math.max(0.4, Math.min(3, state.zoom + Math.sign(e.deltaY) * 0.1)); draw(); }, { passive: false });
  canvas.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") state.yaw -= 0.1; else if (e.key === "ArrowRight") state.yaw += 0.1;
    else if (e.key === "ArrowUp") state.pitch += 0.1; else if (e.key === "ArrowDown") state.pitch -= 0.1;
    else return; e.preventDefault(); draw();
  });

  const init = async () => {
    const res = await fetch("./demos/index.json");
    if (!res.ok) throw new Error("demo index fetch failed");
    const data = await res.json();
    state.demos = data.demos || [];
    const sel = $("demo-select");
    sel.innerHTML = "";
    for (const d of state.demos) {
      const o = document.createElement("option"); o.value = d.id; o.textContent = d.label; sel.appendChild(o);
    }
    if (state.demos.length) await loadDemo(state.demos[0]);
  };
  return { init, state, draw, goMode, handleFiles };
}
