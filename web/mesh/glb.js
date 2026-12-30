/* glb.js — DOM-free glTF 2.0 binary (.glb) parser + retro math helpers.
   Mirrors the Python dmk.mesh.io.read_glb subset: one mesh, one primitive,
   at most one mesh node, POSITION/NORMAL/TEXCOORD_0/COLOR_0, embedded PNG. */
const COMP = { 5121: Uint8Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array };
const COMP_SIZE = { 5121: 1, 5123: 2, 5125: 4, 5126: 4 };
const TYPE_COUNT = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };

function fail(msg) { throw new Error(`glb: ${msg}`); }

function mulMat4(a, b) {
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
    let s = 0;
    for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k];
    out[c * 4 + r] = s;
  }
  return out;
}

function perspectiveMat4(fovRad, aspect, near, far) {
  const f = 1 / Math.tan(fovRad / 2);
  const out = new Float32Array(16);
  out[0] = f / aspect; out[5] = f;
  out[10] = (far + near) / (near - far); out[11] = -1;
  out[14] = (2 * far * near) / (near - far);
  return out;
}

function orbitViewMat4(yaw, pitch, dist, target) {
  const cp = Math.cos(pitch);
  const eye = [target[0] + dist * cp * Math.sin(yaw), target[1] + dist * Math.sin(pitch), target[2] + dist * cp * Math.cos(yaw)];
  // Look-at with up +Y.
  let zx = eye[0] - target[0], zy = eye[1] - target[1], zz = eye[2] - target[2];
  const zl = Math.hypot(zx, zy, zz) || 1; zx /= zl; zy /= zl; zz /= zl;
  let xx = zz, xy = 0, xz = -zx; // cross(up, z) with up=(0,1,0) -> (zz,0,-zx)
  const xl = Math.hypot(xx, xy, xz) || 1; xx /= xl; xy /= xl; xz /= xl;
  const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
  return new Float32Array([
    xx, yx, zx, 0,
    xy, yy, zy, 0,
    xz, yz, zz, 0,
    -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
    -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
    -(zx * eye[0] + zy * eye[1] + zz * eye[2]), 1,
  ]);
}

function snapClipXY(x, y, w, gridW, gridH) {
  const ndc = [x / w, y / w];
  const grid = [gridW, gridH];
  for (let i = 0; i < 2; i++) ndc[i] = Math.floor((ndc[i] * 0.5 + 0.5) * grid[i] + 0.5) / grid[i] * 2.0 - 1.0;
  return [ndc[0] * w, ndc[1] * w, w];
}

