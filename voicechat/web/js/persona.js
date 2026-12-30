import { api } from './api.js?v=20270101';
import { LANGUAGES, languageOf, writeHello } from './languages.js?v=20270101';

const GENDERS = { Female: '女', Male: '男' };
const FILTER_KEY = 'voicechat:language';
const TEXT_FIELDS = ['name', 'description', 'style', 'habits', 'rules', 'language', 'greeting'];
const regionNames = new Intl.DisplayNames(['zh-CN'], { type: 'region' });

function signed(value, unit) {
  return `${value >= 0 ? '+' : ''}${value}${unit}`;
}

function parseSigned(text) {
  return parseInt(text, 10) || 0;
}

function button(text, className, onClick) {
  const el = document.createElement('button');
  el.type = 'button';
  el.className = className;
  el.textContent = text;
  el.addEventListener('click', onClick);
  return el;
}

/** 试听：同一时间只放一段，再点一次停止。 */
const preview = {
  audio: null,
  reset: null,
  stop() {
    this.audio?.pause();
    this.reset?.();
    this.audio = this.reset = null;
  },
  async toggle(el, voice) {
    const again = this.reset?.el === el;
    this.stop();
    if (again) return;
    const audio = new Audio(api.previewUrl(voice));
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

export function createPersonaPanel({ onSelect, onSaved, onDeleted }) {
  const $ = (id) => document.getElementById(id);
  const listEl = $('persona-list');
  const filterEl = $('language-filter');
  const dialog = $('persona-editor');
  const form = $('persona-form');
  const errorEl = $('editor-error');
  const fields = form.elements;
  const deleteButton = $('btn-delete');
  const voicesByLang = {};
  let personas = [];
  let filter = localStorage.getItem(FILTER_KEY) || '';
  let editing = null;
  let voiceRequest = 0;

  // ---------- 角色卡片 ----------

  function render() {
    const used = Object.keys(LANGUAGES).filter((code) => personas.some((persona) => persona.language === code));
    if (!used.includes(filter)) filter = '';
    filterEl.hidden = used.length < 2;
    filterEl.replaceChildren(...['', ...used].map((code) => {
      const chip = button(code ? languageOf(code).native : '全部', 'chip', () => {
        filter = code;
        localStorage.setItem(FILTER_KEY, code);
        render();
        filterEl.querySelector('[aria-pressed="true"]').focus();
      });
      chip.setAttribute('aria-pressed', String(code === filter));
      return chip;
    }));

    const shown = personas.filter((persona) => !filter || persona.language === filter);
    listEl.replaceChildren(...shown.map(renderCard), renderNewCard());
  }

  function renderCard(persona) {
    const li = document.createElement('li');
    li.className = 'card';
    li.dataset.lang = persona.language;

    const main = button('', 'card-main', () => onSelect(persona));
    const avatar = document.createElement('span');
    avatar.className = 'avatar';
    avatar.setAttribute('aria-hidden', 'true');
    writeHello(avatar, persona);
    const name = document.createElement('span');
    name.className = 'name';
    name.textContent = persona.name;
    const about = document.createElement('span');
    about.className = 'about';
    about.textContent = persona.style || persona.description;
    main.append(avatar, name, about);

    const actions = document.createElement('div');
    actions.className = 'card-actions';
    const listen = button('试听', 'text', () => preview.toggle(listen, persona));
    listen.setAttribute('aria-label', `试听${persona.name}的声音`);
    const edit = button('编辑', 'text', () => openEditor(persona));
    edit.setAttribute('aria-label', `编辑${persona.name}`);
    actions.append(listen, edit);

    li.append(main, actions);
    return li;
  }

  function renderNewCard() {
    const li = document.createElement('li');
    li.className = 'card card-new';
    li.append(button('新建角色', 'card-main', () => openEditor(null)));
    return li;
  }

  async function load() {
    personas = await api.listPersonas();
    render();
    return personas;
  }

  // ---------- 编辑 ----------

  function voiceLabel(voice) {
    const shortName = voice.name.match(/Microsoft (\w+)/)?.[1] ?? voice.name;
    const gender = GENDERS[voice.gender];
    return gender ? `${shortName}（${gender}）` : shortName;
  }

  async function fillVoices(lang, selected) {
    const request = ++voiceRequest;
    const select = fields.voice_id;
    select.replaceChildren(new Option(selected ? '当前音色' : '默认音色', selected));
    let voices;
    try {
      voices = voicesByLang[lang] ??= await api.listVoices(lang);
    } catch {
      delete voicesByLang[lang];
      if (request === voiceRequest) showError('音色列表没有加载出来，先保留当前音色。');
      return;
    }
    if (request !== voiceRequest || !voices.length) return;

    const groups = new Map();
    voices.forEach((voice) => {
      const region = voice.locale?.split('-')[1] ?? '';
      if (!groups.has(region)) groups.set(region, []);
      groups.get(region).push(new Option(voiceLabel(voice), voice.id));
    });
    const preferred = languageOf(lang).region;
    const regions = [...groups.keys()].sort((a, b) => (b === preferred) - (a === preferred));
    const known = voices.some((voice) => voice.id === selected);
    // 换过语音服务时，原来的音色不在列表里：保留它，别悄悄改掉
    select.replaceChildren(...(known || !selected ? [] : [new Option(`当前音色（${selected}）`, selected)]));
    regions.forEach((region) => {
      if (!/^[A-Z]{2}$/.test(region)) {
        select.append(...groups.get(region));
        return;
      }
      const group = document.createElement('optgroup');
      group.label = regionNames.of(region);
      group.append(...groups.get(region));
      select.append(group);
    });
    if (selected) select.value = selected;
    else select.selectedIndex = 0;
  }

  function syncOutputs() {
    $('out-rate').textContent = signed(parseSigned(fields.rate.value), '%');
    $('out-pitch').textContent = signed(parseSigned(fields.pitch.value), 'Hz');
    $('out-temperature').textContent = fields.temperature.value;
  }

  function showError(message) {
    errorEl.textContent = message;
    errorEl.hidden = !message;
  }

  function openEditor(persona) {
    preview.stop();
    editing = persona;
    showError('');
    $('editor-title').textContent = persona ? '编辑角色' : '新建角色';
    deleteButton.hidden = !persona;
    const data = persona ?? {
      name: '', description: '', style: '', habits: '', rules: '',
      language: filter || 'zh', voice_id: '', rate: '+0%', pitch: '+0Hz', temperature: 0.7, max_sentences: 3, greeting: '',
    };
    const codes = data.language in LANGUAGES ? Object.keys(LANGUAGES) : [data.language, ...Object.keys(LANGUAGES)];
    fields.language.replaceChildren(...codes.map((code) => new Option(languageOf(code).name, code)));
    TEXT_FIELDS.forEach((key) => {
      fields[key].value = data[key];
    });
    fields.rate.value = parseSigned(data.rate);
    fields.pitch.value = parseSigned(data.pitch);
    fields.temperature.value = data.temperature;
    fields.max_sentences.value = data.max_sentences;
    form.querySelector('details').open = false;
    syncOutputs();
    dialog.dataset.lang = data.language;
    fillVoices(data.language, data.voice_id);
    dialog.showModal();
    dialog.scrollTop = 0;
  }

  function readForm() {
    return {
      name: fields.name.value.trim(),
      description: fields.description.value.trim(),
      style: fields.style.value.trim(),
      habits: fields.habits.value.trim(),
      rules: fields.rules.value.trim(),
      language: fields.language.value,
      voice_id: fields.voice_id.value,
      rate: signed(parseSigned(fields.rate.value), '%'),
      pitch: signed(parseSigned(fields.pitch.value), 'Hz'),
      volume: editing?.volume ?? '+0%',
      temperature: parseFloat(fields.temperature.value),
      max_sentences: parseInt(fields.max_sentences.value, 10) || 3,
      greeting: fields.greeting.value.trim(),
    };
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const data = readForm();
    const submit = form.querySelector('[type="submit"]');
    submit.disabled = true;
    try {
      const saved = editing ? await api.updatePersona(editing.id, data) : await api.createPersona(data);
      if (filter && filter !== saved.language) filter = '';
      await load();
      dialog.close();
      onSaved(saved);
    } catch (error) {
      showError(`没有保存成功：${error.message}`);
    } finally {
      submit.disabled = false;
    }
  });

  deleteButton.addEventListener('click', async () => {
    if (!confirm(`确定删除「${editing.name}」吗？聊天记录会保留。`)) return;
    try {
      const { id } = editing;
      await api.deletePersona(id);
      await load();
      dialog.close();
      onDeleted(id);
    } catch (error) {
      showError(`没有删除成功：${error.message}`);
    }
  });

  $('btn-cancel').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => preview.stop());
  fields.language.addEventListener('change', () => {
    showError('');
    dialog.dataset.lang = fields.language.value;
    fillVoices(fields.language.value, '');
  });
  ['rate', 'pitch', 'temperature'].forEach((key) => fields[key].addEventListener('input', syncOutputs));
  $('btn-preview').addEventListener('click', (event) => preview.toggle(event.currentTarget, readForm()));

  return {
    load,
    openEditor,
    stopPreview: () => preview.stop(),
    find: (id) => personas.find((persona) => persona.id === id) ?? null,
  };
}
