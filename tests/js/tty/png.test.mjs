// PNG writer (D8): signature, IHDR, CRCs, and a lossless round trip of the pixels.
import test from 'node:test';
import assert from 'node:assert/strict';
import { inflateSync, crc32 as nodeCrc32 } from 'node:zlib';
import { encodePng, crc32, adler32, rgbaToRgb } from '../../../web/tty/png.js';

function chunks(png) {
  const out = [];
  const view = new DataView(png.buffer, png.byteOffset, png.byteLength);
  let at = 8;
  while (at < png.length) {
    const length = view.getUint32(at);
    const type = String.fromCharCode(...png.slice(at + 4, at + 8));
    const data = png.slice(at + 8, at + 8 + length);
    const crc = view.getUint32(at + 8 + length);
    out.push({ type, data, crc, covered: png.slice(at + 4, at + 8 + length) });
    at += 12 + length;
  }
  return out;
}

const pixels = (w, h) => {
  const rgb = new Uint8Array(w * h * 3);
  for (let i = 0; i < rgb.length; i += 1) rgb[i] = (i * 37 + (i >> 3)) & 0xff;
  return rgb;
};

test('crc32 and adler32 match the reference values', () => {
  const data = new TextEncoder().encode('123456789');
  assert.equal(crc32(data), 0xcbf43926);
  assert.equal(crc32(data), nodeCrc32(data));
  assert.equal(adler32(data), 0x091e01de);
});

test('the file starts with the PNG signature', () => {
  const png = encodePng({ width: 3, height: 2, rgb: pixels(3, 2) });
  assert.deepEqual([...png.slice(0, 8)], [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
});

test('IHDR carries the size, 8-bit RGB, no interlace', () => {
  const png = encodePng({ width: 760, height: 300, rgb: pixels(760, 300) });
  const [ihdr] = chunks(png);
  assert.equal(ihdr.type, 'IHDR');
  assert.equal(ihdr.data.length, 13);
  const v = new DataView(ihdr.data.buffer, ihdr.data.byteOffset, 13);
  assert.equal(v.getUint32(0), 760);
  assert.equal(v.getUint32(4), 300);
  assert.deepEqual([...ihdr.data.slice(8)], [8, 2, 0, 0, 0]);
});

test('chunks run IHDR, IDAT, IEND and every CRC is right', () => {
  const png = encodePng({ width: 5, height: 4, rgb: pixels(5, 4) });
  const list = chunks(png);
  assert.equal(list[0].type, 'IHDR');
  assert.equal(list.at(-1).type, 'IEND');
  assert.equal(list.at(-1).data.length, 0);
  assert.ok(list.some((c) => c.type === 'IDAT'));
  for (const c of list) assert.equal(c.crc, crc32(c.covered), c.type);
});

test('the pixels survive a round trip through a real inflater', () => {
  const w = 41; const h = 29;
  const rgb = pixels(w, h);
  const png = encodePng({ width: w, height: h, rgb });
  const idat = Buffer.concat(chunks(png).filter((c) => c.type === 'IDAT').map((c) => c.data));
  const raw = inflateSync(idat);
  assert.equal(raw.length, h * (1 + w * 3));
  for (let y = 0; y < h; y += 1) {
    assert.equal(raw[y * (1 + w * 3)], 0, 'filter byte');
    assert.deepEqual([...raw.slice(y * (1 + w * 3) + 1, (y + 1) * (1 + w * 3))], [...rgb.slice(y * w * 3, (y + 1) * w * 3)]);
  }
});

test('an image larger than one stored block still inflates (several blocks)', () => {
  const w = 300; const h = 120; // 108k of raw data: more than one 65535-byte block
  const rgb = pixels(w, h);
  const png = encodePng({ width: w, height: h, rgb });
  const idat = Buffer.concat(chunks(png).filter((c) => c.type === 'IDAT').map((c) => c.data));
  assert.equal(inflateSync(idat).length, h * (1 + w * 3));
});

test('rgbaToRgb drops alpha after compositing nothing: opaque input only', () => {
  const rgba = new Uint8ClampedArray([1, 2, 3, 255, 4, 5, 6, 255]);
  assert.deepEqual([...rgbaToRgb(rgba)], [1, 2, 3, 4, 5, 6]);
});

test('a size that does not match the data is rejected', () => {
  assert.throws(() => encodePng({ width: 2, height: 2, rgb: new Uint8Array(5) }), /size/i);
});
