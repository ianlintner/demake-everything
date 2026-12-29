/* renderer.js — 320x240 retro renderer: WebGL2/WebGL1 (shared GLSL ES 1.00)
   plus a deterministic software2d fallback. PS1 jitter/affine, N64 3-point,
   Gouraud COLOR_0, RGB555 quantization in every backend. */
import { perspectiveMat4, orbitViewMat4, mulMat4, snapClipXY } from "./glb.js";

export const FRAME_W = 320, FRAME_H = 240;

const VERT = `
attribute vec3 a_pos; attribute vec3 a_nrm; attribute vec2 a_uv; attribute vec3 a_col;
uniform mat4 u_mvp; uniform float u_jitter; uniform float u_affine;
varying vec2 v_uv_persp; varying vec2 v_uv_aff; varying float v_w; varying vec3 v_col;
void main() {
  vec4 clip = u_mvp * vec4(a_pos, 1.0);
  if (u_jitter > 0.5) {
    vec2 ndc = clip.xy / clip.w;
    vec2 grid = vec2(160.0, 120.0);
    ndc = floor((ndc * 0.5 + 0.5) * grid + 0.5) / grid * 2.0 - 1.0;
    clip.xy = ndc * clip.w;
  }
  v_uv_persp = a_uv; v_uv_aff = a_uv * clip.w; v_w = clip.w; v_col = a_col;
  gl_Position = clip;
}`;

const FRAG = `
precision mediump float;
uniform sampler2D u_tex; uniform float u_affine; uniform float u_filter_mode; uniform float u_has_tex;
uniform vec2 u_tex_size;
varying vec2 v_uv_persp; varying vec2 v_uv_aff; varying float v_w; varying vec3 v_col;
vec3 sampleTex(vec2 uv) {
  if (u_filter_mode > 0.5 && u_has_tex > 0.5) {
    vec2 st = uv * u_tex_size - 0.5; vec2 base = floor(st); vec2 f = fract(st);
    vec2 p00 = (base + vec2(0.0, 0.0) + 0.5) / u_tex_size;
    vec2 p10 = (base + vec2(1.0, 0.0) + 0.5) / u_tex_size;
    vec2 p01 = (base + vec2(0.0, 1.0) + 0.5) / u_tex_size;
    vec2 p11 = (base + vec2(1.0, 1.0) + 0.5) / u_tex_size;
    vec3 c00 = texture2D(u_tex, p00).rgb; vec3 c10 = texture2D(u_tex, p10).rgb;
    vec3 c01 = texture2D(u_tex, p01).rgb; vec3 c11 = texture2D(u_tex, p11).rgb;
    if (f.x + f.y <= 1.0) return mix(mix(c00, c10, f.x), mix(c01, c00, f.x), f.y);
    return mix(mix(c11, c10, 1.0 - f.x), mix(c11, c01, 1.0 - f.y), f.x);
  }
  return texture2D(u_tex, uv).rgb;
}
void main() {
  vec2 uv = (u_affine > 0.5) ? (v_uv_aff / v_w) : v_uv_persp;
  vec3 rgb = (u_has_tex > 0.5) ? sampleTex(uv) : vec3(1.0);
  rgb *= v_col;
  rgb = floor(rgb * 31.0 + 0.5) / 31.0;
  gl_FragColor = vec4(rgb, 1.0);
}`;

function quant555(v) { return Math.floor(Math.max(0, Math.min(1, v)) * 31 + 0.5) / 31; }

