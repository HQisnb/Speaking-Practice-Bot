import { api } from './api.js?v=20270102';
import { languageOf } from './languages.js?v=20270102';

function element(tag, className, text) {
  const el = document.createElement(tag);
  el.className = className;
  el.textContent = text;
  return el;
}

/** 聊天小结：聊完才看，列出几句可以说得更自然的话。 */
export function createReviewPanel({ onSpeak, onClose }) {
  const $ = (id) => document.getElementById(id);
  const dialog = $('review');
  const statusEl = $('review-status');
  const retryButton = $('btn-review-retry');
  const tipsEl = $('review-tips');
  const noteEl = $('review-note');
  let persona = null;
  let sessionId = null;
  let request = 0;

  async function load() {
    const current = ++request;
    statusEl.textContent = '正在回看你说过的话，大概需要几秒';
    retryButton.hidden = noteEl.hidden = true;
    tipsEl.replaceChildren();
    try {
      const review = await api.reviewSession(sessionId);
      if (current === request) render(review);
    } catch (error) {
      if (current !== request) return;
      statusEl.textContent = `小结没有生成出来：${error.message}`;
      retryButton.hidden = false;
    }
  }

  function render({ good, tips }) {
    statusEl.textContent = [good, tips.length ? '' : '这次没有特别要改的句子。'].filter(Boolean).join('');
    noteEl.hidden = !tips.length;
    tipsEl.replaceChildren(...tips.map((tip) => {
      const li = document.createElement('li');
      const said = element('p', 'said', tip.said);
      const better = element('p', 'better', tip.better);
      said.lang = better.lang = persona.language;
      const listen = element('button', 'quiet', '听一遍');
      listen.type = 'button';
      listen.setAttribute('aria-label', `听一遍：${tip.better}`);
      listen.addEventListener('click', () => onSpeak(persona, tip.better));
      li.append(said, better, element('p', 'why', tip.why), listen);
      return li;
    }));
  }

  retryButton.addEventListener('click', load);
  dialog.addEventListener('close', () => {
    request++;
    onClose();
  });

  return {
    open(target, id) {
      persona = target;
      sessionId = id;
      dialog.dataset.lang = persona.language;
      $('review-title').textContent = `「${persona.name}」${languageOf(persona.language).name}聊天小结`;
      dialog.showModal();
      load();
    },
  };
}
