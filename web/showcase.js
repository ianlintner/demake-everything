/* Demake Everything — Playable Game Boy DMG Web Showcase (powered by binjgb WASM, MIT) */
"use strict";

(function () {
  const SCREEN_WIDTH = 160;
  const SCREEN_HEIGHT = 144;
  const CPU_TICKS_PER_SECOND = 4194304;
  const AUDIO_FRAMES = 4096;
  const AUDIO_LATENCY_SEC = 0.08;
  const MAX_UPDATE_SEC = 5 / 60;
  const EVENT_NEW_FRAME = 1;
  const EVENT_AUDIO_BUFFER_FULL = 2;
  const EVENT_UNTIL_TICKS = 4;
  const CGB_COLOR_CURVE = 2;

  // Mirrors the built-in palette table compiled into web/vendor/binjgb.wasm
  // (tools/binjgb/gen_palettes.py): `id` is the index passed to _emulator_set_builtin_palette,
  // `shades` the four colours (lightest to darkest) the core draws with that palette.
  const PALETTES = [
    { id: 0, name: "DMG Green", shades: [[155, 188, 15], [139, 172, 15], [48, 98, 48], [15, 56, 15]] },
    { id: 1, name: "Pocket Silver", shades: [[224, 232, 224], [160, 176, 160], [80, 96, 80], [24, 32, 24]] },
    { id: 2, name: "Amber CRT", shades: [[255, 207, 102], [217, 130, 24], [115, 56, 9], [31, 13, 3]] },
    { id: 3, name: "Graphite", shades: [[232, 237, 242], [147, 161, 178], [58, 70, 86], [11, 13, 15]] },
    { id: 4, name: "Neutral Grey", shades: [[240, 240, 240], [168, 168, 168], [88, 88, 88], [16, 16, 16]] },
    { id: 5, name: "Ocean Blue", shades: [[224, 240, 255], [128, 176, 224], [48, 88, 136], [8, 16, 32]] },
  ];

  const KEY_TO_BTN = {
    ArrowUp: "up",
    KeyW: "up",
    ArrowDown: "down",
    KeyS: "down",
    ArrowLeft: "left",
    KeyA: "left",
    ArrowRight: "right",
    KeyD: "right",
    KeyX: "a",
    KeyJ: "a",
    KeyZ: "b",
    KeyK: "b",
    Enter: "start",
    ShiftLeft: "select",
    ShiftRight: "select",
    Tab: "select",
  };

  const canvas = document.getElementById("gb-canvas");
  const ctx = canvas.getContext("2d");
  const imageData = ctx.createImageData(SCREEN_WIDTH, SCREEN_HEIGHT);
  const overlay = document.getElementById("emu-overlay");
  const cartTabsEl = document.getElementById("cartridge-tabs");
  const activeCartLabel = document.getElementById("active-cart-label");
  const btnAudio = document.getElementById("btn-audio");
  const btnPalette = document.getElementById("btn-palette");
  const btnPause = document.getElementById("btn-pause");
  const btnReset = document.getElementById("btn-reset");
  const btnDownload = document.getElementById("btn-download");
  const btnHelpCard = document.getElementById("btn-help-card");
  const dmgShell = document.getElementById("drop-zone");
  const snesStage = document.getElementById("snes-stage");
  const snesCanvas = document.getElementById("snes-canvas");
  const snesOverlay = document.getElementById("snes-overlay");
  const snesCartLabel = document.getElementById("snes-cart-label");
  const clipStage = document.getElementById("clip-stage");
  const clipMedia = document.getElementById("clip-media");
  const romUpload = document.getElementById("rom-upload");
  const dropZone = document.getElementById("drop-zone");
  const workspace = document.querySelector(".workspace");
  const btnZoom = document.getElementById("btn-zoom");
  const btnTheater = document.getElementById("btn-theater");
  const btnCrt = document.getElementById("btn-crt");
  const btnTouchPad = document.getElementById("btn-touch-pad");
  const consoleCol = document.querySelector(".console-column");
  const btnKeysHelp = document.getElementById("btn-keys-help");
  let keysOpen = false;

  let crtEnabled = true;

  let zoomPref = "auto";
  let gbFitDpr = 1;
  let theaterMode = false;
  let touchPadMode = "auto";

  let binjgbModule = null;
  let emulator = null;
  let snesPlayer = null;
  let loadToken = 0; // bumped on every cartridge switch so a slow load can't resurrect a stale player
  let manifest = null;
  let currentShowcase = null;
  let currentRomBuffer = null;
  let currentRomName = "";
  let playerMode = null; // "binjgb" | "lakesnes" | "none": which stage the page shows (set by applyMode)
  let cgbMode = false; // the binjgb stage holds a Game Boy Color ROM: no DMG palette
  let snesMode = false; // which stage the page is showing; true even while a SNES cartridge is still loading
  let paletteIndex = 0;
  let audioEnabled = false;
  let audioCtx = null;
  let filterAction = "all";
  let frameCounter = 0;

  function setOverlay(text) {
    if (text) {
      overlay.textContent = text;
      overlay.classList.remove("hidden");
    } else {
      overlay.classList.add("hidden");
    }
  }

  function getAudioSampleRate() {
    if (audioCtx) return audioCtx.sampleRate;
    return 44100;
  }

  function ensureAudioContext() {
    if (!audioCtx) {
      const AudioCtor = window.AudioContext || window.webkitAudioContext;
      if (AudioCtor) {
        audioCtx = new AudioCtor({ sampleRate: 44100 });
      }
    }
    if (audioCtx && audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }
  }

  function makeWasmBuffer(mod, ptr, size) {
    return new Uint8Array(mod.HEAP8.buffer, ptr, size);
  }

  class DmkEmulator {
    constructor(mod, romArrayBuffer) {
      this.mod = mod;
      const size = (romArrayBuffer.byteLength + 0x7fff) & ~0x7fff;
      this.romPtr = mod._malloc(size);
      makeWasmBuffer(mod, this.romPtr, size)
        .fill(0)
        .set(new Uint8Array(romArrayBuffer));

      const sampleRate = getAudioSampleRate();
      this.e = mod._emulator_new_simple(
        this.romPtr,
        size,
        sampleRate,
        AUDIO_FRAMES,
        CGB_COLOR_CURVE
      );
      if (!this.e) {
        mod._free(this.romPtr);
        throw new Error("Invalid Game Boy ROM header or size.");
      }

      this.joypadPtr = mod._joypad_new();
      mod._emulator_set_default_joypad_callback(this.e, this.joypadPtr);

      this.fbPtr = mod._get_frame_buffer_ptr(this.e);
      this.fbSize = mod._get_frame_buffer_size(this.e);
      this.audioPtr = mod._get_audio_buffer_ptr(this.e);
      this.audioCap = mod._get_audio_buffer_capacity(this.e);

      this.audioStartSec = 0;
      this.lastRafSec = 0;
      this.leftoverTicks = 0;
      this.paused = false;
      this.rafId = null;
    }

    setPalette(builtinId) {
      this.mod._emulator_set_builtin_palette(this.e, builtinId);
    }

    // The core only applies a palette to pixels drawn after the change, so remap the frame that is
    // already in the buffer (matters while paused). Pixels matching no old shade are left alone.
    recolour(from, to) {
      const fb = makeWasmBuffer(this.mod, this.fbPtr, this.fbSize);
      for (let i = 0; i < fb.length; i += 4) {
        for (let k = 0; k < 4; k++) {
          const f = from[k];
          if (fb[i] === f[0] && fb[i + 1] === f[1] && fb[i + 2] === f[2]) {
            fb[i] = to[k][0];
            fb[i + 1] = to[k][1];
            fb[i + 2] = to[k][2];
            break;
          }
        }
      }
    }

    setButton(name, pressed) {
      const v = pressed ? 1 : 0;
      switch (name) {
        case "up": this.mod._set_joyp_up(this.e, v); break;
        case "down": this.mod._set_joyp_down(this.e, v); break;
        case "left": this.mod._set_joyp_left(this.e, v); break;
        case "right": this.mod._set_joyp_right(this.e, v); break;
        case "a": this.mod._set_joyp_A(this.e, v); break;
        case "b": this.mod._set_joyp_B(this.e, v); break;
        case "start": this.mod._set_joyp_start(this.e, v); break;
        case "select": this.mod._set_joyp_select(this.e, v); break;
        default: break;
      }
    }

    get ticks() {
      return this.mod._emulator_get_ticks_f64(this.e);
    }

    pushAudio() {
      if (!audioEnabled || !audioCtx || audioCtx.state !== "running") return;
      const buf = makeWasmBuffer(this.mod, this.audioPtr, this.audioCap);
      const nowSec = audioCtx.currentTime;
      const nowPlus = nowSec + AUDIO_LATENCY_SEC;
      this.audioStartSec = this.audioStartSec || nowPlus;
      if (this.audioStartSec < nowSec) {
        this.audioStartSec = nowPlus;
      }
      const audioBuf = audioCtx.createBuffer(2, AUDIO_FRAMES, audioCtx.sampleRate);
      const ch0 = audioBuf.getChannelData(0);
      const ch1 = audioBuf.getChannelData(1);
      const vol = 0.45;
      for (let i = 0; i < AUDIO_FRAMES; i++) {
        ch0[i] = ((buf[2 * i] - 128) / 128) * vol;
        ch1[i] = ((buf[2 * i + 1] - 128) / 128) * vol;
      }
      const src = audioCtx.createBufferSource();
      src.buffer = audioBuf;
      src.connect(audioCtx.destination);
      src.start(this.audioStartSec);
      this.audioStartSec += AUDIO_FRAMES / audioCtx.sampleRate;
    }

    blitFrame() {
      const fb = makeWasmBuffer(this.mod, this.fbPtr, this.fbSize);
      const dst = imageData.data;
      for (let i = 0; i < fb.length; i += 4) {
        dst[i] = fb[i];
        dst[i + 1] = fb[i + 1];
        dst[i + 2] = fb[i + 2];
        dst[i + 3] = 255;
      }
      ctx.putImageData(imageData, 0, 0);
      frameCounter += 1;
    }

    runUntil(targetTicks) {
      while (true) {
        const ev = this.mod._emulator_run_until_f64(this.e, targetTicks);
        if (ev & EVENT_NEW_FRAME) {
          this.blitFrame();
        }
        if (ev & EVENT_AUDIO_BUFFER_FULL) {
          this.pushAudio();
        }
        if (ev & EVENT_UNTIL_TICKS) {
          break;
        }
      }
    }

    step(ms) {
      if (this.paused) return;
      // Embedded browsers may switch pixel density without a resize or media event.
      if (gbFitDpr !== (window.devicePixelRatio || 1)) fitGbCanvas();
      this.rafId = requestAnimationFrame((t) => this.step(t));
      const nowSec = ms / 1000;
      const deltaSec = Math.max(nowSec - (this.lastRafSec || nowSec), 0);
      const deltaTicks = Math.min(deltaSec, MAX_UPDATE_SEC) * CPU_TICKS_PER_SECOND;
      const target = this.ticks + deltaTicks - this.leftoverTicks;
      this.runUntil(target);
      this.leftoverTicks = (this.ticks - target) | 0;
      this.lastRafSec = nowSec;
    }

    start() {
      this.paused = false;
      this.lastRafSec = 0;
      this.rafId = requestAnimationFrame((t) => this.step(t));
    }

    setPaused(flag) {
      if (this.paused === flag) return;
      this.paused = flag;
      if (flag) {
        if (this.rafId !== null) cancelAnimationFrame(this.rafId);
        this.rafId = null;
      } else {
        this.lastRafSec = 0;
        this.audioStartSec = 0;
        this.start();
      }
    }

    destroy() {
      if (this.rafId !== null) cancelAnimationFrame(this.rafId);
      this.rafId = null;
      this.mod._joypad_delete(this.joypadPtr);
      this.mod._emulator_delete(this.e);
      this.mod._free(this.romPtr);
    }
  }

  function stopEmulator() {
    releaseAllInputs();
    if (emulator) { emulator.destroy(); emulator = null; }
    if (snesPlayer) { snesPlayer.destroy(); snesPlayer = null; }
  }

  // Which browser player a showcase uses: the manifest's `player`, else derived from `target_id`
  // (mirrors TARGET_PLAYERS in dmk/web.py; unknown targets get no player).
  function playerFor(sc) {
    if (sc.player === "binjgb" || sc.player === "lakesnes" || sc.player === "none") return sc.player;
    if (sc.target_id === "snes") return "lakesnes";
    if (sc.target_id === "gameboy" || sc.target_id === "gbc") return "binjgb";
    return "none";
  }

  // Pure canvas-fits: integer device-pixel scaling, or responsive fit when requested/narrow.
  // Exposed on window for browser assertions; no DOM lookups here.
  function computeCanvasFit(nativeW, nativeH, availCssWidth, dpr, maxScale, scaleMode, isNarrow, hasHost) {
    const safeAvail = availCssWidth > 0 ? availCssWidth : nativeW;
    const allowResponsiveAuto = maxScale === null || maxScale > 1;
    const useResponsiveFit = Boolean(hasHost) && (
      safeAvail < nativeW || scaleMode === "fit" || (scaleMode === "auto" && isNarrow && allowResponsiveAuto)
    );
    if (useResponsiveFit) {
      return { useResponsiveFit: true, width: "100%", height: "auto", aspectRatio: nativeW + " / " + nativeH, scale: null };
    }
    const safeDpr = dpr > 0 ? dpr : 1;
    const maxFitDev = Math.max(1, Math.floor((safeAvail * safeDpr) / nativeW));
    const maxDev = maxScale != null ? Math.max(1, Math.floor(maxScale * safeDpr)) : maxFitDev;
    const capDev = Math.min(maxFitDev, maxDev);
    const reqDev = typeof scaleMode === "number" ? Math.max(1, Math.floor(scaleMode * safeDpr)) : capDev;
    const scale = Math.max(1, Math.min(reqDev, capDev));
    const cssWidth = (nativeW * scale) / safeDpr;
    const cssHeight = (nativeH * scale) / safeDpr;
    return { useResponsiveFit: false, width: cssWidth + "px", height: cssHeight + "px", aspectRatio: "", scale };
  }

  function getDisplayPolicy(sc) {
    // default_scale is a manifest hint. Auto always fits the live container at its current DPR.
    if (sc && sc.display_policy) return sc.display_policy;
    const isTv = Boolean(sc && playerFor(sc) === "lakesnes");
    return {
      shell: isTv ? "tube_tv" : "handheld",
      allow_zoom: true,
      native_width: isTv ? 256 : 160,
      native_height: isTv ? 224 : 144,
      default_scale: 2,
      max_integer_scale: isTv ? 3 : 4,
    };
  }

  function syncZoomButton(policy) {
    if (!btnZoom) return;
    btnZoom.disabled = !policy.allow_zoom;
    if (!policy.allow_zoom) btnZoom.textContent = "Zoom: Native (1x)";
    else if (zoomPref === "fit") btnZoom.textContent = "Zoom: Fit";
    else if (typeof zoomPref === "number") btnZoom.textContent = "Zoom: " + zoomPref + "x";
    else btnZoom.textContent = "Zoom: Auto";
  }

  function fitGbCanvas() {
    const policy = getDisplayPolicy(currentShowcase);
    const maxScale = policy.allow_zoom ? policy.max_integer_scale : 1;
    const mode = policy.allow_zoom ? zoomPref : 1;
    const host = canvas.parentElement;
    const avail = (host && host.clientWidth > 0) ? host.clientWidth : SCREEN_WIDTH;
    const isNarrow = Boolean(window.innerWidth && window.innerWidth <= 640);
    gbFitDpr = window.devicePixelRatio || 1;
    const fit = computeCanvasFit(SCREEN_WIDTH, SCREEN_HEIGHT, avail, gbFitDpr,
      maxScale, mode, isNarrow, Boolean(host));
    canvas.style.aspectRatio = fit.aspectRatio;
    canvas.style.width = fit.width;
    canvas.style.height = fit.height;
  }

  // mode: "binjgb" | "lakesnes" | "none". `cgb` hides the DMG-only palette button for Game Boy Color ROMs.
  function applyMode(mode, cgb, sc = currentShowcase) {
    const isBinjgb = mode === "binjgb";
    const isSnes = mode === "lakesnes";
    const isNone = mode === "none";
    const policy = getDisplayPolicy(sc);
    playerMode = mode;
    snesMode = isSnes;
    cgbMode = Boolean(cgb) && isBinjgb;
    dmgShell.classList.toggle("hidden", !isBinjgb);
    workspace.classList.toggle("snes-active", isSnes);
    if (isNone) theaterMode = false;
    snesStage.classList.toggle("hidden", !isSnes);
    clipStage.classList.toggle("hidden", !isNone);
    document.querySelectorAll(".gb-only").forEach((el) => el.classList.toggle("hidden", !isBinjgb));
    btnPalette.classList.toggle("hidden", !isBinjgb || cgbMode);
    document.querySelectorAll(".snes-only").forEach((el) => el.classList.toggle("hidden", !isSnes));
    for (const el of [btnAudio, btnPause, btnReset, btnZoom, btnTheater, btnKeysHelp]) el.classList.toggle("hidden", isNone);
    if (!policy.allow_zoom || (typeof zoomPref === "number" && zoomPref > policy.max_integer_scale)) zoomPref = "auto";
    syncZoomButton(policy);
    syncTheater();
    refitPlayer();
    releaseAllInputs();
    if (!isBinjgb) document.querySelectorAll("[data-btn].pressed").forEach((el) => el.classList.remove("pressed"));
  }

  // Stage for targets with no browser core: the recorded QA clip (or contact sheet) and the ROM download.
  function showClipStage(sc) {
    ++loadToken; // a slow load for the previous cartridge must not boot over this stage
    stopEmulator();
    setOverlay("");
    setSnesOverlay("");
    clipMedia.replaceChildren();
    if (sc.clip_url) {
      const video = document.createElement("video");
      video.id = "clip-video";
      video.controls = true;
      video.playsInline = true;
      video.muted = true;
      video.loop = true;
      video.preload = "metadata";
      video.setAttribute("aria-label", "Recorded QA clip of " + sc.title);
      video.src = "./" + encodeURI(sc.clip_url);
      clipMedia.appendChild(video);
    } else if (sc.contact_sheet_url) {
      const img = document.createElement("img");
      img.id = "clip-sheet";
      img.alt = "QA contact sheet for " + sc.title;
      img.src = "./" + encodeURI(sc.contact_sheet_url);
      clipMedia.appendChild(img);
    }
  }

  function setSnesOverlay(text) {
    snesOverlay.textContent = text || "";
    snesOverlay.classList.toggle("hidden", !text);
  }

  async function fetchRom(sc) {
    const resp = await fetch("./" + sc.rom_url);
    if (!resp.ok) throw new Error("ROM HTTP " + resp.status);
    return resp.arrayBuffer();
  }

  async function bootSnes(sc) {
    const token = ++loadToken;
    stopEmulator();
    setSnesOverlay("Booting " + sc.title + "...");
    try {
      const buf = await fetchRom(sc);
      if (token !== loadToken) return;
      const policy = getDisplayPolicy(currentShowcase || sc);
      const player = await DmkSnes.start({
        canvas: snesCanvas,
        isCurrent: () => token === loadToken,
        slug: sc.slug,
        getAudioContext: () => (audioEnabled ? audioCtx : null),
        scaleMode: policy.allow_zoom ? zoomPref : 1,
        maxScale: policy.allow_zoom ? policy.max_integer_scale : 1,
      }, buf);
      if (!player) return; // superseded during WASM initialization
      if (token !== loadToken) {
        player.destroy();
        return;
      }
      snesPlayer = player;
      const livePolicy = getDisplayPolicy(currentShowcase || sc);
      player.setScaleMode(livePolicy.allow_zoom ? zoomPref : 1, livePolicy.allow_zoom ? livePolicy.max_integer_scale : 1);
      btnPause.textContent = "Pause";
      setSnesOverlay("");
    } catch (err) {
      if (token === loadToken) {
        console.error(err);
        setSnesOverlay("Failed to start: " + err.message);
      }
    }
  }

  // The source may be a pending network/file read or the buffer retained for Reset.
  async function bootRomBuffer(source, label) {
    const token = ++loadToken;
    stopEmulator();
    currentRomBuffer = null;
    activeCartLabel.textContent = label.replace(/\s*\([^)]*\)\s*$/, "").trim().toUpperCase();
    setOverlay("Booting " + label + "...");
    try {
      const romBuffer = await source;
      if (token !== loadToken) return;
      const mod = binjgbModule || await Binjgb({ locateFile: (file) => "./vendor/" + file });
      if (token !== loadToken) return;
      binjgbModule = mod;
      emulator = new DmkEmulator(mod, romBuffer);
      if (!cgbMode) emulator.setPalette(PALETTES[paletteIndex].id);
      // Paint the LCD before the first animation frame arrives.
      emulator.runUntil(emulator.ticks + CPU_TICKS_PER_SECOND / 30);
      emulator.start();
      fitGbCanvas();
      currentRomBuffer = romBuffer;
      currentRomName = label;
      btnPause.textContent = "Pause";
      setOverlay("");
    } catch (err) {
      if (token !== loadToken) return;
      stopEmulator();
      setOverlay("Failed to start: " + err.message);
    }
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderInspector(sc) {
    document.getElementById("meta-eyebrow").textContent =
      `${sc.target_name} (${sc.target_era}) · ${sc.source_kind.toUpperCase()} DEMAKE`;
    document.getElementById("meta-title").textContent = sc.title;
    document.getElementById("meta-pitch").textContent = sc.pitch;
    const romLimit = sc.max_rom_kb ?? 0;
    const romSize = Number.isFinite(sc.rom_bytes) ? `${(sc.rom_bytes / 1024).toFixed(1)} KB` : "—";
    document.getElementById("meta-rom-badge").textContent = romLimit > 0 ? `${romSize} / ${romLimit} KB` : romSize;

    const summary = sc.summary || {};
    const counts = summary.dispositions || {};
    document.getElementById("stat-strip").innerHTML = `
      <span class="stat-pill stat-keep">Keep: ${counts.keep ?? 0}</span>
      <span class="stat-pill stat-compress">Compress: ${counts.compress ?? 0}</span>
      <span class="stat-pill stat-substitute">Substitute: ${counts.substitute ?? 0}</span>
      <span class="stat-pill stat-drop">Drop: ${counts.drop ?? 0}</span>
    `;

    renderCutSheetPanel(sc);
    renderControlsPanel(sc);
    renderQaPanel(sc);
  }

  function renderCutSheetPanel(sc) {
    const el = document.getElementById("panel-cutsheet");
    const actions = ["all", "keep", "compress", "substitute", "drop"];
    const dispositions = sc.dispositions || [];
    const filtered = filterAction === "all"
      ? dispositions
      : dispositions.filter((d) => d.action === filterAction);

    const chips = actions.map((a) => {
      const label = a === "all" ? `All (${dispositions.length})` : a.toUpperCase();
      return `<button type="button" class="filter-chip ${filterAction === a ? "active" : ""}" data-filter="${a}">${label}</button>`;
    }).join("");

    const items = filtered.map((d) => {
      const caps = (d.requires || []).map((c) => `<span class="cap-tag">requires:${escapeHtml(c)}</span>`).join("");
      const rep = d.era_replacement
        ? `<div class="disp-replace"><strong>Retro form:</strong> ${escapeHtml(d.era_replacement)}</div>`
        : "";
      return `
        <article class="disp-item action-${d.action}">
          <div class="disp-head">
            <span class="disp-name">${escapeHtml(d.feature_name)}</span>
            <span class="action-badge ${d.action}">${d.action}</span>
          </div>
          ${rep}
          <p class="disp-rationale">${escapeHtml(d.rationale)}</p>
          ${caps ? `<div class="cap-row">${caps}</div>` : ""}
        </article>
      `;
    }).join("");

    el.innerHTML = `<div class="filter-row">${chips}</div><div class="disp-list">${items}</div>`;
    el.querySelectorAll("[data-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        filterAction = btn.dataset.filter;
        renderCutSheetPanel(sc);
      });
    });
  }

  function renderControlsPanel(sc) {
    if (!sc) return;
    const hw = sc.hardware || {};
    const disp = sc.display || { width: 160, height: 144, max_colors: 4 };
    const el = document.getElementById("panel-controls");
    const rows = (sc.controls || []).map((c) => {
      const kind = ["button", "key", "pointer", "text"].find((k) => c[k] !== undefined);
      const val = kind ? c[kind] : "—";
      return `
      <tr>
        <td><code>${escapeHtml(val)}</code></td>
        <td>${escapeHtml(kind || "—")}</td>
        <td>${escapeHtml(c.action || "")}</td>
      </tr>
    `;
    }).join("");
    const loopItems = (sc.core_loop || []).map((s) => `<li>${escapeHtml(s)}</li>`).join("");
    const isTextGrid = disp.ui_paradigm === "text_grid" || disp.ui_paradigm === "block_form";
    const hasCharset = isTextGrid || disp.ui_paradigm === "line_printer";
    const detail = hasCharset && disp.charset ? ` title="Character set: ${escapeHtml(disp.charset)}"` : "";
    let resolution = disp.ui_paradigm || "text";
    if (disp.width && disp.height) resolution = `${disp.width}×${disp.height}`;
    else if (disp.columns && disp.rows) resolution = `${disp.columns}×${disp.rows} chars`;
    else if (disp.columns) resolution = `${disp.columns} cols`;
    else if (Array.isArray(disp.segments)) resolution = `${disp.segments.length} segments`;
    const colorText = disp.max_colors == null ? "" : ` · ${disp.max_colors} ${disp.max_colors > 4 ? "colours" : "shades"}`;
    // Format labels as text, then escape each dynamic field before insertion into the existing template.
    const persistence = disp.ui_paradigm === "vector" && disp.persistence ? ` · ${disp.persistence}` : "";
    const displayText = escapeHtml(resolution + persistence + colorText);
    const cpuText = hw.cpu ? escapeHtml(hw.cpu) : "Not specified";
    const audioText = hw.audio_channels != null
      ? `${escapeHtml(hw.audio_channels)} audio channel(s)`
      : "—";
    el.innerHTML = `
      <div class="spec-grid">
        <div class="spec-box"><div class="spec-k">CPU</div><div class="spec-v">${cpuText}</div></div>
        <div class="spec-box"><div class="spec-k">Display</div><div class="spec-v"${detail}>${displayText}</div></div>
        <div class="spec-box"><div class="spec-k">RAM / ROM</div><div class="spec-v">${escapeHtml(hw.ram_kb ?? "—")} KB RAM / ${escapeHtml(sc.max_rom_kb ?? "—")} KB ROM</div></div>
        <div class="spec-box"><div class="spec-k">Audio</div><div class="spec-v">${audioText}</div></div>
      </div>
      <h3 class="section-h3">Control Mapping</h3>
      <table class="ctrl-table">
        <thead><tr><th>Input</th><th>Type</th><th>Action</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
      <h3 class="section-h3">Modern Core Loop</h3>
      <ol class="loop-list">${loopItems}</ol>
    `;
  }

  function renderQaPanel(sc) {
    const el = document.getElementById("panel-qa");
    const qa = sc.qa;
    const pills = qa
      ? `
        <div class="qa-banner">
          <span class="qa-pill">${qa.ok ? "QA PASS" : "QA FAIL"}</span>
          <span class="qa-pill">${qa.frame_count} Frames Captured</span>
          <span class="qa-pill">Non-Blank: ${qa.any_non_blank}</span>
          <span class="qa-pill">Motion: ${qa.any_motion}</span>
        </div>
      `
      : "";
    const img = sc.contact_sheet_url
      ? `<img class="qa-sheet" src="./${encodeURI(sc.contact_sheet_url)}" alt="Mesen2 headless QA contact sheet for ${escapeHtml(sc.title)}" />`
      : `<p class="pitch">No contact sheet bundled for this showcase.</p>`;
    el.innerHTML = `${pills}${img}`;
  }

  async function selectShowcase(slug) {
    const sc = manifest.showcases.find((s) => s.slug === slug) || manifest.showcases[0];
    if (!sc) return;
    currentShowcase = sc;
    filterAction = "all";
    cartTabsEl.querySelectorAll(".cart-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.slug === sc.slug);
    });
    renderInspector(sc);
    const player = playerFor(sc);
    const isSnes = player === "lakesnes";
    if (sc.help_cards_url) {
      btnHelpCard.href = "./" + encodeURI(sc.help_cards_url);
      btnHelpCard.classList.remove("hidden");
    } else {
      btnHelpCard.classList.add("hidden");
      btnHelpCard.href = "#";
    }
    applyMode(player, sc.target_id === "gbc" || sc.rom_ext === ".gbc");
    currentRomBuffer = null; // nothing for Reset to reboot until this cartridge has loaded
    // A selection owns its tab, URL and download immediately, even while the ROM is in flight.
    const extension = sc.rom_ext || (isSnes ? ".sfc" : player === "none" ? "ROM" : cgbMode ? ".gbc" : ".gb");
    btnDownload.href = "./" + sc.rom_url;
    btnDownload.download = sc.rom_filename;
    btnDownload.textContent = "Download " + extension;
    btnDownload.style.display = "inline-flex";
    if (window.location.hash !== "#" + sc.slug) history.replaceState(null, "", "#" + sc.slug);
    if (player === "none") {
      showClipStage(sc);
    } else if (isSnes) {
      setOverlay("");
      snesCartLabel.textContent = sc.title.replace(/\s*\([^)]*\)\s*$/, "").toUpperCase();
      await bootSnes(sc);
    } else {
      setSnesOverlay("");
      await bootRomBuffer(fetchRom(sc), sc.title);
    }
  }

  function resetCurrent() {
    if (playerMode === "none") return; // no emulator on this stage; never resurrect a previous one
    if (snesMode) {
      if (snesPlayer) snesPlayer.reset(); // still loading: nothing to reset, and never boot the old Game Boy
    } else if (currentRomBuffer) {
      bootRomBuffer(currentRomBuffer, currentRomName);
    }
  }

  const GB_BUTTONS = ["up", "down", "left", "right", "a", "b", "start", "select"];
  const gbKeyCodes = new Map();
  const gbQaHeld = new Set();
  const gbActivePointers = new Map();
  const snesActivePointers = new Map();

  function syncGbButton(btnName) {
    const pressed = [...gbKeyCodes.values()].includes(btnName) || gbQaHeld.has(btnName)
      || [...gbActivePointers.values()].some((p) => p.btn === btnName);
    if (emulator) emulator.setButton(btnName, pressed);
    document.querySelectorAll(`[data-btn="${btnName}"]`).forEach((el) => el.classList.toggle("pressed", pressed));
  }

  function syncSnesButton(btnName) {
    const pressed = [...snesActivePointers.values()].some((p) => p.btn === btnName);
    if (snesPlayer) snesPlayer.setButton(btnName, pressed);
    document.querySelectorAll(`[data-snes-btn="${btnName}"]`).forEach((el) => el.classList.toggle("pressed", pressed));
  }

  function setVirtualButton(btnName, pressed) {
    if (pressed) gbQaHeld.add(btnName); else gbQaHeld.delete(btnName);
    syncGbButton(btnName);
  }

  function releaseAllInputs() {
    gbKeyCodes.clear(); gbQaHeld.clear(); gbActivePointers.clear(); snesActivePointers.clear();
    document.querySelectorAll("[data-btn].pressed, [data-snes-btn].pressed").forEach((el) => el.classList.remove("pressed"));
    for (const btn of GB_BUTTONS) if (emulator) emulator.setButton(btn, false);
    if (snesPlayer) snesPlayer.releaseAllButtons();
  }

  /* Touch-pad hide / SNES pause: drop only touch ownership, preserving any held
     keyboard or gamepad input. Pointer entries are cleared so a still-down finger
     cannot re-latch via pointermove after the pad hides. */
  function releaseSnesTouchOnly() {
    if (!snesActivePointers.size && !document.querySelectorAll("[data-snes-btn].pressed").length) return;
    snesActivePointers.clear();
    document.querySelectorAll("[data-snes-btn].pressed").forEach((el) => el.classList.remove("pressed"));
    if (snesPlayer) snesPlayer.releaseTouchButtons();
  }

  function bindPadPointer(el, isSnes) {
    el.addEventListener("pointerdown", (ev) => {
      ev.preventDefault();
      if (audioEnabled) ensureAudioContext();
      const hitBtn = ev.target && ev.target.closest ? ev.target.closest(isSnes ? "[data-snes-btn]" : "[data-btn]") : null;
      const btnName = hitBtn ? (isSnes ? hitBtn.dataset.snesBtn : hitBtn.dataset.btn) : null;
      const dpadEl = el.classList.contains("dpad") || el.classList.contains("snes-dpad") ? el
        : (el.closest ? el.closest(".dpad, .snes-dpad") : null);
      const entry = { btn: btnName, dpadEl };
      (isSnes ? snesActivePointers : gbActivePointers).set(ev.pointerId, entry);
      if (btnName) (isSnes ? syncSnesButton : syncGbButton)(btnName);
    });
  }
  // Bind each element once: standalone buttons (outside a d-pad) and the d-pad
  // containers themselves. Binding a d-pad button AND its container would run the
  // handler twice for a single press.
  const bindStandalone = (selector, isSnes) => document.querySelectorAll(selector).forEach((el) => {
    const container = el.closest ? el.closest(".dpad, .snes-dpad") : null;
    if (!container) bindPadPointer(el, isSnes);
  });
  bindStandalone("[data-btn]", false);
  document.querySelectorAll(".dpad").forEach((el) => bindPadPointer(el, false));
  bindStandalone("[data-snes-btn]", true);
  document.querySelectorAll(".snes-dpad").forEach((el) => bindPadPointer(el, true));

  window.addEventListener("pointermove", (ev) => {
    for (const [store, isSnes] of [[gbActivePointers, false], [snesActivePointers, true]]) {
      const entry = store.get(ev.pointerId);
      if (!entry || !entry.dpadEl) continue;
      const hit = document.elementFromPoint(ev.clientX, ev.clientY);
      const targetBtn = hit && hit.closest ? hit.closest(isSnes ? "[data-snes-btn]" : "[data-btn]") : null;
      const prev = entry.btn;
      const next = (targetBtn && entry.dpadEl.contains(targetBtn))
        ? (isSnes ? targetBtn.dataset.snesBtn : targetBtn.dataset.btn) : null;
      if (next !== prev) {
        entry.btn = next;
        if (prev) (isSnes ? syncSnesButton : syncGbButton)(prev);
        if (next) (isSnes ? syncSnesButton : syncGbButton)(next);
      }
    }
  });
  const releasePointer = (ev) => {
    for (const [store, isSnes] of [[gbActivePointers, false], [snesActivePointers, true]]) {
      const entry = store.get(ev.pointerId);
      if (!entry) continue;
      store.delete(ev.pointerId);
      if (entry.btn) (isSnes ? syncSnesButton : syncGbButton)(entry.btn);
    }
  };
  window.addEventListener("pointerup", releasePointer);
  window.addEventListener("pointercancel", releasePointer);

  const EXCLUDED_CONTROL = 'input, textarea, select, button, a[href], [contenteditable], [role="button"], [role="tab"], [tabindex]:not(#gb-canvas):not(#snes-canvas)';
  function inExcludedControl(ev) {
    const target = ev.target;
    if (!target) return false;
    if (target === canvas || target === snesCanvas) return false;
    return Boolean(typeof target.closest === "function" && target.closest(EXCLUDED_CONTROL));
  }
  function clearHeldInputs() { releaseAllInputs(); }
  function isGameSurface(ev) {
    return ev.target === canvas || ev.target === snesCanvas
      || ev.target === document.body || ev.target === document.documentElement
      || ev.target === document;
  }
  for (const surface of [canvas, snesCanvas]) {
    surface.addEventListener("pointerdown", () => surface.focus());
    surface.addEventListener("blur", releaseAllInputs);
  }
  window.addEventListener("keydown", (ev) => {
    // Escape clears the hub wiki search whenever its results are open,
    // whether or not the input still holds focus.
    if (ev.code === "Escape") {
      const searchInput = document.getElementById("hub-wiki-search-input");
      const resultsEl = document.getElementById("hub-wiki-search-results");
      if (searchInput && resultsEl && resultsEl.children.length) {
        searchInput.value = "";
        searchInput.dispatchEvent(new Event("input", { bubbles: true }));
        if (document.activeElement === searchInput) searchInput.blur();
        // A focused game canvas must release its held inputs on Escape too:
        // clearing the search must not swallow the input release.
        const active = document.activeElement;
        if (active === canvas || active === snesCanvas) { active.blur(); releaseAllInputs(); }
        return;
      }
    }
    if (inExcludedControl(ev)) return;
    if (ev.code === "Escape") {
      const active = document.activeElement;
      if (active === canvas || active === snesCanvas) { active.blur(); releaseAllInputs(); }
      return;
    }
    if (ev.code === "KeyR" && !ev.metaKey && !ev.ctrlKey && isGameSurface(ev)) { resetCurrent(); return; }
    if (snesMode || playerMode === "none") return;
    if (!isGameSurface(ev)) return;
    const btnName = ev.code === "Tab" ? (document.activeElement === canvas ? "select" : undefined) : KEY_TO_BTN[ev.code];
    if (!btnName) return;
    ev.preventDefault();
    // Autorepeat must not re-register ownership that blur/hide/Escape cleared.
    if (ev.repeat) return;
    if (audioEnabled) ensureAudioContext();
    gbKeyCodes.set(ev.code, btnName);
    syncGbButton(btnName);
  });
  window.addEventListener("keyup", (ev) => {
    const btnName = gbKeyCodes.get(ev.code);
    if (btnName) { gbKeyCodes.delete(ev.code); syncGbButton(btnName); }
  });
  window.addEventListener("blur", releaseAllInputs);
  document.addEventListener("visibilitychange", () => { if (document.hidden) releaseAllInputs(); });

  // Inspector tabs
  document.querySelectorAll(".tab-btn").forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.dataset.tab;
      document.querySelectorAll(".tab-btn").forEach((t) => {
        const active = t.dataset.tab === target;
        t.classList.toggle("active", active);
        t.setAttribute("aria-selected", String(active));
      });
      document.querySelectorAll(".tab-panel").forEach((p) => {
        p.classList.toggle("active", p.id === "panel-" + target);
      });
    });
  });

  // Toolbar controls
  btnAudio.addEventListener("click", () => {
    audioEnabled = !audioEnabled;
    if (audioEnabled) ensureAudioContext();
    btnAudio.setAttribute("aria-pressed", String(audioEnabled));
    btnAudio.textContent = audioEnabled ? "Sound: On" : "Sound: Off";
  });

  btnPalette.addEventListener("click", () => {
    const prev = PALETTES[paletteIndex];
    paletteIndex = (paletteIndex + 1) % PALETTES.length;
    const pal = PALETTES[paletteIndex];
    btnPalette.textContent = "Palette: " + pal.name;
    if (emulator) {
      emulator.setPalette(pal.id);
      emulator.recolour(prev.shades, pal.shades);
      emulator.blitFrame();
    }
  });

  btnPause.addEventListener("click", () => {
    if (snesPlayer) {
      const nextSnes = !snesPlayer.paused;
      if (nextSnes) releaseSnesTouchOnly(); // drop touch ownership before the loop stops
      snesPlayer.setPaused(nextSnes);
      btnPause.textContent = nextSnes ? "Resume" : "Pause";
      return;
    }
    if (!emulator) return;
    const next = !emulator.paused;
    if (next) releaseAllInputs(); // release effective inputs, not just highlights
    emulator.setPaused(next);
    btnPause.textContent = next ? "Resume" : "Pause";
  });

  btnReset.addEventListener("click", resetCurrent);

  function syncTheater() {
    const enabled = Boolean(theaterMode) && playerMode !== "none";
    workspace.classList.toggle("theater-mode", enabled);
    btnTheater.setAttribute("aria-pressed", String(enabled));
    btnTheater.textContent = enabled ? "Theater: On" : "Theater: Off";
  }

  function applyZoomOrTheater() {
    const policy = getDisplayPolicy(currentShowcase);
    syncTheater();
    if (snesPlayer) snesPlayer.setScaleMode(policy.allow_zoom ? zoomPref : 1, policy.allow_zoom ? policy.max_integer_scale : 1);
    else if (playerMode === "binjgb") fitGbCanvas();
  }

  btnZoom.addEventListener("click", () => {
    if (playerMode === "none") return;
    const policy = getDisplayPolicy(currentShowcase);
    if (!policy.allow_zoom) return;
    const cycle = ["auto", ...Array.from({ length: policy.max_integer_scale }, (_, i) => i + 1), "fit"];
    const idx = cycle.indexOf(zoomPref);
    zoomPref = cycle[(idx + 1) % cycle.length];
    if (typeof zoomPref === "number" && zoomPref >= 3 && !theaterMode && window.innerWidth > 920) theaterMode = true;
    syncZoomButton(policy);
    applyZoomOrTheater();
  });

  btnCrt.addEventListener("click", () => {
    if (!snesMode || playerMode === "none") return;
    crtEnabled = !crtEnabled;
    snesStage.dataset.crt = crtEnabled ? "subtle" : "off";
    btnCrt.textContent = crtEnabled ? "CRT: Subtle" : "CRT: Off";
    btnCrt.setAttribute("aria-pressed", String(crtEnabled));
  });

  if (btnKeysHelp) btnKeysHelp.addEventListener("click", () => {
    if (playerMode === "none") return;
    keysOpen = !keysOpen;
    consoleCol.dataset.keysOpen = String(keysOpen);
    btnKeysHelp.setAttribute("aria-expanded", String(keysOpen));
  });

  if (btnTouchPad) btnTouchPad.addEventListener("click", () => {
    if (!snesMode || playerMode === "none") return;
    touchPadMode = touchPadMode === "auto" ? "on" : touchPadMode === "on" ? "off" : "auto";
    snesStage.dataset.touchPad = touchPadMode;
    btnTouchPad.textContent = "Touch Pad: " + touchPadMode[0].toUpperCase() + touchPadMode.slice(1);
    // Hiding the pad (Off, or Auto on a wide non-touch viewport) releases touch
    // input in the core immediately, without touching keyboard/gamepad ownership.
    if (touchPadMode !== "on") releaseSnesTouchOnly();
  });

  btnTheater.addEventListener("click", () => {
    if (playerMode === "none") return;
    const policy = getDisplayPolicy(currentShowcase);
    theaterMode = !theaterMode;
    if (!theaterMode && typeof zoomPref === "number" && zoomPref >= 3) zoomPref = "auto";
    syncZoomButton(policy);
    applyZoomOrTheater();
  });

  function refitPlayer() {
    if (playerMode === "binjgb") fitGbCanvas();
    else if (playerMode === "lakesnes" && snesPlayer) snesPlayer.onResize();
  }
  // The SNES player registers and releases its own resize and orientation listeners.
  const refitHandheld = () => { if (playerMode === "binjgb") fitGbCanvas(); };
  window.addEventListener("resize", refitHandheld);
  window.addEventListener("orientationchange", refitHandheld);

  // A grid or bezel change need not resize the window. Observe the two permanent
  // hosts, not player instances, and ignore height changes caused by fitting.
  if (window.ResizeObserver) {
    const widths = new WeakMap();
    const observer = new ResizeObserver((entries) => {
      let changed = false;
      for (const { target, contentRect } of entries) {
        if (widths.get(target) === contentRect.width) continue;
        widths.set(target, contentRect.width);
        if (contentRect.width > 0) changed = true;
      }
      if (changed) requestAnimationFrame(refitPlayer);
    });
    observer.observe(canvas.parentElement);
    observer.observe(snesCanvas.parentElement);
  }

  // Moving the window between displays can change DPR without a CSS resize.
  function watchResolution() {
    if (!window.matchMedia) return;
    const resolution = window.matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`);
    resolution.addEventListener("change", () => {
      refitPlayer();
      watchResolution();
    }, { once: true });
  }
  watchResolution();

  // Custom .gb upload & drag-drop
  function loadUserRomFile(file) {
    currentShowcase = null;
    applyMode("binjgb", /\.gbc$/i.test(file.name), null);
    setSnesOverlay("");
    btnHelpCard.classList.add("hidden");
    btnHelpCard.href = "#";
    cartTabsEl.querySelectorAll(".cart-btn").forEach((b) => b.classList.remove("active"));
    btnDownload.style.display = "none";
    btnDownload.removeAttribute("href");
    btnDownload.removeAttribute("download");
    if (window.location.hash) history.replaceState(null, "", window.location.pathname + window.location.search);
    return bootRomBuffer(file.arrayBuffer(), file.name);
  }

  romUpload.addEventListener("change", (ev) => {
    const file = ev.target.files && ev.target.files[0];
    if (file) loadUserRomFile(file);
  });

  dropZone.addEventListener("dragover", (ev) => {
    ev.preventDefault();
    dropZone.classList.add("drag-over");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("drag-over"));
  dropZone.addEventListener("drop", (ev) => {
    ev.preventDefault();
    dropZone.classList.remove("drag-over");
    const file = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0];
    if (file) loadUserRomFile(file);
  });

  function parseShowcaseHash(hash) {
    const raw = String(hash || "").replace(/^#/, "");
    if (!raw) return null;
    const named = /^showcase=([a-z0-9-]+)$/i.exec(raw);
    return named ? named[1] : raw;
  }

  function onHashChange() {
    if (!window.location.hash) return; // a cleared hash means local-ROM unload: leave it alone
    const slug = parseShowcaseHash(window.location.hash);
    if (!slug || !manifest) return;
    const found = manifest.showcases.find((sc) => sc.slug === slug)
      || manifest.showcases[0];
    if (found && found.slug !== (currentShowcase && currentShowcase.slug)) selectShowcase(found.slug);
  }
  window.addEventListener("hashchange", onHashChange);

  // Expose lightweight introspection for browser QA
  window.__dmkShowcase = {
    get state() {
      return {
        slug: currentShowcase ? currentShowcase.slug : null,
        frames: snesPlayer ? snesPlayer.frames : frameCounter,
        palette: PALETTES[paletteIndex].name,
        backend: snesPlayer ? "snes" : emulator ? "gb" : playerMode === "none" ? "none" : null,
        player: playerMode,
        ready: Boolean(emulator || snesPlayer),
        gbButtons: [...new Set(gbKeyCodes.values())].sort(),
        snesKeyMask: snesPlayer ? snesPlayer.keyMask : 0,
        shell: getDisplayPolicy(currentShowcase).shell,
        allowZoom: Boolean(getDisplayPolicy(currentShowcase).allow_zoom),
        zoom: getDisplayPolicy(currentShowcase).allow_zoom ? zoomPref : 1,
        theater: theaterMode,
        crt: snesMode && crtEnabled ? "subtle" : "off",
        touchPad: touchPadMode,
      };
    },
    selectShowcase,
    computeCanvasFit,
    pressButton(name, ms = 120) {
      setVirtualButton(name, true);
      return new Promise((resolve) => {
        setTimeout(() => {
          setVirtualButton(name, false);
          resolve();
        }, ms);
      });
    },
  };

  async function init() {
    try {
      const resp = await fetch("./manifest.json");
      if (!resp.ok) throw new Error("manifest.json HTTP " + resp.status);
      manifest = await resp.json();
      cartTabsEl.innerHTML = manifest.showcases.map((sc) => `
        <button type="button" class="cart-btn" data-slug="${escapeHtml(sc.slug)}">
          <span>${escapeHtml(sc.title)}</span>
          <span class="cart-tag">${escapeHtml(sc.source_kind)}</span>
        </button>
      `).join("");
      cartTabsEl.querySelectorAll(".cart-btn").forEach((btn) => {
        btn.addEventListener("click", () => selectShowcase(btn.dataset.slug));
      });
      const initialSlug = parseShowcaseHash(window.location.hash);
      if (!loadToken) await selectShowcase(initialSlug); // an early local upload wins
    } catch (err) {
      console.error(err);
      setOverlay("Boot error: " + err.message);
    }
  }

  init();
})();