function createGl(canvas, want) {
  const names = want === "webgl2" ? ["webgl2"] : want === "webgl" ? ["webgl", "experimental-webgl"] : [];
  for (const n of names) {
    const gl = canvas.getContext(n, { preserveDrawingBuffer: true, antialias: false });
    if (gl) return gl;
  }
  throw new Error(`could not create ${want} context`);
}
function compile(gl, type, src) {
  const sh = gl.createShader(type); gl.shaderSource(sh, src); gl.compileShader(sh);
  if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error("shader compile failed: " + gl.getShaderInfoLog(sh));
  return sh;
}
function makeProgram(gl) {
  const prog = gl.createProgram();
  gl.attachShader(prog, compile(gl, gl.VERTEX_SHADER, VERT));
  gl.attachShader(prog, compile(gl, gl.FRAGMENT_SHADER, FRAG));
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error("shader link failed: " + gl.getProgramInfoLog(prog));
  gl.useProgram(prog);
  const uni = (n) => gl.getUniformLocation(prog, n);
  return { prog, loc: {
    a_pos: gl.getAttribLocation(prog, "a_pos"), a_nrm: gl.getAttribLocation(prog, "a_nrm"),
    a_uv: gl.getAttribLocation(prog, "a_uv"), a_col: gl.getAttribLocation(prog, "a_col"),
    u_mvp: uni("u_mvp"), u_jitter: uni("u_jitter"), u_affine: uni("u_affine"),
    u_tex: uni("u_tex"), u_filter_mode: uni("u_filter_mode"), u_has_tex: uni("u_has_tex"), u_tex_size: uni("u_tex_size"),
  } };
}
function upload(gl, p, parsed) {
  const mk = (data, n, norm = false) => {
    const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(p.loc[n]); gl.vertexAttribPointer(p.loc[n], norm ? 4 : 3, norm ? gl.UNSIGNED_BYTE : gl.FLOAT, norm, 0, 0);
    return b;
  };
  // a_nrm is unused by the shader body but bound for contract completeness.
  const posBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
  gl.bufferData(gl.ARRAY_BUFFER, parsed.positions, gl.STATIC_DRAW);
  gl.enableVertexAttribArray(p.loc.a_pos); gl.vertexAttribPointer(p.loc.a_pos, 3, gl.FLOAT, false, 0, 0);
  const nrmBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, nrmBuf);
  gl.bufferData(gl.ARRAY_BUFFER, parsed.normals, gl.STATIC_DRAW);
  gl.enableVertexAttribArray(p.loc.a_nrm); gl.vertexAttribPointer(p.loc.a_nrm, 3, gl.FLOAT, false, 0, 0);
  const uvBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, uvBuf);
  gl.bufferData(gl.ARRAY_BUFFER, parsed.uvs, gl.STATIC_DRAW);
  gl.enableVertexAttribArray(p.loc.a_uv); gl.vertexAttribPointer(p.loc.a_uv, 2, gl.FLOAT, false, 0, 0);
  const colData = new Uint8Array(parsed.vertCount * 4);
  for (let i = 0; i < parsed.vertCount; i++) {
    if (parsed.colors) colData.set(parsed.colors.subarray(i * 3, i * 3 + 3), i * 4);
    else colData.set([255, 255, 255], i * 4);
    colData[i * 4 + 3] = 255;
  }
  const colBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, colBuf);
  gl.bufferData(gl.ARRAY_BUFFER, colData, gl.STATIC_DRAW);
  gl.enableVertexAttribArray(p.loc.a_col); gl.vertexAttribPointer(p.loc.a_col, 4, gl.UNSIGNED_BYTE, true, 0, 0);
  let idx = parsed.indices;
  if (gl instanceof WebGLRenderingContext && !(gl instanceof WebGL2RenderingContext)) {
    if (idx instanceof Uint32Array) {
      if (!gl.getExtension("OES_element_index_uint")) {
        if (idx.some((v) => v > 65535)) throw new Error("WebGL1: index > 65535 without OES_element_index_uint");
        idx = Uint16Array.from(idx);
      }
    }
  }
  const idxBuf = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, idxBuf);
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.STATIC_DRAW);
  return { idxCount: idx.length, idxType: idx instanceof Uint32Array ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT };
}

