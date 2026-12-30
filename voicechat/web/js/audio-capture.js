const FRAME_SAMPLES = 320; // 16kHz 下 20ms

export class AudioCapture {
  constructor({ onFrame, onLevel }) {
    this.onFrame = onFrame;
    this.onLevel = onLevel;
    this.active = false;
    this.ctx = null;
    this.stream = null;
    this.node = null;
    this._buffer = new Int16Array(FRAME_SAMPLES);
    this._filled = 0;
  }

  async start() {
    if (this.active) return;
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    this.ctx = new AudioContext({ sampleRate: 16000 });
    await this.ctx.audioWorklet.addModule('/static/js/pcm-worklet.js');
    this.node = new AudioWorkletNode(this.ctx, 'pcm-capture');
    this.node.port.onmessage = (event) => this._onChunk(new Int16Array(event.data));
    this.ctx.createMediaStreamSource(this.stream).connect(this.node);
    await this.ctx.resume();
    this.active = true;
  }

  _onChunk(chunk) {
    let offset = 0;
    while (offset < chunk.length) {
      const size = Math.min(FRAME_SAMPLES - this._filled, chunk.length - offset);
      this._buffer.set(chunk.subarray(offset, offset + size), this._filled);
      this._filled += size;
      offset += size;
      if (this._filled === FRAME_SAMPLES) {
        const frame = this._buffer.slice(0);
        let sum = 0;
        for (const sample of frame) sum += sample * sample;
        this.onLevel(Math.sqrt(sum / frame.length) / 32768);
        this.onFrame(frame.buffer);
        this._filled = 0;
      }
    }
  }

  stop() {
    if (!this.active) return;
    this.active = false;
    this.node.port.onmessage = null;
    this.node.disconnect();
    this.stream.getTracks().forEach((track) => track.stop());
    this.ctx.close();
    this._filled = 0;
  }
}
