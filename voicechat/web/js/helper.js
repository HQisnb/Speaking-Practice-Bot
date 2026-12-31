import { api } from './api.js?v=20270102';
import { languageOf } from './languages.js?v=20270102';

/**
 * 「这句怎么说」：卡壳时用中文说或打字，换回一句对话语言。
 * 录音只发给识别接口，不进入对话，AI 不会接话。状态：closed → asking → loading → result。
 */
export function createHelper({ getSessionId, onSpeak, onChange }) {
  const $ = (id) => document.getElementById(id);
  const card = $('helper');
  const askedEl = $('helper-asked');
  const phraseEl = $('helper-phrase');
  const listenButton = $('btn-helper-listen');
  let state = 'closed';
  let persona = null;
  let frames = [];
  let request = 0; // 关掉或重新提问后，迟到的结果不再显示

  function show(next, asked, phrase = '') {
    state = next;
    card.hidden = next === 'closed';
    askedEl.textContent = asked;
    phraseEl.textContent = phrase;
    phraseEl.hidden = listenButton.hidden = !phrase;
    onChange();
  }

  function open(target) {
    request++;
    persona = target;
    frames = [];
    phraseEl.lang = persona.language;
    show('asking', `想说什么？用中文说或打字，我告诉你${languageOf(persona.language).name}怎么说。`);
  }

  function close() {
    request++;
    frames = [];
    if (state !== 'closed') show('closed', '');
  }

  async function ask(getText) {
    const current = ++request;
    show('loading', '正在听你说的是什么');
    try {
      const text = await getText();
      if (current !== request) return;
      if (!text) {
        show('asking', '没听清，再说一次？');
        return;
      }
      show('loading', `「${text}」正在想怎么说`);
      const { text: phrase } = await api.askPhrase(getSessionId(), text);
      if (current !== request) return;
      show('result', `「${text}」可以说：`, phrase);
      onSpeak(phrase);
    } catch (error) {
      if (current === request) show('asking', `没有查到：${error.message}。再试一次？`);
    }
  }

  listenButton.addEventListener('click', () => onSpeak(phraseEl.textContent));
  $('btn-helper-close').addEventListener('click', close);

  return {
    open,
    close,
    /** 正在等用户用中文提问，此时麦克风和输入框归它用。 */
    get asking() { return state === 'asking'; },
    /** 提问还没有结果，期间的声音不该送进对话。 */
    get busy() { return state === 'asking' || state === 'loading'; },
    clearAudio() { frames = []; },
    addFrame(buffer) { frames.push(buffer); },
    submitAudio() {
      const audio = new Blob(frames);
      frames = [];
      ask(async () => (await api.transcribe(audio, 'zh')).text);
    },
    submitText(text) { ask(async () => text); },
  };
}
