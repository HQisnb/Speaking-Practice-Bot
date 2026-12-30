import { api } from './api.js?v=20261231';
import { AudioCapture } from './audio-capture.js?v=20261231';
import { AudioPlayer } from './audio-player.js?v=20261231';
import { languageOf, writeHello } from './languages.js?v=20261231';
import { createOrb } from './orb.js?v=20261231';
import { createPersonaPanel } from './persona.js?v=20261231';
import { ChatSocket } from './ws-client.js?v=20261231';

const STAGE_LABELS = { stt: '没能识别你的话', llm: '没能生成回复', tts: '没能念出这句话', start: '无法开始对话' };
const BARGE_IN_LEVEL = 0.03;
const BARGE_IN_FRAMES = 10;
const RECONNECT_DELAYS = [1000, 2000, 4000, 8000, 8000, 8000];
const SHORT_PRESS_MS = 300;
const HINT_MS = 3000;
const RECENT_SESSIONS = 5;
const DENOISE_KEY = 'voicechat:denoise';
const MODE_KEY = 'voicechat:mode';
const CAPTIONS_KEY = 'voicechat:captions';

const $ = (id) => document.getElementById(id);
const els = {
  home: $('home'),
  homeError: $('home-error'),
  recent: $('recent'),
  sessionList: $('session-list'),
  btnMoreSessions: $('btn-more-sessions'),
  chat: $('chat'),
  currentPersona: $('current-persona'),
  currentLanguage: $('current-language'),
  btnCaptions: $('btn-captions'),
  orbWord: $('orb-word'),
  status: $('status'),
  messages: $('messages'),
  errorBar: $('error-bar'),
  btnMic: $('btn-mic'),
  micLabel: $('mic-label'),
  btnStop: $('btn-stop'),
  textForm: $('text-form'),
  textInput: $('text-input'),
  settings: $('settings'),
  chkDenoise: $('chk-denoise'),
};

const player = new AudioPlayer();
const capture = new AudioCapture({ onFrame: sendFrame, onLevel });
const drawOrb = createOrb(document.querySelector('#orb canvas'));
const personaPanel = createPersonaPanel({
  onSelect: (persona) => enterChat(persona),
  onSaved: (persona) => {
    if (inChat()) startSession(persona, userSpoke ? sessionId : null); // 从对话里改的角色，立即生效
  },
  onDeleted: () => {
    if (inChat()) history.back();
    else refreshSessions();
  },
});

let persona = null;
let socket = null;
let sessionId = null;
let userSpoke = false; // 服务端不保留用户没说过话的会话，断线时据此决定续聊还是重来
let serverState = 'idle';
let connection = 'offline'; // connecting | online | reconnecting | offline
let reconnectTimer = 0;
let reconnectAttempts = 0;
let audioChunks = [];
let audioFormat = null;
let audioSampleRate = 24000;
let assistantBubble = null;
let failedBubble = null;
let mode = localStorage.getItem(MODE_KEY) === 'auto' ? 'auto' : 'ptt';
let muted = false; // 自动聆听模式下临时关掉麦克风
let talking = false;
let talkStartedAt = 0;
let loudFrames = 0;
let micLevel = 0;
let hint = '';
let hintTimer = 0;
let sessions = [];
let showAllSessions = false;

// ---------- 首页与对话页切换 ----------

function inChat() {
  return !els.chat.hidden;
}

function enterChat(target, resumeId = null, push = true) {
  personaPanel.stopPreview();
  player.unlock();
  if (push) history.pushState({ view: 'chat' }, '');
  els.home.hidden = true;
  els.chat.hidden = false;
  startSession(target, resumeId);
  els.messages.focus({ preventScroll: true });
  requestAnimationFrame(tick);
}

function leaveChat() {
  closeSession();
  capture.stop();
  if (els.settings.open) els.settings.close();
  $('persona-editor').close();
  els.chat.hidden = true;
  els.home.hidden = false;
  refreshSessions();
}

window.addEventListener('popstate', (event) => {
  if (event.state?.view === 'chat') {
    if (persona) enterChat(persona, userSpoke ? sessionId : null, false); // 浏览器「前进」
  } else if (inChat()) {
    leaveChat();
  }
});
$('btn-back').addEventListener('click', () => history.back());

// ---------- 会话 ----------

