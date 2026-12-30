const WINDOW = 0.02; // 分析窗 20ms
const SILENCE_FLOOR = 1e-4; // 低于 -80 dBFS 视为静音，不放大
const ONSET_THRESHOLD_DB = -32; // 相对峰值低于此值的窗口不参与稳态估计
const LEAD_SECONDS = 0.35; // 起始音量的补偿时长
const MAX_BOOST = 2.5; // 起始最多放大 2.5 倍（约 +8dB）
const RELEASE_SECONDS = 0.08; // 补偿结束后的回落时长
const SCHEDULE_LEAD = 0.05; // 提前 50ms 排程，避免起播时丢掉开头
const SENTENCE_PREFIX = 0.35; // PCM 流式起播前先攒 350ms，用来做起音补偿
const BATCH_SECONDS = 0.1; // 之后每次排程的最小批次
const FADE_SECONDS = 0.03; // 打断时淡出 30ms，直接掐断会有「啪」的一声
const BUFFER_AHEAD = 0.4; // 播放位置之前始终保持的余量：TTS 到达有抖动（实测停顿可达 0.3s），余量不足就会断音

/**
 * 分析音频的起音，算出把开头偏小的音量补到正常水平所需的增益曲线。
 * 只放大、不衰减，也不会裁掉任何采样；返回 null 表示整段都是静音。
 */
export function planCompensation(channels, sampleRate) {
  const frames = channels[0].length;
  const step = Math.max(1, Math.round(sampleRate * WINDOW));
  const winCount = Math.floor(frames / step);
  if (!winCount) return null;

  const rms = new Float32Array(winCount);
  for (let w = 0; w < winCount; w++) {
    let sum = 0;
    for (let i = w * step; i < (w + 1) * step; i++) {
      for (const channel of channels) sum += channel[i] * channel[i];
    }
    rms[w] = Math.sqrt(sum / (step * channels.length));
  }
  let peak = 0;
  for (const value of rms) if (value > peak) peak = value;
  const threshold = peak * Math.pow(10, ONSET_THRESHOLD_DB / 20);

  // 第一个非静音采样：补偿从这里开始，弱起的辅音也能被覆盖
  let onset = -1;
  for (let w = 0; w < winCount; w++) {
    if (rms[w] > SILENCE_FLOOR) {
      onset = w;
      break;
    }
  }
  if (onset < 0) return null;

  const active = Array.from(rms).filter((value) => value > threshold).sort((a, b) => a - b);
  const steady = active.length
    ? active[Math.min(active.length - 1, Math.floor(active.length * 0.75))]
    : peak;

  const leadEnd = Math.min(winCount, onset + Math.round(LEAD_SECONDS / WINDOW));
  const gains = new Float32Array(winCount).fill(1);
  for (let w = onset; w < leadEnd; w++) {
    if (rms[w] <= SILENCE_FLOOR) continue;
    gains[w] = Math.min(MAX_BOOST, Math.max(1, steady / rms[w]));
  }
  // 补偿结束后线性回落到正常音量
  const release = Math.max(1, Math.round(RELEASE_SECONDS / WINDOW));
  const tail = gains[leadEnd - 1];
  for (let k = 0; k < release; k++) {
    const w = leadEnd + k;
    if (w >= winCount) break;
    gains[w] = 1 + (tail - 1) * (1 - (k + 1) / release);
  }

  return { gains, onset, steady, step, winCount };
}

/** 按增益曲线处理音频：把起始偏小的音量补到正常水平，采样数量与内容都不变。 */
export function applyCompensation(ctx, audioBuffer) {
  const channels = [];
  for (let c = 0; c < audioBuffer.numberOfChannels; c++) channels.push(audioBuffer.getChannelData(c));
  const plan = planCompensation(channels, audioBuffer.sampleRate);
  if (!plan) return audioBuffer;

  const { gains, step, winCount } = plan;
  const frames = channels[0].length;
  const output = ctx.createBuffer(channels.length, frames, audioBuffer.sampleRate);
  for (let c = 0; c < channels.length; c++) {
    const source = channels[c];
    const target = output.getChannelData(c);
    for (let i = 0; i < frames; i++) {
      // 在相邻窗口中心之间线性插值，增益变化连续，不会有台阶和拉链噪声
      const pos = i / step - 0.5;
      const w0 = Math.min(winCount - 1, Math.max(0, Math.floor(pos)));
      const w1 = Math.min(winCount - 1, w0 + 1);
      const t = Math.min(1, Math.max(0, pos - w0));
      target[i] = source[i] * (gains[w0] + (gains[w1] - gains[w0]) * t);
    }
  }
  return output;
}

/** 用 Web Audio 播放，音频流常驻，避免每句话都重新起播导致开头音量偏低。 */
export class AudioPlayer {
  constructor() {
    this.ctx = null;
    this.queue = [];
    this.pumping = false;
    this.sources = [];
    this.nextStartTime = 0;
    this.generation = 0;
    this.sentence = null; // PCM 流式播放的句子状态
    this.output = null; // 当前这轮播放的总音量，打断后换新的
    this.analyser = null;
  }

  /** 在用户点击时调用：浏览器只允许在交互之后出声。 */
  unlock() {
    this._ensureContext();
  }

  /** 正在播放的音量（0~1），给界面动画用。 */
  get level() {
    if (!this.playing || !this.analyser) return 0;
    this.analyser.getFloatTimeDomainData(this._wave);
    let sum = 0;
    for (const sample of this._wave) sum += sample * sample;
    return Math.sqrt(sum / this._wave.length);
  }

