// Worklet input is mono. The untouched output stays silent.
class RadarRecorder extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frames = new Float32Array(4096);
    this.used = 0;
    this.recording = true;
    this.port.onmessage = ({ data }) => {
      if (data !== "stop") return;
      this.recording = false;
      this.flush();
      this.port.postMessage(null);
    };
  }
  flush() {
    if (this.used) {
      const data = this.frames.slice(0, this.used);
      this.port.postMessage(data, [data.buffer]);
      this.used = 0;
    }
  }
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (this.recording && channel) {
      let offset = 0;
      while (offset < channel.length) {
        const n = Math.min(
          this.frames.length - this.used,
          channel.length - offset,
        );
        this.frames.set(channel.subarray(offset, offset + n), this.used);
        offset += n;
        this.used += n;
        if (this.used === this.frames.length) this.flush();
      }
    }
    return this.recording;
  }
}
registerProcessor("radar-recorder", RadarRecorder);
