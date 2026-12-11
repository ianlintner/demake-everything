// Thin WebAssembly shim over the LakeSnes core (no SDL, no file system).
// MIT, see web/vendor/LICENSE.lakesnes.
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include <emscripten.h>

#include "snes.h"

#define VIDEO_W 512
#define VIDEO_H 480
#define AUDIO_MAX_FRAMES 641  // PAL; NTSC uses 534

static Snes* g_snes;
static uint8_t g_native[VIDEO_W * VIDEO_H * 4];
static uint8_t g_rgba[VIDEO_W * VIDEO_H * 4];
static int16_t g_audio[AUDIO_MAX_FRAMES * 2];

EMSCRIPTEN_KEEPALIVE int ls_create(void) {
  if (g_snes) snes_free(g_snes);
  g_snes = snes_init();
  if (!g_snes) return 0;
  snes_setPixelFormat(g_snes, pixelFormatXRGB);  // bytes: B, G, R, X
  return 1;
}

EMSCRIPTEN_KEEPALIVE void ls_destroy(void) {
  if (g_snes) snes_free(g_snes);
  g_snes = NULL;
}

// Load a ROM image from a caller-owned buffer; returns 1 on success.
EMSCRIPTEN_KEEPALIVE int ls_load_rom(const uint8_t* data, int length) {
  if (!g_snes || !data) return 0;
  return snes_loadRom(g_snes, data, length) ? 1 : 0;
}

EMSCRIPTEN_KEEPALIVE void ls_reset(int hard) {
  if (g_snes) snes_reset(g_snes, hard != 0);
}

EMSCRIPTEN_KEEPALIVE void ls_frame(void) {
  if (g_snes) snes_runFrame(g_snes);
}

// RGBA (alpha 255) 512x480 frame of the last completed frame.
EMSCRIPTEN_KEEPALIVE const uint8_t* ls_video(void) {
  if (!g_snes) return NULL;
  snes_setPixels(g_snes, g_native);
  for (int i = 0; i < VIDEO_W * VIDEO_H; i++) {
    g_rgba[i * 4 + 0] = g_native[i * 4 + 2];
    g_rgba[i * 4 + 1] = g_native[i * 4 + 1];
    g_rgba[i * 4 + 2] = g_native[i * 4 + 0];
    g_rgba[i * 4 + 3] = 255;
  }
  return g_rgba;
}

EMSCRIPTEN_KEEPALIVE int ls_video_width(void) { return VIDEO_W; }
EMSCRIPTEN_KEEPALIVE int ls_video_height(void) { return VIDEO_H; }

EMSCRIPTEN_KEEPALIVE int ls_audio_frames(void) {
  return (g_snes && g_snes->palTiming) ? 641 : 534;
}

// Interleaved stereo int16 samples for the last frame (ls_audio_frames() pairs).
EMSCRIPTEN_KEEPALIVE const int16_t* ls_audio(void) {
  if (!g_snes) return NULL;
  snes_setSamples(g_snes, g_audio, ls_audio_frames());
  return g_audio;
}

// Joypad bit: 0 B, 1 Y, 2 SELECT, 3 START, 4 UP, 5 DOWN, 6 LEFT, 7 RIGHT,
// 8 A, 9 X, 10 L, 11 R.  player is 1 or 2.
EMSCRIPTEN_KEEPALIVE void ls_button(int player, int button, int pressed) {
  if (g_snes) snes_setButtonState(g_snes, player, button, pressed != 0);
}

// Copy battery RAM into dst (if non-NULL and cap is large enough); returns its size.
EMSCRIPTEN_KEEPALIVE int ls_battery_read(uint8_t* dst, int cap) {
  if (!g_snes || !g_snes->cart || g_snes->cart->ramSize == 0) return 0;
  int size = (int)g_snes->cart->ramSize;
  if (!dst) return size;
  if (cap < size) return -size;
  return snes_saveBattery(g_snes, dst);
}

// Restore battery RAM; returns 1 on success.
EMSCRIPTEN_KEEPALIVE int ls_battery_write(const uint8_t* src, int length) {
  if (!g_snes || !src) return 0;
  uint8_t* copy = malloc(length);
  if (!copy) return 0;
  memcpy(copy, src, length);
  int ok = snes_loadBattery(g_snes, copy, length) ? 1 : 0;
  free(copy);
  return ok;
}