function closeSession() {
  clearTimeout(reconnectTimer);
  const old = socket;
  socket = null; // 先置空：旧连接的关闭回调不会再触发重连
  old?.close();
  talking = false;
  player.stop();
  connection = 'offline';
  serverState = 'idle';
}

function resetTranscript() {
  assistantBubble = failedBubble = null;
  els.messages.replaceChildren();
}

async function startSession(target, resumeId = null) {
  closeSession();
  persona = target;
  sessionId = resumeId;
  userSpoke = Boolean(resumeId);
  reconnectAttempts = 0;
  resetTranscript();
  hideError();
  setHint('');
  els.chat.dataset.lang = els.settings.dataset.lang = persona.language;
  els.chat.classList.toggle('readonly', Boolean(persona.deleted));
  els.currentPersona.textContent = persona.name;
  els.currentLanguage.textContent = persona.deleted ? '角色已删除，只能回看' : languageOf(persona.language).name;
  writeHello(els.orbWord, persona);
  connection = persona.deleted ? 'offline' : 'connecting';

  if (resumeId) {
    try {
      const messages = await api.listMessages(resumeId);
      if (sessionId !== resumeId || persona !== target) return; // 加载途中已经换了会话
      messages.forEach((message) => addMessage(message.role, message.content));
    } catch (error) {
      if (sessionId !== resumeId || persona !== target) return;
      showError(`聊天记录没有加载出来：${error.message}`);
    }
  }
  if (persona.deleted || !inChat()) return;
  connect();
  if (mode === 'auto' && !muted) openAutoMic();
}

function connect() {
  let rejected = false;
  const chat = new ChatSocket({
    onEvent: (event) => {
      if (socket !== chat) return;
      if (event.type === 'error' && event.stage === 'start') rejected = true;
      onEvent(event);
    },
    onBinary: (data) => socket === chat && onAudioData(data),
    onOpen: () => {},
    onClose: () => socket === chat && onDisconnected(rejected),
  });
  socket = chat;
  chat.connect({
    type: 'start', persona_id: persona.id, session_id: sessionId, mode: serverMode(), denoise: els.chkDenoise.checked,
  });
}

function onDisconnected(rejected) {
  if (talking) stopTalking();
  serverState = 'idle';
  assistantBubble = null;
  if (audioFormat === 'pcm') player.endSentence();
  audioFormat = null;
  if (rejected) {
    connection = 'offline';
    return;
  }
  if (reconnectAttempts >= RECONNECT_DELAYS.length) {
    connection = 'offline';
    showError('和服务器断开了，确认服务还在运行后再试。', '重新连接', () => {
      reconnectAttempts = 0;
      reconnect();
    });
    return;
  }
  connection = 'reconnecting';
  reconnectTimer = setTimeout(reconnect, RECONNECT_DELAYS[reconnectAttempts++]);
}

function reconnect() {
  connection = 'reconnecting';
  if (!userSpoke) sessionId = null;
  connect();
}

function onEvent(event) {
  switch (event.type) {
    case 'session':
      sessionId = event.session_id;
      connection = 'online';
      reconnectAttempts = 0;
      hideError();
      if (!userSpoke) resetTranscript(); // 重连后会再收到一次开场白
      break;
    case 'state':
      onServerState(event.state);
      break;
    case 'transcript':
      assistantBubble = null; // 上一条回复被打断时收不到 reply_done，这里兜底
      player.stop(); // 说话声小没触发前端打断时，确认是新一轮再停掉旧回复
      addMessage('user', event.text);
      userSpoke = true;
      heardTranscript = true;
      break;
    case 'reply_delta':
      assistantBubble ??= addMessage('assistant', '');
      assistantBubble.textContent += event.text;
      scrollToBottom();
      break;
    case 'reply_done':
      if (assistantBubble) assistantBubble.textContent = event.text;
      else addMessage('assistant', event.text);
      assistantBubble = null;
      break;
    case 'audio_start':
      audioChunks = [];
      audioFormat = event.format || 'mp3';
      audioSampleRate = event.sample_rate || 24000;
      if (audioFormat === 'pcm') player.beginSentence(audioSampleRate);
      break;
    case 'audio_end':
      if (audioFormat === 'pcm') {
        player.endSentence();
      } else if (!event.interrupted && audioChunks.length) {
        player.enqueue(mergeChunks(audioChunks));
      }
      audioChunks = [];
      audioFormat = null;
      break;
    case 'error':
      onServerError(event);
      break;
  }
}

let heardTranscript = false;