function makeWebGL(canvas, want) {
  const gl = createGl(canvas, want);
  const backend = gl instanceof WebGL2RenderingContext ? "webgl2" : "webgl";
  if (want === "webgl2" && backend !== "webgl2") throw new Error("requested webgl2 but got " + backend);
  if (want === "webgl" && backend !== "webgl") throw new Error("requested webgl but got " + backend);
  const p = makeProgram(gl);
  gl.clearColor(0.05, 0.05, 0.1, 1); gl.enable(gl.DEPTH_TEST);
  gl.uniform1i(p.loc.u_tex, 0); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
  let mesh = null, texW = 0, texH = 0, frames = 0;
  return {
    backend,
    get frames() { return frames; },
    setScene(parsed, image) {
      const u = upload(gl, p, parsed); mesh = u;
      if (image) {
        texW = image.naturalWidth || image.width; texH = image.naturalHeight || image.height;
        const tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.REPEAT);
      } else { texW = 0; texH = 0; }
      gl.useProgram(p.prog);
    },
    draw(s) {
      if (!mesh) return;
      const proj = perspectiveMat4(Math.PI / 4, FRAME_W / FRAME_H, 0.1, 100);
      const dist = Math.max(2.5, s.zoom * 3.2);
      const view = orbitViewMat4(s.yaw, s.pitch, dist, s.target || [0, 0, 0]);
      gl.viewport(0, 0, FRAME_W, FRAME_H);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.useProgram(p.prog);
      gl.uniformMatrix4fv(p.loc.u_mvp, false, mulMat4(proj, view));
      gl.uniform1f(p.loc.u_jitter, s.jitter ? 1 : 0);
      gl.uniform1f(p.loc.u_affine, s.affineUv ? 1 : 0);
      gl.uniform1f(p.loc.u_filter_mode, s.filterMode === "n64_3point" ? 1 : 0);
      gl.uniform1f(p.loc.u_has_tex, texW ? 1 : 0);
      gl.uniform2f(p.loc.u_tex_size, texW || 1, texH || 1);
      gl.drawElements(gl.TRIANGLES, mesh.idxCount, mesh.idxType, 0);
      frames++;
    },
  };
}

function sampleSoft(pix, w, h, u, v, mode) {
  const px = ((u - Math.floor(u)) * w), py = ((v - Math.floor(v)) * h);
  if (mode !== "n64_3point") {
    const x = Math.min(w - 1, Math.max(0, Math.floor(px))), y = Math.min(h - 1, Math.max(0, Math.floor(py)));
    const o = (y * w + x) * 4; return [pix[o] / 255, pix[o + 1] / 255, pix[o + 2] / 255];
  }
  const st = [px - 0.5, py - 0.5]; const base = [Math.floor(st[0]), Math.floor(st[1])];
  const f = [st[0] - base[0], st[1] - base[1]];
  const at = (dx, dy) => {
    const x = ((base[0] + dx) % w + w) % w, y = ((base[1] + dy) % h + h) % h, o = (y * w + x) * 4;
    return [pix[o] / 255, pix[o + 1] / 255, pix[o + 2] / 255];
  };
  const mix = (a, b, t) => a.map((v, i) => v + (b[i] - v) * t);
  if (f[0] + f[1] <= 1) return mix(mix(at(0, 0), at(1, 0), f[0]), mix(at(0, 1), at(0, 0), f[0]), f[1]);
  return mix(mix(at(1, 1), at(1, 0), 1 - f[0]), mix(at(1, 1), at(0, 1), 1 - f[1]), f[0]);
}

