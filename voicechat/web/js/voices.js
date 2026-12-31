import { api } from './api.js?v=20270102';
import { LANGUAGES, languageOf, writeHello } from './languages.js?v=20270102';

const GENDERS = { female: '女声', male: '男声' };
const LANGUAGE_KEY = 'voicechat:language';
const VOICE_KEY = 'voicechat:voice'; // 后面接语言代码，每种语言分开记

export function button(text, className, onClick) {
  const el = document.createElement('button');
  el.type = 'button';
  el.className = className;
  el.textContent = text;
  el.addEventListener('click', onClick);
  return el;
}

/** 试听：同一时间只放一段，再点一次停止。 */
export const preview = {
  audio: null,
  reset: null,
  stop() {
    this.audio?.pause();
    this.reset?.();
    this.audio = this.reset = null;
  },
  async toggle(el, speaker) {
    const again = this.reset?.el === el;
    this.stop();
    if (again) return;
    const audio = new Audio(api.previewUrl(speaker));
    this.audio = audio;
    this.reset = () => { el.textContent = '试听'; };
    this.reset.el = el;
    el.textContent = '停止';
    audio.addEventListener('ended', () => this.audio === audio && this.stop());
    try {
      await audio.play();
    } catch {
      if (this.audio !== audio) return; // 自己点了停止
      this.stop();
      el.textContent = '试听失败';
    }
  },
};

/** 首页上半部分：选语言，再选这种语言的女声或男声。 */
export function createVoicePicker(root) {
  const languagesEl = document.getElementById('language-list');
  const voicesEl = document.getElementById('voice-list');
  let voices = [];
  let language = localStorage.getItem(LANGUAGE_KEY);
  if (!(language in LANGUAGES)) language = 'en';

  function selected() {
    return localStorage.getItem(`${VOICE_KEY}:${language}`) === 'male' ? 'male' : 'female';
  }

  /** 重画后焦点还给刚点的那个，键盘操作不会丢位置。 */
  function choose(key, value, listEl) {
    localStorage.setItem(key, value);
    render();
    listEl.querySelector('[aria-pressed="true"]').focus();
  }

  function render() {
    preview.stop();
    root.dataset.lang = language;
    languagesEl.replaceChildren(...Object.entries(LANGUAGES).map(([code, { name, native }]) => {
      const chip = button(native, 'chip', () => {
        language = code;
        choose(LANGUAGE_KEY, code, languagesEl);
      });
      chip.lang = code;
      chip.title = name;
      chip.setAttribute('aria-pressed', String(code === language));
      return chip;
    }));
    voicesEl.replaceChildren(...voices.filter((voice) => voice.language === language).map(renderVoice));
  }

  function renderVoice({ gender, name }) {
    const li = document.createElement('li');
    li.className = 'voice';
    const main = button('', 'voice-main', () => choose(`${VOICE_KEY}:${language}`, gender, voicesEl));
    main.setAttribute('aria-pressed', String(gender === selected()));
    const avatar = document.createElement('span');
    avatar.className = 'avatar';
    avatar.setAttribute('aria-hidden', 'true');
    writeHello(avatar, language);
    const nameEl = document.createElement('span');
    nameEl.className = 'name';
    nameEl.textContent = name;
    const about = document.createElement('span');
    about.className = 'about';
    about.textContent = GENDERS[gender];
    main.append(avatar, nameEl, about);

    const listen = button('试听', 'text', () => preview.toggle(listen, { language, voice: gender }));
    listen.setAttribute('aria-label', `试听${name}的声音`);
    li.append(main, listen);
    return li;
  }

  return {
    async load() {
      voices = await api.listVoices();
      render();
    },
    current: () => ({ language, voice: selected() }),
    describe({ language: code, voice: gender }) {
      const name = voices.find((voice) => voice.language === code && voice.gender === gender)?.name ?? '';
      return `${languageOf(code).name}，${name} ${GENDERS[gender]}`;
    },
  };
}