function onServerState(state) {
  if (state === 'transcribing') heardTranscript = false;
  else if (state === 'idle' && serverState === 'transcribing' && !heardTranscript) setHint('没听清，再说一次？');
  if (state === 'thinking' || state === 'listening') hideError();
  serverState = state;
}

function onServerError(event) {
  heardTranscript = true; // 已经有错误提示，不再提示「没听清」
  const message = `${STAGE_LABELS[event.stage] || '出错了'}：${event.message}`;
  if (!event.retryable) {
    showError(message);
    return;
  }
  failedBubble = assistantBubble;
  assistantBubble = null;
  showError(message, '重试', () => {
    failedBubble?.remove(); // 重试会重新生成整条回复
    failedBubble = null;
    player.stop();
    socket?.send({ type: 'retry' });
  });
}

function onAudioData(data) {
  if (audioFormat === 'pcm') player.enqueuePcm(data);
  else audioChunks.push(data);
}

function mergeChunks(chunks) {
  const total = chunks.reduce((sum, chunk) => sum + chunk.byteLength, 0);
  const merged = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(new Uint8Array(chunk), offset);
    offset += chunk.byteLength;
  }
  return merged.buffer;
}

// ---------- 状态显示 ----------

function displayState() {
  if (connection !== 'online') return 'offline';
  if (talking || serverState === 'listening') return 'listening';
  // 服务端发完音频就回到 idle，以本地真正在播为准
  if (player.playing) return 'speaking';
  // 服务端开始合成就算 speaking，这时还没有声音
  if (serverState !== 'idle') return 'thinking';
  return 'idle';
}

function statusText(state) {
  if (persona.deleted) return '';
  if (connection === 'connecting') return '正在连接';
  if (connection === 'reconnecting') return '连接断开，正在重新连接';
  if (connection === 'offline') return '未连接';
  if (talking && !capture.active) return '正在打开麦克风';
  if (state === 'listening') return '在听你说';
  if (state === 'thinking') return '想一想';
  if (state === 'speaking') return '正在说话';
  if (hint) return hint;
  if (mode === 'ptt') return '按住按钮说话';
  return muted || !capture.active ? '麦克风已暂停' : '直接说，我在听';
}

function setHint(text) {
  clearTimeout(hintTimer);
  hint = text;
  if (text) hintTimer = setTimeout(() => { hint = ''; }, HINT_MS);
}

function setText(el, text) {
  if (el.textContent !== text) el.textContent = text;
}

/** 每帧刷新动画和状态文字；是否真的在播放只有本地知道，所以用轮询而不是事件。 */
function tick(now) {
  if (!inChat()) return;
  const state = displayState();
  const micOn = capture.active && !muted;
  // 自动聆听空闲时也跟着麦克风动，让人看得出来它在听
  const listening = state === 'listening' || (state === 'idle' && mode === 'auto' && micOn);
  const level = state === 'speaking' ? player.level * 6 : listening && micOn ? micLevel * 9 : 0;
  drawOrb(listening ? 'listening' : state, Math.min(1, level), now);

  setText(els.status, statusText(state));
  els.btnStop.disabled = !(state === 'speaking' || state === 'thinking');
  els.btnMic.classList.toggle('recording', mode === 'ptt' ? talking && capture.active : micOn);
  setText(els.micLabel, mode === 'ptt' ? (talking ? '松开发送' : '按住说话') : (micOn ? '暂停麦克风' : '打开麦克风'));
  requestAnimationFrame(tick);
}

// ---------- 最近会话 ----------

async function refreshSessions() {
  try {
    // 没有标题的是只有开场白的空会话，服务端随后会清掉
    sessions = (await api.listSessions()).filter((session) => session.title);
  } catch {
    return; // 角色列表那边会提示连接问题
  }
  renderSessions();
}

