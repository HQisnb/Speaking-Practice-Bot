import { api } from './api.js';
import { AudioCapture } from './audio-capture.js';
import { AudioPlayer } from './audio-player.js?v=20261230';
import { createPersonaPanel } from './persona.js';
import { ChatSocket } from './ws-client.js';

const STATE_LABELS = {
  idle: '空闲',
  listening: '正在聆听…',
  transcribing: '正在识别…',
  thinking: '思考中…',
  speaking: '正在说话…',
};
const BARGE_IN_LEVEL = 0.03;
const BARGE_IN_FRAMES = 10;

const $ = (id) => document.getElementById(id);
const els = {
  messages: $('messages'),
  errorBar: $('error-bar'),
  stateBar: $('state-bar'),
  connStatus: $('conn-status'),
  currentPersona: $('current-persona'),
  currentPersonaStyle: $('current-persona-style'),
  btnMic: $('btn-mic'),
  chkAuto: $('chk-auto'),
  chkDenoise: $('chk-denoise'),
  btnStop: $('btn-stop'),
  textForm: $('text-form'),
  textInput: $('text-input'),
  sessionList: $('session-list'),
  btnNewSession: $('btn-new-session'),
  btnMenu: $('btn-menu'),
};

const player = new AudioPlayer();
const capture = new AudioCapture({ onFrame: sendFrame, onLevel: detectBargeIn });
const personaPanel = createPersonaPanel({ onSelect: (persona) => startSession(persona), onChanged: refreshSessions });

let socket = null;
let sessionId = null;
let serverState = 'idle';
let audioChunks = [];
let audioFormat = null;
let audioSampleRate = 24000;
let assistantBubble = null;
let talking = false;
let loudFrames = 0;
let titleShown = false;
let refreshPending = false;

// ---------- 手机端抽屉菜单 ----------

els.btnMenu.addEventListener('click', () => document.body.classList.toggle('drawer-open'));
$('drawer-backdrop').addEventListener('click', () => document.body.classList.remove('drawer-open'));
// 手机上点选风格 / 会话 / 新建后自动收起抽屉
document.getElementById('sidebar').addEventListener('click', (event) => {
  if (event.target.closest('li') || event.target.closest('.section-head button')) {
    document.body.classList.remove('drawer-open');
  }
});

// ---------- 降噪开关 ----------

const DENOISE_KEY = 'voicechat:denoise';
if (localStorage.getItem(DENOISE_KEY) === 'off') els.chkDenoise.checked = false;
els.chkDenoise.addEventListener('change', () => {
  localStorage.setItem(DENOISE_KEY, els.chkDenoise.checked ? 'on' : 'off');
  socket?.send({ type: 'denoise', enabled: els.chkDenoise.checked });
});

function denoiseEnabled() {
  return els.chkDenoise.checked;
}

// ---------- 会话 ----------

async function startSession(persona, resumeId = null) {
  player.stop();
  socket?.close();
  sessionId = resumeId;
  titleShown = Boolean(resumeId);
  refreshPending = false;
  assistantBubble = null;
  els.messages.innerHTML = '';
  hideError();
  if (!persona) {
    els.currentPersona.textContent = '请先新建一个对话风格';
    els.currentPersonaStyle.textContent = '';
    return;
  }
  els.currentPersona.textContent = persona.name;
  els.currentPersonaStyle.textContent = persona.style;
  if (resumeId) {
    const messages = await api.listMessages(resumeId);
    messages.forEach((message) => addMessage(message.role, message.content));
  }
  // 旧连接关闭时可能晚于新连接触发回调，这里只认当前连接
  const chat = new ChatSocket({
    onEvent: (event) => socket === chat && onEvent(event),
    onBinary: (data) => socket === chat && onAudioData(data),
    onOpen: () => socket === chat && setConnected(true),
    onClose: () => socket === chat && setConnected(false),
  });
  socket = chat;
  chat.connect({ type: 'start', persona_id: persona.id, session_id: resumeId, mode: getMode(), denoise: denoiseEnabled() });
}

function setConnected(connected) {
  els.connStatus.textContent = connected ? '已连接' : '未连接';
  els.connStatus.classList.toggle('online', connected);
  if (!connected) setServerState('idle');
}

function onEvent(event) {
  switch (event.type) {
    case 'session':
      sessionId = event.session_id;
      break;
    case 'state':
      setServerState(event.state);
      if (event.state === 'idle' && refreshPending) {
        refreshPending = false;
        refreshSessions();
      }
      break;
    case 'transcript':
      assistantBubble = null; // 上一条回复被打断时收不到 reply_done，这里兜底
      player.stop(); // 说话声小没触发前端打断时，确认是新一轮再停掉旧回复
      addMessage('user', event.text);
      if (!titleShown) {
        titleShown = true;
        refreshPending = true;
      }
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
      showError(`${STAGE_LABELS[event.stage] || '出错了'}：${event.message}`, event.retryable);
      break;
  }
}

const STAGE_LABELS = { stt: '语音识别失败', llm: '生成回复失败', tts: '语音合成失败', start: '无法开始对话' };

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

