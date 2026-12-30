const FRAME_SAMPLES = 320; // 16kHz 下 20ms

export class AudioCapture {
  constructor({ onFrame, onLevel }) {
    this.onFrame = onFrame;
    this.onLevel = onLevel;
    this.active = false;
    this.ctx = null;
    this.stream = null;
    this.node = null;
    this._starting = null;
    this._wanted = false;
    this._buffer = new Int16Array(FRAME_SAMPLES);
    this._filled = 0;
  }

  /** 连续快速按下时共用同一次打开，避免开出两路麦克风；打开途中 stop() 会在打开后立即释放。 */
  async start() {
    this._wanted = true;
    if (!this.active) {
      this._starting ??= this._open().finally(() => {
        this._starting = null;
      });
      await this._starting;
    }
    if (!this._wanted) this._release();
  }

  async _open() {
    try {
      await this._openStream();
    } catch (error) {
      this._release();
      throw error;
    }
  }

  async _openStream() {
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
    this._wanted = false;
    if (this.active) this._release();
  }

  _release() {
    this.active = false;
    if (this.node) {
      this.node.port.onmessage = null;
      this.node.disconnect();
    }
    this.stream?.getTracks().forEach((track) => track.stop());
    this.ctx?.close();
    this.node = this.stream = this.ctx = null;
    this._filled = 0;
  }
}
