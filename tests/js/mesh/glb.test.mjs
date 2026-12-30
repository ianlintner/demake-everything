import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parseGlb, perspectiveMat4, orbitViewMat4, mulMat4, snapClipXY } from "../../../web/mesh/glb.js";
import { sampleSoft, quant555 } from "../../../web/mesh/renderer.js";

const glbPath = process.env.DMK_TEST_GLB;
test("parses a real baked GLB", { skip: !glbPath }, () => {
  const bytes = readFileSync(glbPath);
  const buf = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
  const m = parseGlb(buf);
  assert.equal(m.extras.affine_uv, true);
  assert.equal(m.extras.preset, "ps1");
  assert.ok(m.triCount > 0 && m.vertCount > 0);
  assert.ok(m.indices instanceof Uint16Array || m.indices instanceof Uint32Array);
  assert.ok(m.pngBytes);
  assert.ok(m.bounds.radius > 0);
});

function buildGlb({ indicesType = 5123, indices = [0, 1, 2], extraPrimitive = false } = {}) {
  const positions = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]);
  const normals = new Float32Array([0, 0, 1, 0, 0, 1, 0, 0, 1]);
  const uvs = new Float32Array([0, 0, 1, 0, 0, 1]);
  const enc = (arr) => new Uint8Array(arr.buffer, arr.byteOffset, arr.byteLength);
  const idxArr = indicesType === 5125 ? new Uint32Array(indices) : new Uint16Array(indices);
  const bin = new Uint8Array(4 + positions.byteLength + normals.byteLength + uvs.byteLength + idxArr.byteLength);
  let off = 4; bin.set(enc(positions), off); off += positions.byteLength;
  bin.set(enc(normals), off); off += normals.byteLength;
  bin.set(enc(uvs), off); off += uvs.byteLength;
  bin.set(new Uint8Array(idxArr.buffer, idxArr.byteOffset, idxArr.byteLength), off);
  const views = [{ buffer: 0, byteOffset: 4, byteLength: positions.byteLength },
    { buffer: 0, byteOffset: 4 + positions.byteLength, byteLength: normals.byteLength },
    { buffer: 0, byteOffset: 4 + positions.byteLength + normals.byteLength, byteLength: uvs.byteLength },
    { buffer: 0, byteOffset: 4 + positions.byteLength + normals.byteLength + uvs.byteLength, byteLength: idxArr.byteLength }];
  const accessors = [
    { bufferView: 0, count: 3, componentType: 5126, type: "VEC3" },
    { bufferView: 1, count: 3, componentType: 5126, type: "VEC3" },
    { bufferView: 2, count: 3, componentType: 5126, type: "VEC2" },
    { bufferView: 3, count: indices.length, componentType: indicesType, type: "SCALAR" }];
  const prim = { attributes: { POSITION: 0, NORMAL: 1, TEXCOORD_0: 2 }, indices: 3 };
  const doc = { asset: { version: "2.0" }, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0 }],
    meshes: [{ name: "tri", primitives: extraPrimitive ? [prim, prim] : [prim], extras: { dmk_mesh: { preset: "ps1", affine_uv: true } } }],
    bufferViews: views, accessors, buffers: [{ byteLength: bin.byteLength }] };
  let text = JSON.stringify(doc); text += " ".repeat((4 - (text.length % 4)) % 4);
  const te = new TextEncoder().encode(text);
  const total = 12 + 8 + te.length + 8 + bin.byteLength;
  const out = new ArrayBuffer(total); const dv = new DataView(out);
  dv.setUint32(0, 0x46546c67, true); dv.setUint32(4, 2, true); dv.setUint32(8, total, true);
  dv.setUint32(12, te.length, true); dv.setUint32(16, 0x4e4f534a, true);
  new Uint8Array(out, 20).set(te);
  const bo = 20 + te.length;
  dv.setUint32(bo, bin.byteLength, true); dv.setUint32(bo + 4, 0x004e4942, true);
  new Uint8Array(out, bo + 8).set(bin);
  return out;
}

test("parses UNSIGNED_INT indices", () => {
  const m = parseGlb(buildGlb({ indicesType: 5125 }));
  assert.ok(m.indices instanceof Uint32Array);
  assert.deepEqual([...m.indices], [0, 1, 2]);
  assert.equal(m.extras.affine_uv, true);
});
test("parses UNSIGNED_SHORT indices", () => {
  const m = parseGlb(buildGlb());
  assert.ok(m.indices instanceof Uint16Array);
});
test("rejects multi-primitive GLB", () => {
  assert.throws(() => parseGlb(buildGlb({ extraPrimitive: true })), /primitive/);
});
test("rejects bad magic", () => {
  const b = buildGlb(); new DataView(b).setUint32(0, 0, true);
  assert.throws(() => parseGlb(b), /magic/);
});
test("math helpers", () => {
  const p = perspectiveMat4(Math.PI / 2, 1, 1, 10);
  assert.ok(Math.abs(p[0] - 1) < 1e-9 && p[11] === -1);
  const v = orbitViewMat4(0, 0, 2, [0, 0, 0]);
  assert.ok(Math.abs(v[14] + 2) < 1e-9);
  const id = mulMat4(p, new Float64Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]));
  assert.deepEqual([...id], [...p]);
  const [x, y] = snapClipXY(0.5, 0.5, 2, 160, 120);
  assert.ok(x > 0 && y > 0);
});
test("N64 3-point filter, top-left orientation, tint before RGB555 quantize", () => {
  // 2x2 top-left tile: row0 red, green; row1 blue, white.
  const pix = new Uint8ClampedArray([255,0,0,255, 0,255,0,255, 0,0,255,255, 255,255,255,255]);
  const q = (rgb) => rgb.map((v) => Math.round(quant555(v) * 255));
  // f=(3/8,5/8), first triangle: (1-x-y, x, y) = (0, .375, .625)
  assert.deepEqual(q(sampleSoft(pix, 2, 2, 0.4375, 0.5625, "n64_3point")), [0, 99, 156]);
  // nearest at same UV selects row1/col0 = blue (top-left origin, no flip)
  assert.deepEqual(q(sampleSoft(pix, 2, 2, 0.4375, 0.5625, "nearest")), [0, 0, 255]);
  // reversed f=(5/8,3/8): (0, .625, .375)
  assert.deepEqual(q(sampleSoft(pix, 2, 2, 0.5625, 0.4375, "n64_3point")), [0, 156, 99]);
  // second triangle f=(3/4,3/4): c11*(1/2)+c10*(1/4)+c01*(1/4)
  assert.deepEqual(q(sampleSoft(pix, 2, 2, 0.625, 0.625, "n64_3point")), [132, 189, 189]);
  // tint applied before quantization: white vertex vs half tint
  const half = sampleSoft(pix, 2, 2, 0.4375, 0.5625, "n64_3point").map((v) => v * 0.5);
  assert.deepEqual(q(half), [0, 49, 82]);
});
