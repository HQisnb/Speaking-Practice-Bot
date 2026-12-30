const POINTS = 72;
const LAYERS = [
  { scale: 1.0, alpha: 0.16, speed: 0.7, phase: 0 },
  { scale: 0.86, alpha: 0.28, speed: -0.9, phase: 2 },
  { scale: 0.7, alpha: 1, speed: 1.1, phase: 4 },
];
// 各状态的基础起伏；reach 是音量能把外圈推开多少
const MOTION = {
  idle: { wobble: 0.012, reach: 0 },
  listening: { wobble: 0.015, reach: 0.3 },
  thinking: { wobble: 0.03, reach: 0 },
  speaking: { wobble: 0.015, reach: 0.3 },
  offline: { wobble: 0, reach: 0 },
};

/** 对话中央的声波圆：听你说时跟着麦克风动，AI 说话时跟着它的声音动。 */
export function createOrb(canvas) {
  const g = canvas.getContext('2d');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let smooth = 0;

  function fit() {
    const ratio = window.devicePixelRatio || 1;
    const size = Math.round(canvas.clientWidth * ratio);
    if (canvas.width !== size) canvas.width = canvas.height = size;
    return size;
  }

  function blob(center, radius, wobble, time, phase) {
    g.beginPath();
    for (let i = 0; i <= POINTS; i++) {
      const angle = (i / POINTS) * Math.PI * 2;
      const wave = Math.sin(angle * 3 + time + phase) * 0.6 + Math.sin(angle * 5 - time * 1.3 + phase) * 0.4;
      const r = radius * (1 + wobble * wave);
      g.lineTo(center + Math.cos(angle) * r, center + Math.sin(angle) * r);
    }
    g.fill();
  }

  return function draw(state, level, now) {
    const size = fit();
    if (!size) return;
    const motion = MOTION[state] ?? MOTION.idle;
    const time = reduced.matches ? 0 : now / 1000;
    // 起得快、落得慢，跟着说话的节奏而不是抖动
    smooth += (level - smooth) * (level > smooth ? 0.45 : 0.12);

    const center = size / 2;
    const base = size * 0.34;
    g.clearRect(0, 0, size, size);
    g.fillStyle = getComputedStyle(canvas).color;
    LAYERS.forEach((layer, index) => {
      const outer = LAYERS.length - 1 - index; // 越靠外的圈反应越大
      const breathe = state === 'thinking' ? Math.sin(time * 3 - outer * 0.7) * 0.04 : 0;
      const radius = base * layer.scale * (1 + breathe + smooth * motion.reach * (0.25 + outer * 0.55));
      const wobble = reduced.matches ? 0 : motion.wobble + smooth * motion.reach * 0.08;
      g.globalAlpha = layer.alpha * (state === 'offline' ? 0.35 : 1);
      blob(center, radius, wobble, time * layer.speed, layer.phase);
    });
    g.globalAlpha = 1;
  };
}