  _ensureContext() {
    if (!this.ctx) {
      try {
        this.ctx = new AudioContext();
      } catch {
        return null;
      }
      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 1024;
      this._wave = new Float32Array(this.analyser.fftSize);
      this.analyser.connect(this.ctx.destination);
      const resume = () => {
        if (this.ctx?.state === 'suspended') this.ctx.resume().catch(() => {});
      };
      window.addEventListener('pointerdown', resume);
      window.addEventListener('keydown', resume);
    }
    if (this.ctx.state === 'suspended') this.ctx.resume().catch(() => {});
    return this.ctx;
  }

  get playing() {
    return Boolean(this.ctx) && this.nextStartTime > this.ctx.currentTime;
  }

  enqueue(arrayBuffer) {
    this.queue.push(arrayBuffer);
    this._pump();
  }

  /** 一句 PCM 音频开始（audio_start）：攒够 350ms 就起播，后续块随到随播。 */
  beginSentence(sampleRate) {
    this.sentence = { sampleRate, chunks: [], samples: 0, scheduled: false };
  }

  enqueuePcm(arrayBuffer) {
    const sentence = this.sentence;
    if (!sentence) return;
    const ints = new Int16Array(arrayBuffer);
    const samples = new Float32Array(ints.length);
    for (let i = 0; i < ints.length; i++) samples[i] = ints[i] / 32768;
    sentence.chunks.push(samples);
    sentence.samples += samples.length;
    this._drainSentence();
  }

  /** 到达的音频先攒着：余量低于 BUFFER_AHEAD 才补排一批，吸收 TTS 的到达抖动。 */
  _drainSentence() {
    const sentence = this.sentence;
    if (!sentence) return;
    if (!sentence.scheduled) {
      if (sentence.samples / sentence.sampleRate >= SENTENCE_PREFIX) this._flushSentencePrefix();
      return;
    }
    const ctx = this.ctx;
    if (!ctx || ctx.state !== 'running') return;
    const ahead = this.nextStartTime - ctx.currentTime;
    if (sentence.samples / sentence.sampleRate >= BATCH_SECONDS && ahead < BUFFER_AHEAD) {
      this._scheduleBatch();
    }
  }

  endSentence() {
    const sentence = this.sentence;
    if (!sentence) return;
    if (!sentence.scheduled) this._flushSentencePrefix();
    else if (sentence.samples) this._scheduleBatch(); // 句尾剩余不足一批也要排上
    this.sentence = null;
  }

  /** 把攒着的音频排成一块新的 AudioBuffer（起音补偿只作用于第一段前缀）。 */
  _scheduleBatch() {
    const sentence = this.sentence;
    if (!sentence.samples) return;
    const ctx = this._ensureContext();
    if (!ctx) return;
    const data = new Float32Array(sentence.samples);
    let offset = 0;
    for (const chunk of sentence.chunks) {
      data.set(chunk, offset);
      offset += chunk.length;
    }
    sentence.chunks = [];
    sentence.samples = 0;
    const buffer = ctx.createBuffer(1, data.length, sentence.sampleRate);
    buffer.getChannelData(0).set(data);
    this._startBuffer(buffer);
  }

  _flushSentencePrefix() {
    const sentence = this.sentence;
    sentence.scheduled = true;
    if (!sentence.samples) return;
    const ctx = this._ensureContext();
    if (!ctx) return;
    const data = new Float32Array(sentence.samples);
    let offset = 0;
    for (const chunk of sentence.chunks) {
      data.set(chunk, offset);
      offset += chunk.length;
    }
    sentence.chunks = [];
    sentence.samples = 0;
    const buffer = ctx.createBuffer(1, data.length, sentence.sampleRate);
    buffer.getChannelData(0).set(data);
    // 攒下的前 350ms 正好覆盖起音补偿窗口，在这里一次性处理
    this._startBuffer(applyCompensation(ctx, buffer));
  }

  _startBuffer(buffer) {
    const ctx = this.ctx;
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    if (!this.output) {
      this.output = ctx.createGain();
      this.output.connect(this.analyser);
    }
    source.connect(this.output);
    source.onended = () => {
      this.sources = this.sources.filter((item) => item !== source);
    };
    const startAt = Math.max(ctx.currentTime + SCHEDULE_LEAD, this.nextStartTime);
    source.start(startAt);
    this.nextStartTime = startAt + buffer.duration;
    this.sources.push(source);
  }

  async _pump() {
    if (this.pumping) return;
    this.pumping = true;
    const generation = this.generation;
    try {
      while (this.queue.length && generation === this.generation) {
        const buffer = this.queue.shift();
        const ctx = this._ensureContext();
        if (!ctx) {
          this.queue = [];
          break;
        }
        let audioBuffer;
        try {
          audioBuffer = await ctx.decodeAudioData(buffer);
        } catch {
          continue;
        }
        if (ctx.state !== 'running') continue; // 还没有用户交互，浏览器不放声
        if (generation !== this.generation) break;
        const prepared = applyCompensation(ctx, audioBuffer);
        this._startBuffer(prepared);
      }
    } catch {
      // 播放失败不影响后续对话
    } finally {
      this.pumping = false;
    }
  }

  stop() {
    this.generation++;
    this.queue = [];
    this.sentence = null;
    const now = this.ctx?.currentTime ?? 0;
    this.output?.gain.setTargetAtTime(0, now, FADE_SECONDS / 4);
    this.output = null;
    for (const source of this.sources) {
      try {
        source.stop(now + FADE_SECONDS);
      } catch {
        // 已经播放结束
      }
    }
    this.sources = [];
    this.nextStartTime = 0;
  }
}
