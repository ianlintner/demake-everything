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

  const draw = () => {
    if (current) {
      renderer.draw({ yaw: state.yaw, pitch: state.pitch, zoom: state.zoom,
        jitter: state.jitter, affineUv: state.affineUv, filterMode: state.filterMode,
        target: current.parsed.bounds.center });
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
  const updateBudget = (report, parsed) => {
    const r = report || {};
    state.tris = r.tris ?? parsed?.triCount ?? 0;
    state.verts = r.verts ?? parsed?.vertCount ?? 0;
    state.texWidth = r.tex_width ?? 0; state.texHeight = r.tex_height ?? 0;
    state.texBytes = r.tex_bytes ?? 0; state.maxTexBytes = r.max_tex_bytes ?? 0;
    state.usedColors = r.used_colors ?? 0; state.maxColors = r.max_colors ?? 0;
    state.maxTris = r.max_tris ?? 0;
    state.filterMode = r.filter_mode ?? state.filterMode;
    state.ok = r.ok !== false && (state.maxTris ? state.tris <= state.maxTris : true)
      && (state.maxTexBytes ? state.texBytes <= state.maxTexBytes : true)
      && (state.maxColors ? state.usedColors <= state.maxColors : true);
    const p = $("budget-panel");
    if (p) p.innerHTML = [
      `<span>${state.tris} / ${state.maxTris} tris</span>`,
      `<span>${state.texWidth} x ${state.texHeight} tex</span>`,
      `<span>${state.texBytes} / ${state.maxTexBytes} tex bytes</span>`,
      `<span>${state.usedColors} / ${state.maxColors} colors</span>`,
      `<span>filter: ${state.filterMode}</span>`,
      `<span>affine_uv: ${state.affineUv}</span>`,
      `<strong class="${state.ok ? "pass" : "fail"}">${state.ok ? "PASS" : "FAIL"}</strong>`,
    ].join(" ");
  };
  const decodePng = async (bytes) => {
    const url = URL.createObjectURL(new Blob([bytes], { type: "image/png" }));
    const img = new Image(); img.src = url;
    await img.decode();
    const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
    const ctx = c.getContext("2d"); ctx.drawImage(img, 0, 0);
    const pixels = ctx.getImageData(0, 0, c.width, c.height);
    return { image: img, pixels, url };
  };
  const loadParsed = async (parsed) => {
    let image = null, pixels = null;
    if (parsed.pngBytes) { const d = await decodePng(parsed.pngBytes); image = d.image; pixels = d.pixels; }
    renderer.setScene(parsed, image, pixels);
    current = { parsed, image, pixels };
    draw();
  };
  const loadDemo = async (demo) => {
    const glbRes = await fetch(`./demos/${demo.glb}`); if (!glbRes.ok) throw new Error("glb fetch failed");
    const parsed = parseGlb(await glbRes.arrayBuffer());
    const repRes = await fetch(`./demos/${demo.report}`);
    const report = repRes.ok ? await repRes.json() : null;
    state.sourceKind = "demo"; state.demoId = demo.id; state.meshKey = demo.meshKey; state.mode = demo.preset;
    state.loaded = true;
    await loadParsed(parsed);
    updateBudget(report, parsed);
    applyPreset(demo.preset);
    // Re-apply budget filter display after preset override is fine; keep report filter.
    if (report?.filter_mode) state.filterMode = report.filter_mode;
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
    const list = [...files];
    let parsed = null, report = null, pngBytes = null;
    for (const f of list) {
      const name = f.name.toLowerCase();
      if (name.endsWith(".glb")) parsed = parseGlb(await f.arrayBuffer());
      else if (name.endsWith(".json")) { try { report = await f.json(); } catch { report = null; } }
      else if (name.endsWith(".png")) pngBytes = new Uint8Array(await f.arrayBuffer());
    }
    if (!parsed) return;
    state.sourceKind = "upload"; state.demoId = "upload"; state.meshKey = null; state._uploadReport = report;
    let mode = report?.preset || parsed.extras?.preset || "ps1";
    if (mode === "dkc" && !pngBytes) mode = "ps1";
    state.mode = mode;
    state.loaded = true;
    await loadParsed(parsed);
    if (pngBytes) {
      const d = await decodePng(pngBytes); state.uploadPngUrl = d.url;
    }
    updateBudget(report, parsed);
    if (mode === "dkc" && pngBytes && state.uploadPngUrl) {
      $("mesh-canvas").style.display = "none";
      const img = $("dkc-sheet-img"); img.style.display = ""; img.src = state.uploadPngUrl;
      $("dkc-empty-note").style.display = "none";
    } else showCanvas();
    applyPreset(mode);
    if (report?.filter_mode) state.filterMode = report.filter_mode;
    draw();
  };

  // Wiring
  $("demo-select").addEventListener("change", (e) => { selectDemo(e.target.value).catch(console.error); });
  for (const m of ["ps1", "n64", "dkc"]) $("mode-" + m).addEventListener("click", () => goMode(m).catch(console.error));
  $("toggle-crt").addEventListener("click", () => {
    state.crt = !state.crt; $("stage-wrap").classList.toggle("crt-on", state.crt);
    $("toggle-crt").setAttribute("aria-pressed", String(state.crt));
  });
  $("toggle-jitter").addEventListener("click", () => { state.jitter = !state.jitter; draw(); });
  $("toggle-affine").addEventListener("click", () => { state.affineUv = !state.affineUv; draw(); });
  $("btn-reset-cam").addEventListener("click", () => { state.yaw = 0.6; state.pitch = 0.35; state.zoom = 1; draw(); });
  $("mesh-upload").addEventListener("change", (e) => { handleFiles(e.target.files).catch(console.error); e.target.value = ""; });
  const wrap = $("stage-wrap");
  wrap.addEventListener("dragover", (e) => e.preventDefault());
  wrap.addEventListener("drop", (e) => { e.preventDefault(); if (e.dataTransfer?.files.length) handleFiles(e.dataTransfer.files).catch(console.error); });

  const canvas = $("mesh-canvas");
  canvas.tabIndex = 0;
  let dragging = false, lastX = 0, lastY = 0, pinchDist = 0;
  canvas.addEventListener("pointerdown", (e) => { dragging = true; lastX = e.clientX; lastY = e.clientY; canvas.setPointerCapture(e.pointerId); });
  canvas.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    state.yaw += (e.clientX - lastX) * 0.01; state.pitch = Math.max(-1.4, Math.min(1.4, state.pitch + (e.clientY - lastY) * 0.01));
    lastX = e.clientX; lastY = e.clientY; draw();
  });
  canvas.addEventListener("pointerup", () => { dragging = false; });
  canvas.addEventListener("pointercancel", () => { dragging = false; });
  canvas.addEventListener("wheel", (e) => { e.preventDefault(); state.zoom = Math.max(0.4, Math.min(3, state.zoom + Math.sign(e.deltaY) * 0.1)); draw(); }, { passive: false });
  canvas.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") state.yaw -= 0.1; else if (e.key === "ArrowRight") state.yaw += 0.1;
    else if (e.key === "ArrowUp") state.pitch += 0.1; else if (e.key === "ArrowDown") state.pitch -= 0.1;
    else return; e.preventDefault(); draw();
  });
  canvas.addEventListener("touchmove", (e) => {
    if (e.touches.length === 2) {
      const d = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY);
      if (pinchDist) state.zoom = Math.max(0.4, Math.min(3, state.zoom * pinchDist / Math.max(1, d)));
      pinchDist = d; draw();
    }
  }, { passive: true });
  canvas.addEventListener("touchend", () => { pinchDist = 0; });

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