function setServerState(state) {
  serverState = state;
  els.stateBar.textContent = STATE_LABELS[state] || state;
  if (state !== 'idle') hideError();
}

async function refreshSessions() {
  const sessions = await api.listSessions();
  els.sessionList.innerHTML = '';
  sessions.forEach((session) => {
    const li = document.createElement('li');
    li.classList.toggle('active', session.id === sessionId);

    const info = document.createElement('div');
    info.className = 'info';
    const title = document.createElement('span');
    title.className = 'title';
    title.textContent = session.title || '新会话';
    const sub = document.createElement('span');
    sub.className = 'sub';
    const time = new Date(session.started_at).toLocaleString('zh-CN', {
      month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    });
    sub.textContent = `${session.persona_name || '已删除的风格'} · ${time}`;
    info.append(title, sub);

    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'ghost';
    remove.textContent = '删除';
    remove.addEventListener('click', async (event) => {
      event.stopPropagation();
      await api.deleteSession(session.id);
      if (session.id === sessionId) startSession(personaPanel.current());
      refreshSessions();
    });

    li.append(info, remove);
    li.addEventListener('click', () => {
      const persona = personaPanel.all().find((item) => item.id === session.persona_id) ?? personaPanel.current();
      startSession(persona, session.id);
    });
    els.sessionList.append(li);
  });
}

// ---------- 消息与提示 ----------

function addMessage(role, text) {
  const bubble = document.createElement('div');
  bubble.className = `bubble ${role}`;
  bubble.textContent = text;
  els.messages.append(bubble);
  scrollToBottom();
  return bubble;
}

function scrollToBottom() {
  els.messages.scrollTop = els.messages.scrollHeight;
}

function showError(message, retryable = false) {
  els.errorBar.innerHTML = '';
  const text = document.createElement('span');
  text.textContent = message;
  els.errorBar.append(text);
  if (retryable) {
    const retry = document.createElement('button');
    retry.type = 'button';
    retry.className = 'ghost';
    retry.textContent = '重试';
    retry.addEventListener('click', () => {
      hideError();
      socket?.send({ type: 'retry' });
    });
    els.errorBar.append(retry);
  }
  els.errorBar.classList.remove('hidden');
}

function hideError() {
  els.errorBar.classList.add('hidden');
}

// ---------- 录音 ----------

function getMode() {
  return els.chkAuto.checked ? 'auto' : 'ptt';
}

function sendFrame(buffer) {
  socket?.sendBinary(buffer);
}

function detectBargeIn(level) {
  // 服务端发完音频就回到 idle，但本地可能还在播，这段时间也要能打断
  if (!els.chkAuto.checked || !(isAiTurn() || player.playing)) {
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

async function startTalking() {
  if (talking || capture.active || !socket?.isOpen()) return;
  talking = true;
  try {
    await capture.start();
  } catch (error) {
    talking = false;
    showError(`无法使用麦克风：${error.message}`);
    return;
  }
  if (!talking) {
    capture.stop();
    return;
  }
  player.stop();
  socket.send({ type: 'listen' });
  els.btnMic.classList.add('recording');
}

function stopTalking() {
  if (!talking) return;
  talking = false;
  capture.stop();
  socket?.send({ type: 'end_of_speech' });
  els.btnMic.classList.remove('recording');
}

els.btnMic.addEventListener('pointerdown', (event) => {
  event.preventDefault();
  els.btnMic.setPointerCapture(event.pointerId);
  startTalking();
});
els.btnMic.addEventListener('pointerup', stopTalking);
els.btnMic.addEventListener('pointercancel', stopTalking);

document.addEventListener('keydown', (event) => {
  const tag = event.target.tagName;
  if (event.code !== 'Space' || event.repeat || ['INPUT', 'TEXTAREA', 'SELECT'].includes(tag)) return;
  event.preventDefault();
  startTalking();
});
document.addEventListener('keyup', (event) => {
  if (event.code === 'Space') stopTalking();
});

els.chkAuto.addEventListener('change', async () => {
  if (els.chkAuto.checked) {
    try {
      await capture.start();
    } catch (error) {
      els.chkAuto.checked = false;
      showError(`无法使用麦克风：${error.message}`);
      return;
    }
    els.btnMic.disabled = true;
  } else {
    capture.stop();
    els.btnMic.disabled = false;
  }
  socket?.send({ type: 'mode', mode: getMode() });
});

els.btnStop.addEventListener('click', bargeIn);

els.textForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const text = els.textInput.value.trim();
  if (!text || !socket?.isOpen()) return;
  player.stop();
  socket.send({ type: 'text', text });
  els.textInput.value = '';
});

els.btnNewSession.addEventListener('click', () => startSession(personaPanel.current()));

window.addEventListener('beforeunload', () => socket?.close());

// ---------- 启动 ----------

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}

const personas = await personaPanel.load();
await refreshSessions();
if (personas.length) personaPanel.select(personas[0].id);
else startSession(null);