function makeSoftware(canvas) {
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("software2d: 2d context unavailable");
  let parsed = null, pixels = null, texW = 0, texH = 0, frames = 0;
  return {
    backend: "software2d",
    get frames() { return frames; },
    setScene(p, image, px) {
      parsed = p;
      if (px) { pixels = px; texW = px.width; texH = px.height; }
      else { pixels = null; texW = 0; texH = 0; }
      void image;
    },
    draw(s) {
      if (!parsed) return;
      const img = ctx.createImageData(FRAME_W, FRAME_H);
      const d = img.data; d.fill(13);
      const zb = new Float32Array(FRAME_W * FRAME_H).fill(Infinity);
      const proj = perspectiveMat4(Math.PI / 4, FRAME_W / FRAME_H, 0.1, 100);
      const dist = Math.max(2.5, s.zoom * 3.2);
      const view = orbitViewMat4(s.yaw, s.pitch, dist, s.target || [0, 0, 0]);
      const mvp = mulMat4(proj, view);
      const tp = (x, y, z) => {
        const w = mvp[3] * x + mvp[7] * y + mvp[11] * z + mvp[15];
        let cx = mvp[0] * x + mvp[4] * y + mvp[8] * z + mvp[12];
        let cy = mvp[1] * x + mvp[5] * y + mvp[9] * z + mvp[13];
        if (s.jitter && w !== 0) [cx, cy] = snapClipXY(cx, cy, w, 160, 120);
        return [(cx / w * 0.5 + 0.5) * FRAME_W, (cy / w * 0.5 + 0.5) * FRAME_H, w];
      };
      const P = parsed.positions, U = parsed.uvs, C = parsed.colors;
      for (let t = 0; t < parsed.indices.length; t += 3) {
        const tri = [0, 1, 2].map((k) => {
          const vi = parsed.indices[t + k];
          const pr = tp(P[vi * 3], P[vi * 3 + 1], P[vi * 3 + 2]);
          return { x: pr[0], y: FRAME_H - pr[1], z: pr[2],
            uv: [U[vi * 2], U[vi * 2 + 1]], col: C ? [C[vi * 3] / 255, C[vi * 3 + 1] / 255, C[vi * 3 + 2] / 255] : [1, 1, 1] };
        });
        const area = (tri[1].x - tri[0].x) * (tri[2].y - tri[0].y) - (tri[1].y - tri[0].y) * (tri[2].x - tri[0].x);
        if (Math.abs(area) < 1e-9) continue;
        const minX = Math.max(0, Math.floor(Math.min(...tri.map((v) => v.x)))),
          maxX = Math.min(FRAME_W - 1, Math.ceil(Math.max(...tri.map((v) => v.x)))),
          minY = Math.max(0, Math.floor(Math.min(...tri.map((v) => v.y)))),
          maxY = Math.min(FRAME_H - 1, Math.ceil(Math.max(...tri.map((v) => v.y))));
        for (let py = minY; py <= maxY; py++) for (let px = minX; px <= maxX; px++) {
          const w0 = ((tri[1].x - px) * (tri[2].y - py) - (tri[1].y - py) * (tri[2].x - px)) / area;
          const w1 = ((tri[2].x - px) * (tri[0].y - py) - (tri[2].y - py) * (tri[0].x - px)) / area;
          const w2 = 1 - w0 - w1;
          if (w0 < 0 || w1 < 0 || w2 < 0) continue;
          const ws = [w0, w1, w2];
          const invZ = ws.reduce((a, w, i) => a + w / tri[i].z, 0);
          const z = 1 / invZ;
          if (z >= zb[py * FRAME_W + px]) continue;
          zb[py * FRAME_W + px] = z;
          const col = [0, 1, 2].map((c) => ws.reduce((a, w, i) => a + w * tri[i].col[c], 0));
          let uv;
          if (s.affineUv) uv = [0, 1, 2].map((k) => ws[k]).reduce((a, w, i) => [a[0] + w * tri[i].uv[0], a[1] + w * tri[i].uv[1]], [0, 0]);
          else uv = [0, 1, 2].map((k) => ws[k] / tri[k].z).reduce((a, v, i) => [a[0] + v * tri[i].uv[0], a[1] + v * tri[i].uv[1]], [0, 0]);
          if (!s.affineUv && invZ) uv = [uv[0] * invZ, uv[1] * invZ];
          let rgb = pixels ? sampleSoft(pixels.data, texW, texH, uv[0], uv[1], s.filterMode) : [1, 1, 1];
          const o = (py * FRAME_W + px) * 4;
          d[o] = Math.round(quant555(rgb[0] * col[0]) * 255);
          d[o + 1] = Math.round(quant555(rgb[1] * col[1]) * 255);
          d[o + 2] = Math.round(quant555(rgb[2] * col[2]) * 255);
          d[o + 3] = 255;
        }
      }
      ctx.putImageData(img, 0, 0);
      frames++;
    },
  };
}

export function createRenderer(canvas, { preferredBackend = "auto" } = {}) {
  canvas.width = FRAME_W; canvas.height = FRAME_H;
  if (preferredBackend === "webgl2") return makeWebGL(canvas, "webgl2");
  if (preferredBackend === "webgl") return makeWebGL(canvas, "webgl");
  if (preferredBackend === "software2d") return makeSoftware(canvas);
  if (preferredBackend === "auto") {
    for (const b of ["webgl2", "webgl", "software2d"]) {
      try { return b === "software2d" ? makeSoftware(canvas) : makeWebGL(canvas, b); } catch { /* next */ }
    }
  }
  throw new Error(`unknown preferredBackend ${preferredBackend}`);
}