function parseGlb(arrayBuffer) {
  if (!(arrayBuffer instanceof ArrayBuffer)) fail("expected ArrayBuffer");
  const dv = new DataView(arrayBuffer);
  if (arrayBuffer.byteLength < 20) fail("file too small");
  const magic = String.fromCharCode(dv.getUint32(0, true) & 0xff, (dv.getUint32(0, true) >> 8) & 0xff,
    (dv.getUint32(0, true) >> 16) & 0xff, (dv.getUint32(0, true) >> 24) & 0xff);
  if (magic !== "glTF") fail("bad magic, not a glTF file");
  if (dv.getUint32(4, true) !== 2) fail("unsupported glTF version");
  const total = dv.getUint32(8, true);
  if (total !== arrayBuffer.byteLength) fail("length mismatch");
  let jsonText = null; let binOffset = null; let binLen = 0;
  let off = 12;
  while (off + 8 <= arrayBuffer.byteLength) {
    const len = dv.getUint32(off, true);
    const type = String.fromCharCode(dv.getUint32(off + 4, true) & 0xff, (dv.getUint32(off + 4, true) >> 8) & 0xff,
      (dv.getUint32(off + 4, true) >> 16) & 0xff, (dv.getUint32(off + 4, true) >> 24) & 0xff);
    const start = off + 8;
    if (start + len > arrayBuffer.byteLength) fail("truncated chunk");
    if (type === "JSON") jsonText = new TextDecoder().decode(new Uint8Array(arrayBuffer, start, len));
    else if (type === "BIN\0") { binOffset = start; binLen = len; }
    off = start + len;
  }
  if (jsonText === null) fail("missing JSON chunk");
  const gltf = JSON.parse(jsonText);
  if (binOffset === null) fail("missing BIN chunk");
  const bufferBytes = new Uint8Array(arrayBuffer, binOffset, binLen);
  if (!Array.isArray(gltf.meshes) || gltf.meshes.length !== 1) fail("expected exactly one mesh");
  const mesh = gltf.meshes[0];
  if (!Array.isArray(mesh.primitives) || mesh.primitives.length !== 1) fail("expected exactly one primitive");
  const prim = mesh.primitives[0];
  if (prim.mode !== undefined && prim.mode !== 4) fail("expected TRIANGLES primitive mode");
  const nodes = Array.isArray(gltf.nodes) ? gltf.nodes : [];
  const meshNodes = nodes.filter((n) => n && typeof n.mesh === "number");
  if (meshNodes.length > 1) fail("expected at most one mesh node");
  if (meshNodes.length === 1 && meshNodes[0].mesh !== 0) fail("mesh node does not reference mesh 0");

  const readAccessor = (idx, { wantType = null, wantComps = null, scalar = false } = {}) => {
    const acc = gltf.accessors?.[idx];
    if (!acc || !Number.isInteger(acc.count) || acc.count < 1) fail(`missing/invalid accessor ${idx}`);
    const Ctor = COMP[acc.componentType];
    if (!Ctor) fail(`unsupported componentType ${acc.componentType}`);
    const n = TYPE_COUNT[acc.type];
    if (!n) fail(`unsupported accessor type ${acc.type}`);
    if (wantType && acc.type !== wantType) fail(`expected ${wantType}, got ${acc.type}`);
    if (scalar && acc.type !== "SCALAR") fail("expected SCALAR accessor");
    const view = gltf.bufferViews?.[acc.bufferView];
    if (!view) fail(`missing bufferView for accessor ${idx}`);
    const stride = view.byteStride || n * COMP_SIZE[acc.componentType];
    if (stride < n * COMP_SIZE[acc.componentType]) fail("invalid byteStride");
    if (!Number.isInteger(view.byteLength) || view.byteLength < 0 || (view.byteOffset || 0) + view.byteLength > bufferBytes.length) fail("bufferView out of bounds");
    const base = (view.byteOffset || 0) + (acc.byteOffset || 0);
    if (base + (acc.count - 1) * stride + n * COMP_SIZE[acc.componentType] > (view.byteOffset || 0) + view.byteLength) fail("accessor out of bufferView bounds");
    const out = new Array(acc.count);
    for (let i = 0; i < acc.count; i++) {
      const at = base + i * stride;
      const vals = [];
      for (let j = 0; j < n; j++) {
        let v;
        if (acc.componentType === 5126) v = new DataView(bufferBytes.buffer, bufferBytes.byteOffset + at + j * 4, 4).getFloat32(0, true);
        else if (acc.componentType === 5125) v = new DataView(bufferBytes.buffer, bufferBytes.byteOffset + at + j * 4, 4).getUint32(0, true);
        else if (acc.componentType === 5123) v = new DataView(bufferBytes.buffer, bufferBytes.byteOffset + at + j * 2, 2).getUint16(0, true);
        else v = bufferBytes[at + j];
        if (acc.componentType === 5126 && !Number.isFinite(v)) fail("non-finite float value");
        if (acc.normalized && acc.componentType !== 5126) {
          const max = acc.componentType === 5121 ? 255 : acc.componentType === 5123 ? 65535 : 4294967295;
          v = v / max;
        }
        vals.push(v);
      }
      out[i] = n === 1 ? vals[0] : vals;
    }
    return { values: out, count: acc.count, type: acc.type, componentType: acc.componentType };
  };

  const attrs = prim.attributes || {};
  const pos = readAccessor(attrs.POSITION, { wantType: "VEC3" });
  const nrm = attrs.NORMAL !== undefined ? readAccessor(attrs.NORMAL, { wantType: "VEC3" }) : null;
  const uv = attrs.TEXCOORD_0 !== undefined ? readAccessor(attrs.TEXCOORD_0, { wantType: "VEC2" }) : null;
  const col = attrs.COLOR_0 !== undefined ? readAccessor(attrs.COLOR_0, {}) : null;
  const idx = prim.indices !== undefined ? readAccessor(prim.indices, { scalar: true }) : null;
  if (!idx) fail("primitive has no indices");

  const vertCount = pos.count;
  const positions = new Float32Array(vertCount * 3);
  for (let i = 0; i < vertCount; i++) positions.set(pos.values[i], i * 3);
  const normals = new Float32Array(vertCount * 3);
  for (let i = 0; i < vertCount; i++) {
    if (nrm) normals.set(nrm.values[i], i * 3);
    else normals.set([0, 1, 0], i * 3);
  }
  const uvs = new Float32Array(vertCount * 2);
  if (uv) for (let i = 0; i < vertCount; i++) uvs.set(uv.values[i], i * 2);
  let colors = null;
  if (col) {
    colors = new Uint8Array(vertCount * 3);
    for (let i = 0; i < vertCount; i++) {
      const v = col.values[i];
      for (let c = 0; c < 3; c++) colors[i * 3 + c] = Math.max(0, Math.min(255, Math.round((v[c] ?? 1) * 255)));
    }
  }
  const idxCtor = idx.componentType === 5125 ? Uint32Array : Uint16Array;
  if (![5121, 5123, 5125].includes(idx.componentType)) fail("unsupported index componentType");
  const indices = new idxCtor(idx.count);
  indices.set(idx.values);
  if (indices.length % 3 !== 0) fail("index count is not a multiple of 3");
  if (indices.some((v) => v >= vertCount)) fail("index out of range");

  let pngBytes = null;
  if (Array.isArray(gltf.images) && gltf.images[0] && typeof gltf.images[0].bufferView === "number") {
    const view = gltf.bufferViews[gltf.images[0].bufferView];
    if (!view || !Number.isInteger(view.byteLength) || (view.byteOffset || 0) + view.byteLength > bufferBytes.length) fail("image bufferView out of bounds");
    pngBytes = bufferBytes.slice(view.byteOffset || 0, (view.byteOffset || 0) + view.byteLength);
  }

  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < vertCount; i++) for (let c = 0; c < 3; c++) {
    min[c] = Math.min(min[c], positions[i * 3 + c]); max[c] = Math.max(max[c], positions[i * 3 + c]);
  }
  if (vertCount === 0) { min.fill(0); max.fill(0); }
  const center = min.map((v, i) => (v + max[i]) / 2);
  let radius = 0;
  for (let i = 0; i < vertCount; i++) radius = Math.max(radius, Math.hypot(positions[i * 3] - center[0], positions[i * 3 + 1] - center[1], positions[i * 3 + 2] - center[2]));
  const extras = gltf.meshes[0]?.extras?.dmk_mesh ?? {};
  return {
    name: typeof mesh.name === "string" ? mesh.name : "mesh",
    positions, normals, uvs, colors, indices,
    triCount: indices.length / 3, vertCount, pngBytes,
    bounds: { min, max, center, radius }, extras,
  };
}

export { parseGlb, perspectiveMat4, orbitViewMat4, mulMat4, snapClipXY };
