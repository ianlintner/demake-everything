// PNG writer (D8). DOM-free. 8-bit RGB, no interlace, filter 0, and the zlib stream is made of stored
// (uncompressed) deflate blocks: no compressor to carry, and the output is the same on every run.
// Written for this repo; no third-party code.

const SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
const MAX_STORED = 65535;

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

export function crc32(bytes) {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i += 1) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

export function adler32(bytes) {
  let a = 1;
  let b = 0;
  for (let i = 0; i < bytes.length; i += 1) {
    a = (a + bytes[i]) % 65521;
    b = (b + a) % 65521;
  }
  return ((b << 16) | a) >>> 0;
}

const be32 = (n) => [(n >>> 24) & 0xff, (n >>> 16) & 0xff, (n >>> 8) & 0xff, n & 0xff];

function concat(parts) {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}

function chunk(type, data) {
  const body = new Uint8Array(4 + data.length);
  for (let i = 0; i < 4; i += 1) body[i] = type.charCodeAt(i);
  body.set(data, 4);
  return concat([Uint8Array.from(be32(data.length)), body, Uint8Array.from(be32(crc32(body)))]);
}

// zlib stream of stored blocks: 2-byte header, blocks of up to 65535 bytes, Adler-32.
function zlibStored(raw) {
  const parts = [Uint8Array.from([0x78, 0x01])];
  let at = 0;
  do {
    const size = Math.min(MAX_STORED, raw.length - at);
    const last = at + size >= raw.length ? 1 : 0;
    parts.push(Uint8Array.from([last, size & 0xff, size >>> 8, ~size & 0xff, (~size >>> 8) & 0xff]));
    parts.push(raw.subarray(at, at + size));
    at += size;
  } while (at < raw.length);
  parts.push(Uint8Array.from(be32(adler32(raw))));
  return concat(parts);
}

// RGBA (opaque) to RGB.
export function rgbaToRgb(rgba) {
  const rgb = new Uint8Array((rgba.length / 4) * 3);
  for (let i = 0, o = 0; i < rgba.length; i += 4) {
    rgb[o++] = rgba[i];
    rgb[o++] = rgba[i + 1];
    rgb[o++] = rgba[i + 2];
  }
  return rgb;
}

// image: { width, height, rgb } with rgb a Uint8Array of width * height * 3 bytes. Returns the file bytes.
export function encodePng({ width, height, rgb }) {
  if (rgb.length !== width * height * 3) throw new Error(`image size mismatch: ${rgb.length} bytes for ${width}x${height}`);
  const stride = width * 3;
  const raw = new Uint8Array(height * (stride + 1));
  for (let y = 0; y < height; y += 1) {
    raw[y * (stride + 1)] = 0; // filter: none
    raw.set(rgb.subarray(y * stride, (y + 1) * stride), y * (stride + 1) + 1);
  }
  const ihdr = Uint8Array.from([...be32(width), ...be32(height), 8, 2, 0, 0, 0]);
  return concat([
    Uint8Array.from(SIGNATURE),
    chunk('IHDR', ihdr),
    chunk('IDAT', zlibStored(raw)),
    chunk('IEND', new Uint8Array(0)),
  ]);
}
