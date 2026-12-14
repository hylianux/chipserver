// AudioWorklet side of the in-browser module player: plays the stereo chunks the page renders
// with libopenmpt, and reports how far it got. Silence while it waits for more (an underrun).

class ModQueue extends AudioWorkletProcessor {
  constructor() {
    super();
    this.reset(0);
    this.lastReport = 0;
    this.port.onmessage = ({ data: m }) => {
      if (m.type === "chunk" && m.gen === this.gen) this.chunks.push(m);
      else if (m.type === "flush") this.reset(m.gen);
      else if (m.type === "end" && m.gen === this.gen) this.done = true;
    };
  }

  reset(gen) {
    this.gen = gen;
    this.chunks = [];
    this.offset = 0;
    this.played = 0;
    this.done = false;
    this.endedSent = false;
  }

  process(_inputs, outputs) {
    const [L, R] = outputs[0];
    const n = L.length;
    let i = 0;
    while (i < n && this.chunks.length) {
      const c = this.chunks[0];
      const take = Math.min(n - i, c.l.length - this.offset);
      L.set(c.l.subarray(this.offset, this.offset + take), i);
      R.set(c.r.subarray(this.offset, this.offset + take), i);
      i += take;
      this.offset += take;
      if (this.offset >= c.l.length) { this.chunks.shift(); this.offset = 0; }
    }
    this.played += i;
    if (i < n && this.done && !this.chunks.length && !this.endedSent) {
      this.endedSent = true;
      this.port.postMessage({ type: "ended", gen: this.gen });
    }
    if (currentFrame - this.lastReport >= 2048) {
      this.lastReport = currentFrame;
      this.port.postMessage({ type: "status", gen: this.gen, played: this.played });
    }
    return true;
  }
}

registerProcessor("mod-queue", ModQueue);
