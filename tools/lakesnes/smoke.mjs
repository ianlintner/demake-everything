// Headless smoke run of the vendored LakeSnes core against the BlockCraft '93 ROM.
// stdout is a single JSON document; everything else goes to stderr.
// usage: node tools/lakesnes/smoke.mjs [--rom FILE] [--png FILE]
import { createRequire } from 'node:module';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { deflateSync } from 'node:zlib';

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '../..');
const args = process.argv.slice(2);
const opt = (name, dflt) => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : dflt; };
const romPath = resolve(opt('--rom', resolve(root, 'showcases/blockcraft-snes/build/blockcraft-93.sfc')));
const pngPath = resolve(opt('--png', resolve(here, '.scratch/frame300.png')));

// SNES joypad bits as exposed by ls_button (B is the jump key in the demake plan).
const BTN = { B: 0, START: 3 };

const require = createRequire(import.meta.url);
const factory = require(resolve(root, 'web/vendor/lakesnes.js'));
const log = (...a) => console.error(...a);
const m = await factory({
  print: log, printErr: log,
  wasmBinary: readFileSync(resolve(root, 'web/vendor/lakesnes.wasm')),
});

const rom = readFileSync(romPath);
const ptr = m._malloc(rom.length);
m.HEAPU8.set(rom, ptr);
if (!m._ls_create()) throw new Error('create failed');
if (!m._ls_load_rom(ptr, rom.length)) throw new Error('rom load failed');
m._free(ptr);

const W = m._ls_video_width(), H = m._ls_video_height();
const times = [];
const grab = () => m.HEAPU8.slice(m._ls_video(), m._ls_video() + W * H * 4);
const frame = () => { const t = performance.now(); m._ls_frame(); times.push(performance.now() - t); };
const differs = (a, b) => { for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return true; return false; };
const colors = (px) => { const s = new Set(); for (let i = 0; i < px.length; i += 4) s.add((px[i] << 16) | (px[i + 1] << 8) | px[i + 2]); return s.size; };

function writePng(file, px, w, h) {
  const crcT = new Uint32Array(256).map((_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
  const crc = (b) => { let c = 0xffffffff; for (const x of b) c = crcT[(c ^ x) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  const chunk = (type, data) => {
    const t = Buffer.from(type), len = Buffer.alloc(4), c = Buffer.alloc(4);
    len.writeUInt32BE(data.length); c.writeUInt32BE(crc(Buffer.concat([t, data])));
    return Buffer.concat([len, t, data, c]);
  };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 6;
  const raw = Buffer.alloc((w * 4 + 1) * h);
  for (let y = 0; y < h; y++) { raw[y * (w * 4 + 1)] = 0; Buffer.from(px.buffer, px.byteOffset + y * w * 4, w * 4).copy(raw, y * (w * 4 + 1) + 1); }
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr), chunk('IDAT', deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]));
}

// Phase 1: 300 title frames.
let f100 = null;
for (let i = 1; i <= 300; i++) { frame(); if (i === 100) f100 = grab(); }
const f300 = grab();
writePng(pngPath, f300, W, H);

// Phase 2: START, then jump (B), 300 more frames; audio is sampled from the jump on.
const hold = (btn, n) => { m._ls_button(1, btn, 1); for (let i = 0; i < n; i++) frame(); m._ls_button(1, btn, 0); };
let played = 0, audioPeak = 0, jumped = false;
hold(BTN.START, 6); played += 6;
for (let i = 0; i < 60; i++) { frame(); played++; }
const afterStart = grab();
const frames = m._ls_audio_frames();
const sample = () => {
  const p = m._ls_audio() >> 1; const s = m.HEAP16.subarray(p, p + frames * 2);
  for (const v of s) audioPeak = Math.max(audioPeak, Math.abs(v));
};
m._ls_button(1, BTN.B, 1); jumped = true;
for (let i = 0; i < 8; i++) { frame(); played++; sample(); }
m._ls_button(1, BTN.B, 0);
while (played < 300) { frame(); played++; sample(); }

const mean = times.reduce((a, b) => a + b, 0) / times.length;
process.stdout.write(JSON.stringify({
  rom: romPath.startsWith(root) ? romPath.slice(root.length + 1) : 'external',
  frames: { title: 300, play: played },
  ms_per_frame: { mean, worst: Math.max(...times) },
  distinct_colors_frame300: colors(f300),
  frame_changed_100_vs_300: differs(f100, f300),
  picture_changed_after_start: differs(f300, afterStart),
  audio_non_silent_after_jump: jumped && audioPeak > 0,
  audio_peak: audioPeak,
  frame300_png: pngPath,
}) + '\n');
