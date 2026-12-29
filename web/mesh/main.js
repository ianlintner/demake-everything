import { createViewer } from "./viewer.js";

const viewer = createViewer();
window.__dmkMesh = {
  get state() {
    const s = viewer.state;
    return {
      loaded: s.loaded, sourceKind: s.sourceKind, demoId: s.demoId, mode: s.mode,
      rendererBackend: s.rendererBackend, crt: s.crt, jitter: s.jitter, affineUv: s.affineUv,
      yaw: s.yaw, pitch: s.pitch, zoom: s.zoom, tris: s.tris, verts: s.verts,
      texBytes: s.texBytes, maxTexBytes: s.maxTexBytes, usedColors: s.usedColors,
      ok: s.ok, frames: s.frames,
    };
  },
};
viewer.init().catch((err) => console.error(err));
