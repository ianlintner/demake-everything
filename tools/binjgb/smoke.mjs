// Headless smoke run of the vendored binjgb core against both Game Boy showcase ROMs.
// stdout is a single JSON document; everything else goes to stderr.
// usage: node tools/binjgb/smoke.mjs
import { createRequire } from 'node:module';
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '../..');
const TICKS_PER_FRAME = 70224;
const SHOWCASES = ['blockcraft-gb', 'agent-chat-gb'];

const require = createRequire(import.meta.url);
const factory = require(resolve(root, 'web/vendor/binjgb.js'));
const log = (...a) => console.error(...a);
const mod = await factory({ print: log, printErr: log, wasmBinary: readFileSync(resolve(root, 'web/vendor/binjgb.wasm')) });
const manifest = JSON.parse(readFileSync(resolve(root, 'web/vendor/binjgb.build.json'), 'utf8'));
const paletteCount = manifest.palette_table.entries;

function romFor(name) {
  const dir = resolve(root, 'showcases', name, 'build');
  const f = readdirSync(dir).filter((x) => x.endsWith('.gb')).sort()[0];
  return readFileSync(resolve(dir, f));
}

function open(rom) {
  const size = (rom.length + 0x7fff) & ~0x7fff;
  const ptr = mod._malloc(size);
  mod.HEAPU8.fill(0, ptr, ptr + size);
  mod.HEAPU8.set(rom, ptr);
  const e = mod._emulator_new_simple(ptr, size, 44100, 4096, 2);
  if (!e) throw new Error('rom rejected');
  mod._emulator_set_default_joypad_callback(e, mod._joypad_new());
  const fb = () => mod.HEAPU8.slice(mod._get_frame_buffer_ptr(e), mod._get_frame_buffer_ptr(e) + mod._get_frame_buffer_size(e));
  const frames = (n) => {
    const target = mod._emulator_get_ticks_f64(e) + n * TICKS_PER_FRAME;
    while (mod._emulator_get_ticks_f64(e) < target) mod._emulator_run_until_f64(e, target);
  };
  return { e, fb, frames };
}

const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
const colours = (px) => { const s = new Set(); for (let i = 0; i < px.length; i += 4) s.add((px[i] << 16) | (px[i + 1] << 8) | px[i + 2]); return s.size; };
// Colour signature of a frame: the sorted set of colours on screen (animation does not change it).
const digest = (px) => { const s = new Set(); for (let i = 0; i < px.length; i += 4) s.add((px[i] << 16) | (px[i + 1] << 8) | px[i + 2]); return [...s].sort((a, b) => a - b).map((c) => c.toString(16).padStart(6, '0')).join(','); };

const report = {};
for (const name of SHOWCASES) {
  const g = open(romFor(name));
  g.frames(180);
  const before = g.fb();
  mod._set_joyp_start(g.e, 1); g.frames(6); mod._set_joyp_start(g.e, 0);
  g.frames(90);
  const after = g.fb();
  const r = {
    picture_changed_after_start: !same(before, after),
    distinct_colors: colours(after),
  };
  if (name === 'blockcraft-gb') {
    const frames = [];
    for (let id = 0; id < paletteCount; id++) {
      mod._emulator_set_builtin_palette(g.e, id); g.frames(2);
      frames.push(digest(g.fb()));
    }
    mod._emulator_set_builtin_palette(g.e, paletteCount); g.frames(2);   // out of range: must be ignored
    r.palette_count = paletteCount;
    r.palette_frames = frames;   // one colour signature per palette id
    r.out_of_range_palette_ignored = digest(g.fb()) === frames[frames.length - 1];
  }
  report[name] = r;
  mod._emulator_delete(g.e);
}
process.stdout.write(JSON.stringify(report) + '\n');