function renderSessions() {
  els.recent.hidden = !sessions.length;
  els.btnMoreSessions.hidden = showAllSessions || sessions.length <= RECENT_SESSIONS;
  const shown = showAllSessions ? sessions : sessions.slice(0, RECENT_SESSIONS);
  els.sessionList.replaceChildren(...shown.map((session) => {
    const li = document.createElement('li');
    const open = document.createElement('button');
    open.type = 'button';
    open.className = 'session';
    const title = document.createElement('span');
    title.className = 'title';
    title.textContent = session.title;
    const sub = document.createElement('span');
    sub.className = 'sub';
    const time = new Date(session.started_at).toLocaleString('zh-CN', {
      month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
    });
    sub.textContent = `${session.persona_name || '已删除的角色'}，${time}`;
    open.append(title, sub);
    open.addEventListener('click', () => {
      const found = personaPanel.find(session.persona_id);
      enterChat(found ?? { name: session.persona_name || '已删除的角色', language: '', deleted: true }, session.id);
    });

    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'text';
    remove.textContent = '删除';
    remove.setAttribute('aria-label', `删除会话：${session.title}`);
    remove.addEventListener('click', async () => {
      if (!confirm('删除这段聊天记录？删除后无法恢复。')) return;
      try {
        await api.deleteSession(session.id);
      } catch (error) {
        showHomeError(`没有删除成功：${error.message}`);
      }
      refreshSessions();
    });
    li.append(open, remove);
    return li;
  }));
}

els.btnMoreSessions.addEventListener('click', () => {
  showAllSessions = true;
  renderSessions();
});

// ---------- 消息与提示 ----------

function addMessage(role, text) {
  const bubble = document.createElement('div');
  bubble.className = `bubble ${role}`;
  bubble.lang = persona.language;
  bubble.textContent = text;
  els.messages.append(bubble);
  scrollToBottom();
  return bubble;
}

function scrollToBottom() {
  els.messages.scrollTop = els.messages.scrollHeight;
}

function showNotice(el, message, actionLabel, onAction) {
  const text = document.createElement('span');
  text.textContent = message;
  el.replaceChildren(text);
  if (actionLabel) {
    const action = document.createElement('button');
    action.type = 'button';
    action.className = 'quiet';
    action.textContent = actionLabel;
    action.addEventListener('click', () => {
      el.hidden = true;
      onAction();
    });
    el.append(action);
  }
  el.hidden = false;
}

function showError(message, actionLabel, onAction) {
  showNotice(els.errorBar, message, actionLabel, onAction);
}

function hideError() {
  els.errorBar.hidden = true;
}

function showHomeError(message, actionLabel, onAction) {
  showNotice(els.homeError, message, actionLabel, onAction);
}

// 关掉字幕时先练听力，听不懂再点开某一句
function setCaptions(on) {
  els.btnCaptions.setAttribute('aria-pressed', String(on));
  els.messages.classList.toggle('captions-off', !on);
  els.messages.querySelectorAll('.revealed').forEach((bubble) => bubble.classList.remove('revealed'));
}
setCaptions(localStorage.getItem(CAPTIONS_KEY) !== 'off');
els.btnCaptions.addEventListener('click', () => {
  const on = els.btnCaptions.getAttribute('aria-pressed') !== 'true';
  localStorage.setItem(CAPTIONS_KEY, on ? 'on' : 'off');
  setCaptions(on);
});
els.messages.addEventListener('click', (event) => event.target.closest('.assistant')?.classList.add('revealed'));

// ---------- 录音 ----------

function serverMode() {
  return mode === 'auto' && !muted ? 'auto' : 'ptt';
}

function sendFrame(buffer) {
  socket?.sendBinary(buffer);
}

function onLevel(level) {
  micLevel = level;
  detectBargeIn(level);
}

function detectBargeIn(level) {
  // 服务端发完音频就回到 idle，但本地可能还在播，这段时间也要能打断
  if (mode !== 'auto' || !(isAiTurn() || player.playing)) {
    loudFrames = 0;
    return;
  }
  loudFrames = level > BARGE_IN_LEVEL ? loudFrames + 1 : 0;
  if (loudFrames >= BARGE_IN_FRAMES) bargeIn();
}

function isAiTurn() {
  return ['thinking', 'speaking'].includes(serverState);
}

function bargeIn() {
  loudFrames = 0;
  player.stop();
  if (isAiTurn()) socket?.send({ type: 'interrupt' });
}

function micErrorText(error) {
  if (!navigator.mediaDevices) return '浏览器只允许在 HTTPS 或 localhost 页面使用麦克风。';
  if (error.name === 'NotAllowedError') return '麦克风权限被拒绝了，请在浏览器的网站设置里允许。';
  if (error.name === 'NotFoundError') return '没有找到麦克风，检查一下设备是否接好。';
  return `无法使用麦克风：${error.message}`;
}

