// Receives mono audio from an explicitly enabled microphone.
// Output remains silent; only short blocks are sent to the page.
class LiveMicTap extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Float32Array(1024);
    this.used = 0;
  }
  process(inputs, outputs) {
    const input = inputs[0]?.[0];
    for (const channel of outputs[0] || []) channel.fill(0);
    if (!input) return true;
    for (let i = 0; i < input.length; i++) {
      this.block[this.used++] = input[i];
      if (this.used === this.block.length) {
        const samples = this.block;
        this.port.postMessage(samples, [samples.buffer]);
        this.block = new Float32Array(1024);
        this.used = 0;
      }
    }
    return true;
  }
}
registerProcessor("live-mic-tap", LiveMicTap);
