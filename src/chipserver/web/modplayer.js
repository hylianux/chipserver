// Plays tracker modules in the browser with libopenmpt's WebAssembly build: no server CPU.
// The page renders about a second ahead with libopenmpt (100×+ realtime) and hands the chunks to
// an AudioWorklet (mod-worklet.js), which plays them and reports its position. Seeking is instant.

const BASE = new URL("vendor/libopenmpt/", import.meta.url);
const CHUNK = 8192;           // frames per render call
const AHEAD = 1.0;            // seconds kept rendered ahead of playback

let libPromise = null;
let memory = null;

// libopenmpt.js is an Emscripten classic script that reads its settings from a global
// `libopenmpt` object. It doesn't export its heap, so we instantiate the wasm ourselves
// (instantiateWasm) and keep the instance's memory.
function loadLibrary() {
  if (libPromise) return libPromise;
  libPromise = new Promise((resolve, reject) => {
    window.libopenmpt = {
      locateFile: (p) => new URL(p, BASE).href,
      instantiateWasm(imports, done) {
        fetch(new URL("libopenmpt.wasm", BASE))
          .then((r) => { if (!r.ok) throw new Error(`libopenmpt.wasm: HTTP ${r.status}`); return r.arrayBuffer(); })
          .then((bytes) => WebAssembly.instantiate(bytes, imports))
          .then(({ instance }) => {
            memory = Object.values(instance.exports).find((v) => v instanceof WebAssembly.Memory);
            done(instance);
          })
          .catch(reject);
        return {};
      },
      onRuntimeInitialized() { resolve(window.libopenmpt); },
      onAbort: (what) => reject(new Error(`libopenmpt aborted: ${what}`)),
      print: () => {},
      printErr: () => {},
    };
    const s = document.createElement("script");
    s.src = new URL("libopenmpt.js", BASE).href;
    s.onerror = () => reject(new Error("libopenmpt.js failed to load"));
    document.head.append(s);
  });
  libPromise.catch(() => { libPromise = null; });
  return libPromise;
}

export const supported = typeof AudioWorkletNode !== "undefined" && typeof WebAssembly !== "undefined";

export class ModPlayer {
  constructor() {
    this.M = null;
    this.ctx = null;
    this.mod = 0;
    this.gen = 0;
    this.base = 0;            // song position (s) where the current generation started
    this.played = 0;          // frames the worklet has played in this generation
    this.posted = 0;          // frames sent to the worklet in this generation
    this.finished = false;    // libopenmpt reached the end of the song
    this.paused = true;
    this.duration = 0;
    this.volume = 1;
    this.onended = null;
  }

  async init() {
    if (this.ctx) return;
    this.M = await loadLibrary();
    const ctx = new AudioContext({ latencyHint: "playback" });
    await ctx.audioWorklet.addModule(new URL("mod-worklet.js", import.meta.url));
    this.node = new AudioWorkletNode(ctx, "mod-queue", { numberOfInputs: 0, outputChannelCount: [2] });
    // modules can peak above full scale; a fast limiter keeps that from clipping
    this.limiter = new DynamicsCompressorNode(ctx, { threshold: -1, knee: 0, ratio: 20, attack: 0.002, release: 0.1 });
    this.gain = new GainNode(ctx, { gain: this.volume });
    this.node.connect(this.limiter).connect(this.gain).connect(ctx.destination);
    this.node.port.onmessage = ({ data }) => this.message(data);
    this.L = this.M._malloc(CHUNK * 4);
    this.R = this.M._malloc(CHUNK * 4);
    this.ctx = ctx;
  }

  async load(bytes, subsong = 0, startAt = 0) {
    await this.init();
    this.unload();
    const M = this.M;
    const data = new Uint8Array(bytes);
    const p = M._malloc(data.length);
    new Uint8Array(memory.buffer).set(data, p);
    const mod = M._openmpt_module_create_from_memory2(p, data.length, 0, 0, 0, 0, 0, 0, 0);
    M._free(p);
    if (!mod) throw new Error("libopenmpt could not open this file");
    this.mod = mod;
    if (subsong >= 0 && subsong < M._openmpt_module_get_num_subsongs(mod)) M._openmpt_module_select_subsong(mod, subsong);
    M._openmpt_module_set_repeat_count(mod, 0);
    this.duration = M._openmpt_module_get_duration_seconds(mod);
    this.seek(startAt);
  }

  unload() {
    if (this.mod) this.M._openmpt_module_destroy(this.mod);
    this.mod = 0;
    this.gen++;
    this.node?.port.postMessage({ type: "flush", gen: this.gen });
  }

  seek(t) {
    if (!this.mod) return;
    this.base = this.M._openmpt_module_set_position_seconds(this.mod, Math.max(0, t));
    this.gen++;
    this.played = this.posted = 0;
    this.finished = false;
    this.node.port.postMessage({ type: "flush", gen: this.gen });
    this.fill();
  }

  fill() {
    if (!this.mod || this.finished) return;
    const M = this.M, rate = this.ctx.sampleRate;
    while (this.posted - this.played < rate * AHEAD) {
      const n = M._openmpt_module_read_float_stereo(this.mod, rate, CHUNK, this.L, this.R);
      if (n <= 0) {
        this.finished = true;
        this.node.port.postMessage({ type: "end", gen: this.gen });
        return;
      }
      const l = new Float32Array(memory.buffer, this.L, n).slice();
      const r = new Float32Array(memory.buffer, this.R, n).slice();
      this.node.port.postMessage({ type: "chunk", gen: this.gen, l, r }, [l.buffer, r.buffer]);
      this.posted += n;
    }
  }

  message(m) {
    if (m.gen !== this.gen) return;            // from before the last seek or load
    if (m.type === "status") { this.played = m.played; this.fill(); }
    else if (m.type === "ended") this.onended?.();
  }

  position() { return this.mod ? this.base + this.played / this.ctx.sampleRate : 0; }

  async play() { this.paused = false; await this.ctx?.resume(); }
  async pause() { this.paused = true; await this.ctx?.suspend(); }
  stop() { this.unload(); this.pause(); }

  setVolume(v) {
    this.volume = Number(v);
    if (this.gain) this.gain.gain.value = this.volume;
  }
}