async function startTalking() {
  if (mode !== 'ptt' || talking || !socket?.isOpen()) return;
  talking = true;
  setHint('');
  const startedAt = talkStartedAt = performance.now();
  try {
    await capture.start();
  } catch (error) {
    talking = false;
    showError(micErrorText(error));
    return;
  }
  // 打开麦克风期间已经松手，或者松手后又按了一次（由后一次负责）
  if (!talking || startedAt !== talkStartedAt) return;
  player.stop();
  socket?.send({ type: 'listen' });
}

function stopTalking() {
  if (!talking) return;
  talking = false;
  const recorded = capture.active;
  capture.stop();
  const tooShort = performance.now() - talkStartedAt < SHORT_PRESS_MS;
  if (tooShort) setHint('按住别松，说完再放开');
  if (recorded) socket?.send({ type: tooShort ? 'interrupt' : 'end_of_speech' }); // 误触的录音不送去识别
}

async function openAutoMic() {
  try {
    await capture.start();
  } catch (error) {
    setMode('ptt');
    showError(micErrorText(error));
    return;
  }
  if (!inChat()) capture.stop();
  else socket?.send({ type: 'mode', mode: serverMode() });
}

function closeAutoMic() {
  capture.stop();
  socket?.send({ type: 'mode', mode: 'ptt' });
}

function setMode(next) {
  mode = next;
  muted = false;
  document.querySelectorAll('[data-mode]').forEach((el) => {
    el.setAttribute('aria-pressed', String(el.dataset.mode === mode));
  });
}
setMode(mode);

document.querySelectorAll('[data-mode]').forEach((el) => {
  el.addEventListener('click', () => {
    if (el.dataset.mode === mode) return;
    stopTalking();
    setMode(el.dataset.mode);
    localStorage.setItem(MODE_KEY, mode);
    if (mode === 'auto') openAutoMic();
    else closeAutoMic();
  });
});

els.btnMic.addEventListener('pointerdown', (event) => {
  if (mode !== 'ptt') return;
  event.preventDefault();
  els.btnMic.setPointerCapture(event.pointerId);
  startTalking();
});
els.btnMic.addEventListener('pointerup', stopTalking);
els.btnMic.addEventListener('pointercancel', stopTalking);
els.btnMic.addEventListener('contextmenu', (event) => event.preventDefault()); // 手机长按会弹菜单
els.btnMic.addEventListener('click', () => {
  if (mode !== 'auto') return;
  muted = capture.active;
  if (muted) closeAutoMic();
  else openAutoMic();
});

// 用鼠标点过的按钮不留焦点，否则接着按空格会再点它一次而不是说话
els.chat.addEventListener('click', (event) => {
  if (event.detail > 0) event.target.closest('button')?.blur();
});

document.addEventListener('keydown', (event) => {
  if (event.code !== 'Space' || !inChat() || mode !== 'ptt' || document.querySelector('dialog[open]')) return;
  const control = event.target.closest?.('input, textarea, select, button');
  if (control && control !== els.btnMic) return;
  event.preventDefault();
  if (!event.repeat) startTalking();
});
document.addEventListener('keyup', (event) => {
  if (event.code === 'Space') stopTalking();
});
window.addEventListener('blur', stopTalking); // 切走窗口时收不到松手事件

els.btnStop.addEventListener('click', bargeIn);

els.textForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const text = els.textInput.value.trim();
  if (!text || !socket?.isOpen()) return;
  player.stop();
  socket.send({ type: 'text', text });
  els.textInput.value = '';
});

// ---------- 设置 ----------

if (localStorage.getItem(DENOISE_KEY) === 'off') els.chkDenoise.checked = false;
els.chkDenoise.addEventListener('change', () => {
  localStorage.setItem(DENOISE_KEY, els.chkDenoise.checked ? 'on' : 'off');
  socket?.send({ type: 'denoise', enabled: els.chkDenoise.checked });
});
$('btn-settings').addEventListener('click', () => els.settings.showModal());
$('btn-new-session').addEventListener('click', () => {
  els.settings.close();
  startSession(persona);
});
$('btn-edit-current').addEventListener('click', () => {
  els.settings.close();
  personaPanel.openEditor(persona);
});

window.addEventListener('beforeunload', closeSession);

// ---------- 启动 ----------

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}

async function loadHome() {
  try {
    await personaPanel.load();
  } catch (error) {
    showHomeError(`没有连上服务器：${error.message}`, '重试', loadHome);
    return;
  }
  refreshSessions();
}

history.replaceState(null, ''); // 刷新后总是回到首页
loadHome();
