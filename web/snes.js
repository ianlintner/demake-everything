/* Demake Everything — SNES canvas player over the vendored LakeSnes WebAssembly core (MIT). */
"use strict";

(function () {
  const WIDTH = 256;
  const HEIGHT = 224;
  const NATIVE_W = 512; // the core renders 512x480 with every line doubled
  const FIRST_ROW = 16; // first visible line inside the core's buffer
  const FPS = 60.0988; // NTSC
  const FRAME_SEC = 1 / FPS;
  const MAX_CATCHUP_FRAMES = 4;
  const AUDIO_LEAD_SEC = 0.06;
  const AUDIO_MAX_QUEUE_SEC = 0.25;
  const SRAM_PREFIX = "dmk.sram.";
  const SRAM_CHECK_FRAMES = 30;

  // Joypad bits understood by ls_button.
  const BIT = { B: 0, Y: 1, SELECT: 2, START: 3, UP: 4, DOWN: 5, LEFT: 6, RIGHT: 7, A: 8, X: 9, L: 10, R: 11 };

  const KEY_TO_BIT = {
    ArrowUp: BIT.UP,
    ArrowDown: BIT.DOWN,
    ArrowLeft: BIT.LEFT,
    ArrowRight: BIT.RIGHT,
    KeyX: BIT.B,
    KeyZ: BIT.A,
    KeyS: BIT.Y,
    KeyA: BIT.X,
    KeyQ: BIT.L,
    KeyE: BIT.R,
    Enter: BIT.START,
    ShiftLeft: BIT.SELECT,
    ShiftRight: BIT.SELECT,
  };

  const EXCLUDED_CONTROL = 'input, textarea, select, button, a[href], [contenteditable], [role="button"], [role="tab"], [tabindex]:not(#gb-canvas):not(#snes-canvas)';

  function inExcludedControl(target) {
    if (!target) return false;
    // The game canvas(es) are game inputs, never excluded controls. `closest`
    // tests the element itself first, so a `tabindex`ed canvas must be exempted
    // explicitly instead of relying solely on the selector's `:not(...)`.
    if (target.tagName === "CANVAS") return false;
    // The Node unit mock supplies only { tagName }, without .closest().
    return typeof target.closest === "function"
      ? Boolean(target.closest(EXCLUDED_CONTROL))
      : ["INPUT", "TEXTAREA", "SELECT", "BUTTON", "A"].includes(target.tagName);
  }

  const SNES_BTN_TO_BIT = { b: 0, y: 1, select: 2, start: 3, up: 4, down: 5, left: 6, right: 7, a: 8, x: 9, l: 10, r: 11 };

  // Standard-mapping gamepad: button index -> joypad bit (south=B, east=A, west=Y, north=X).
  const PAD_TO_BIT = {
    0: BIT.B, 1: BIT.A, 2: BIT.Y, 3: BIT.X, 4: BIT.L, 5: BIT.R,
    8: BIT.SELECT, 9: BIT.START, 12: BIT.UP, 13: BIT.DOWN, 14: BIT.LEFT, 15: BIT.RIGHT,
  };
  const STICK_DEADZONE = 0.5;

  let corePromise = null;
  let activePlayer = null; // the core is a singleton; only its owner may touch it
  function loadCore() {
    if (!corePromise) {
      const attempt = Promise.resolve(createLakeSnes({ locateFile: (f) => "./vendor/" + f }));
      corePromise = attempt;
      // A failed load must not be cached for the rest of the session: let the next start retry.
      attempt.catch(() => { if (corePromise === attempt) corePromise = null; });
    }
    return corePromise;
  }

  function toBase64(bytes) {
    let s = "";
    for (let i = 0; i < bytes.length; i += 0x2000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x2000));
    return btoa(s);
  }

  function fromBase64(text) {
    const s = atob(text);
    const out = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
    return out;
  }

  function sameBytes(a, b) {
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
    return true;
  }

  /** Largest integer multiple of the 256x224 picture that fits `availCssWidth`. */
  function integerScale(availCssWidth, dpr, maxScale = null, requestedScale = null) {
    const safeDpr = dpr > 0 ? dpr : 1;
    const maxFitDev = Math.max(1, Math.floor((availCssWidth * safeDpr) / WIDTH));
    const maxDev = maxScale != null ? Math.max(1, Math.floor(maxScale * safeDpr)) : maxFitDev;
    const capDev = Math.min(maxFitDev, maxDev);
    const reqDev = requestedScale != null ? Math.max(1, Math.floor(requestedScale * safeDpr)) : capDev;
    const scale = Math.max(1, Math.min(reqDev, capDev));
    return { scale, cssWidth: (WIDTH * scale) / safeDpr, cssHeight: (HEIGHT * scale) / safeDpr };
  }

  class SnesPlayer {
    constructor(mod, opts) {
      this.m = mod;
      this.canvas = opts.canvas;
      this.slug = opts.slug;
      this.scaleMode = opts.scaleMode ?? "auto";
      this.maxScale = opts.maxScale ?? null;
      this.getAudioContext = opts.getAudioContext || (() => null);
      this.ctx = this.canvas.getContext("2d");
      this.ctx.imageSmoothingEnabled = false;
      this.image = this.ctx.createImageData(WIDTH, HEIGHT);
      this.frames = 0;
      this.paused = false;
      this.dead = false;
      this.rafId = null;
      this.lastT = 0;
      this.acc = 0;
      this.keyMask = 0;
      this.padMask = 0;
      this.touchMask = 0;
      this.heldCodes = new Set();
      this.appliedMask = -1;
      this.audioNext = 0;
      this.sramSize = 0;
      this.sramSaved = null;
      this.sramTick = 0;

      this.onKeyDown = (ev) => this.handleKeys(ev, true);
      this.onKeyUp = (ev) => this.handleKeys(ev, false);
      this.onBlur = () => this.clearHardwareInput();
      this.onCanvasBlur = () => this.clearHardwareInput();
      this.onCanvasPointerDown = () => {
        if (typeof this.canvas.focus === "function") this.canvas.focus();
      };
      this.onVisibility = () => this.syncRunning();
      this.onPageHide = () => this.flushSram();
      this.onResize = this.fit.bind(this);
      window.addEventListener("keydown", this.onKeyDown);
      window.addEventListener("keyup", this.onKeyUp);
      window.addEventListener("blur", this.onBlur);
      window.addEventListener("pagehide", this.onPageHide);
      window.addEventListener("resize", this.onResize);
      window.addEventListener("orientationchange", this.onResize);
      document.addEventListener("visibilitychange", this.onVisibility);
      if (typeof this.canvas.addEventListener === "function") {
        this.canvas.addEventListener("pointerdown", this.onCanvasPointerDown);
        this.canvas.addEventListener("blur", this.onCanvasBlur);
      }
    }

    load(romBuffer) {
      const m = this.m;
      const rom = new Uint8Array(romBuffer);
      activePlayer = this;
      if (!m._ls_create()) throw new Error("SNES core failed to initialise.");
      const ptr = m._malloc(rom.length);
      m.HEAPU8.set(rom, ptr);
      const ok = m._ls_load_rom(ptr, rom.length);
      m._free(ptr);
      if (!ok) throw new Error("Invalid SNES ROM image.");
      this.restoreSram();
      this.fit();
      this.drawFrame();
    }

    /* ---- battery RAM ---- */
    sramKey() { return SRAM_PREFIX + this.slug; }

    readSram() {
      const m = this.m;
      const size = m._ls_battery_read(0, 0);
      if (size <= 0) return null;
      const ptr = m._malloc(size);
      m._ls_battery_read(ptr, size);
      const out = m.HEAPU8.slice(ptr, ptr + size);
      m._free(ptr);
      return out;
    }

    restoreSram() {
      const m = this.m;
      this.sramSize = Math.max(0, m._ls_battery_read(0, 0));
      if (!this.sramSize) return;
      try {
        const text = window.localStorage.getItem(this.sramKey());
        if (text) {
          const saved = fromBase64(text);
          if (saved.length === this.sramSize) {
            const ptr = m._malloc(saved.length);
            m.HEAPU8.set(saved, ptr);
            m._ls_battery_write(ptr, saved.length);
            m._free(ptr);
          }
        }
      } catch (err) {
        console.warn("SRAM restore skipped:", err);
      }
      this.sramSaved = this.readSram();
    }

    flushSram() {
      if (!this.sramSize || this.dead || activePlayer !== this) return;
      const now = this.readSram();
      if (!now || sameBytes(now, this.sramSaved)) return;
      try {
        window.localStorage.setItem(this.sramKey(), toBase64(now));
        this.sramSaved = now;
      } catch (err) {
        console.warn("SRAM save failed:", err);
      }
    }

    /* ---- input ---- */
    clearKeyboard() { this.heldCodes.clear(); this.keyMask = 0; }
    /* Clear host masks and push the zeroed state to a loaded core immediately,
       so a button cannot stay down in the core while the loop is stopped. */
    clearHardwareInput() {
      this.clearKeyboard();
      this.touchMask = 0;
      if (this.m && !this.dead && this.appliedMask !== -1) this.applyInput();
    }
    releaseTouchButtons() {
      this.touchMask = 0;
      if (this.m && !this.dead && this.appliedMask !== -1) this.applyInput();
    }
    syncKeyboardMask() { this.keyMask = 0; for (const code of this.heldCodes) { const bit = KEY_TO_BIT[code]; if (bit !== undefined) this.keyMask |= 1 << bit; } }

    setButton(name, pressed) {
      const bit = SNES_BTN_TO_BIT[name];
      if (bit === undefined) return;
      this.touchMask = pressed ? (this.touchMask | (1 << bit)) : (this.touchMask & ~(1 << bit));
    }

    releaseAllButtons() {
      this.touchMask = 0; this.keyMask = 0; this.heldCodes.clear();
      if (this.m && !this.dead) this.applyInput();
    }

    key(ev, down) {
      const bit = KEY_TO_BIT[ev.code];
      if (bit === undefined) return;
      if (!down) { this.heldCodes.delete(ev.code); this.syncKeyboardMask(); return; }
      if (ev.repeat) {
        // Autorepeat never re-acquires ownership that a blur/hide/Escape cleared, but a
        // key the game still owns must keep its browser default suppressed.
        if (this.heldCodes.has(ev.code)) ev.preventDefault();
        return;
      }
      if (this.heldCodes.has(ev.code)) { ev.preventDefault(); return; }
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
      if (inExcludedControl(ev.target)) return;
      ev.preventDefault();
      this.heldCodes.add(ev.code);
      this.syncKeyboardMask();
    }

    handleKeys(ev, down) {
      if (ev.code === "Escape" && document.activeElement === this.canvas) {
        if (typeof this.canvas.blur === "function") this.canvas.blur();
        this.clearHardwareInput();
        return;
      }
      this.key(ev, down);
    }

    pollPad() {
      const pads = navigator.getGamepads ? navigator.getGamepads() : [];
      let pad = null;
      for (const p of pads) if (p && p.connected) { pad = p; break; }
      let mask = 0;
      if (pad) {
        pad.buttons.forEach((b, i) => {
          if (b.pressed && PAD_TO_BIT[i] !== undefined) mask |= 1 << PAD_TO_BIT[i];
        });
        const [ax, ay] = pad.axes;
        if (ax < -STICK_DEADZONE) mask |= 1 << BIT.LEFT;
        if (ax > STICK_DEADZONE) mask |= 1 << BIT.RIGHT;
        if (ay < -STICK_DEADZONE) mask |= 1 << BIT.UP;
        if (ay > STICK_DEADZONE) mask |= 1 << BIT.DOWN;
      }
      this.padMask = mask;
    }

    applyInput() {
      this.pollPad();
      const mask = this.keyMask | this.padMask | this.touchMask;
      if (mask === this.appliedMask) return;
      for (let bit = 0; bit < 12; bit++) this.m._ls_button(1, bit, (mask >> bit) & 1);
      this.appliedMask = mask;
    }

    /* ---- video ---- */
    drawFrame() {
      const m = this.m;
      const src = m.HEAPU8; // re-read: the heap may have grown
      const base = m._ls_video();
      const dst = this.image.data;
      let o = 0;
      for (let y = 0; y < HEIGHT; y++) {
        let s = base + ((FIRST_ROW + 2 * y) * NATIVE_W) * 4;
        for (let x = 0; x < WIDTH; x++, s += 8, o += 4) {
          dst[o] = src[s];
          dst[o + 1] = src[s + 1];
          dst[o + 2] = src[s + 2];
          dst[o + 3] = 255;
        }
      }
      this.ctx.putImageData(this.image, 0, 0);
    }

    setScaleMode(mode, maxScale = this.maxScale) {
      this.scaleMode = mode;
      this.maxScale = maxScale;
      this.onResize();
    }

    fit() {
      this.fitDpr = window.devicePixelRatio || 1;
      const host = this.canvas.parentElement;
      const avail = (host && host.clientWidth > 0) ? host.clientWidth : WIDTH;
      const isNarrow = Boolean(window.innerWidth && window.innerWidth <= 640);
      const allowResponsiveAuto = this.maxScale === null || this.maxScale > 1;
      const useResponsiveFit = Boolean(host) && (
        avail < WIDTH || this.scaleMode === "fit" || (this.scaleMode === "auto" && isNarrow && allowResponsiveAuto)
      );
      if (useResponsiveFit) {
        this.canvas.style.width = "100%";
        this.canvas.style.height = "auto";
        this.canvas.style.aspectRatio = `${WIDTH} / ${HEIGHT}`;
      } else {
        const req = typeof this.scaleMode === "number" ? this.scaleMode : null;
        const { cssWidth, cssHeight } = integerScale(avail, this.fitDpr, this.maxScale, req);
        this.canvas.style.aspectRatio = "";
        this.canvas.style.width = cssWidth + "px";
        this.canvas.style.height = cssHeight + "px";
      }
    }

    /* ---- audio ---- */
    pushAudio() {
      const ac = this.getAudioContext();
      if (!ac || ac.state !== "running") { this.audioNext = 0; return; }
      const m = this.m;
      const n = m._ls_audio_frames();
      const p = m._ls_audio() >> 1;
      const pcm = m.HEAP16.subarray(p, p + n * 2);
      const buf = ac.createBuffer(2, n, Math.round(n * FPS));
      const l = buf.getChannelData(0);
      const r = buf.getChannelData(1);
      for (let i = 0; i < n; i++) {
        l[i] = pcm[2 * i] / 32768;
        r[i] = pcm[2 * i + 1] / 32768;
      }
      const now = ac.currentTime;
      if (this.audioNext < now || this.audioNext > now + AUDIO_MAX_QUEUE_SEC) this.audioNext = now + AUDIO_LEAD_SEC;
      const node = ac.createBufferSource();
      node.buffer = buf;
      node.connect(ac.destination);
      node.start(this.audioNext);
      this.audioNext += buf.duration;
    }

    /* ---- loop ---- */
    stepFrame() {
      this.applyInput();
      this.m._ls_frame();
      this.frames += 1;
      this.pushAudio();
      if (++this.sramTick >= SRAM_CHECK_FRAMES) { this.sramTick = 0; this.flushSram(); }
    }

    tick(nowMs) {
      if (this.dead || this.paused || document.hidden) { this.rafId = null; return; }
      if (this.fitDpr !== (window.devicePixelRatio || 1)) this.onResize();
      this.rafId = requestAnimationFrame((t) => this.tick(t));
      const t = nowMs / 1000;
      const dt = this.lastT ? Math.min(t - this.lastT, MAX_CATCHUP_FRAMES * FRAME_SEC) : 0;
      this.lastT = t;
      this.acc += dt;
      // Fixed 60.0988 Hz timestep: a 144 Hz display runs no frame on most callbacks.
      let ran = 0;
      while (this.acc >= FRAME_SEC && ran < MAX_CATCHUP_FRAMES) {
        this.stepFrame();
        this.acc -= FRAME_SEC;
        ran += 1;
      }
      if (ran === MAX_CATCHUP_FRAMES) this.acc = 0;
      if (ran) this.drawFrame();
    }

    syncRunning() {
      const shouldRun = !this.dead && !this.paused && !document.hidden;
      if (shouldRun && this.rafId === null) {
        this.lastT = 0;
        this.acc = 0;
        this.audioNext = 0;
        this.rafId = requestAnimationFrame((t) => this.tick(t));
      } else if (!shouldRun && this.rafId !== null) {
        cancelAnimationFrame(this.rafId);
        this.rafId = null;
        this.flushSram();
      }
      if (!shouldRun) this.clearHardwareInput();
    }

    start() { this.syncRunning(); }

    setPaused(flag) {
      this.paused = Boolean(flag);
      this.syncRunning();
    }

    reset() {
      this.flushSram();
      this.m._ls_reset(1);
      this.appliedMask = -1;
    }

    destroy() {
      if (this.dead) return;
      this.flushSram();
      this.clearKeyboard(); this.touchMask = 0;
      if (this.m && activePlayer === this && this.appliedMask !== -1) this.applyInput();
      this.dead = true;
      if (this.rafId !== null) cancelAnimationFrame(this.rafId);
      this.rafId = null;
      window.removeEventListener("keydown", this.onKeyDown);
      window.removeEventListener("keyup", this.onKeyUp);
      window.removeEventListener("blur", this.onBlur);
      window.removeEventListener("pagehide", this.onPageHide);
      window.removeEventListener("resize", this.onResize);
      window.removeEventListener("orientationchange", this.onResize);
      document.removeEventListener("visibilitychange", this.onVisibility);
      if (typeof this.canvas.removeEventListener === "function") {
        this.canvas.removeEventListener("pointerdown", this.onCanvasPointerDown);
        this.canvas.removeEventListener("blur", this.onCanvasBlur);
      }
      if (activePlayer === this) {
        activePlayer = null;
        this.m._ls_destroy();
      }
    }
  }

  /** Create and start a player. opts: canvas, slug, getAudioContext(). */
  async function start(opts, romBuffer) {
    const mod = await loadCore();
    // Joining a pending load must not let a superseded cart touch the singleton or its canvas.
    if (opts.isCurrent && !opts.isCurrent()) return null;
    const player = new SnesPlayer(mod, opts);
    try {
      player.load(romBuffer);
    } catch (err) {
      player.destroy();
      throw err;
    }
    player.start();
    return player;
  }

  window.DmkSnes = { start, integerScale, KEY_TO_BIT, SRAM_PREFIX, WIDTH, HEIGHT };
})();
