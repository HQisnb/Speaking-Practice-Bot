import { api } from './api.js';

const GENDERS = { Female: '女', Male: '男' };

function signed(value, unit) {
  return `${value >= 0 ? '+' : ''}${value}${unit}`;
}

function parseSigned(text) {
  return parseInt(text, 10) || 0;
}

export function createPersonaPanel({ onSelect, onChanged }) {
  const listEl = document.getElementById('persona-list');
  const editorEl = document.getElementById('persona-editor');
  const form = document.getElementById('persona-form');
  const fields = form.elements;
  const deleteButton = document.getElementById('btn-delete');
  const voicesByLang = {};
  let personas = [];
  let selectedId = null;
  let editingId = null;

  function current() {
    return personas.find((persona) => persona.id === selectedId) || null;
  }

  function render() {
    listEl.innerHTML = '';
    personas.forEach((persona) => {
      const li = document.createElement('li');
      li.classList.toggle('active', persona.id === selectedId);

      const info = document.createElement('div');
      info.className = 'info';
      const title = document.createElement('span');
      title.className = 'title';
      title.textContent = persona.name;
      const sub = document.createElement('span');
      sub.className = 'sub';
      sub.textContent = persona.style;
      info.append(title, sub);

      const edit = document.createElement('button');
      edit.type = 'button';
      edit.className = 'ghost';
      edit.textContent = '编辑';
      edit.addEventListener('click', (event) => {
        event.stopPropagation();
        openEditor(persona);
      });

      li.append(info, edit);
      li.addEventListener('click', () => select(persona.id));
      listEl.append(li);
    });
  }

  function select(id) {
    selectedId = id;
    render();
    onSelect(current());
  }

  async function load() {
    personas = await api.listPersonas();
    render();
    return personas;
  }

  async function fillVoices(lang, selected) {
    voicesByLang[lang] ??= await api.listVoices(lang);
    const voices = voicesByLang[lang];
    fields.voice_id.innerHTML = '';
    if (!voices.length) {
      const option = document.createElement('option');
      option.value = '';
      option.textContent = '未获取到音色';
      fields.voice_id.append(option);
      return;
    }
    voices.forEach((voice) => {
      const option = document.createElement('option');
      option.value = voice.id;
      const shortName = voice.name.match(/Microsoft (\w+)/)?.[1] ?? voice.name;
      const gender = GENDERS[voice.gender] ? `${GENDERS[voice.gender]} · ` : '';
      option.textContent = `${shortName}（${gender}${voice.locale}）`;
      fields.voice_id.append(option);
    });
    if (voices.some((voice) => voice.id === selected)) fields.voice_id.value = selected;
  }

  function syncOutputs() {
    document.getElementById('out-rate').textContent = signed(parseSigned(fields.rate.value), '%');
    document.getElementById('out-pitch').textContent = signed(parseSigned(fields.pitch.value), 'Hz');
    document.getElementById('out-temperature').textContent = fields.temperature.value;
  }

  async function openEditor(persona) {
    editingId = persona?.id ?? null;
    document.getElementById('editor-title').textContent = persona ? '编辑风格' : '新建风格';
    deleteButton.classList.toggle('hidden', !persona);
    const data = persona ?? {
      name: '', description: '', style: '', habits: '', rules: '',
      language: 'zh', voice_id: '', rate: '+0%', pitch: '+0Hz', temperature: 0.7, max_sentences: 3, greeting: '',
    };
    ['name', 'description', 'style', 'habits', 'rules', 'language', 'greeting'].forEach((key) => {
      fields[key].value = data[key];
    });
    fields.rate.value = parseSigned(data.rate);
    fields.pitch.value = parseSigned(data.pitch);
    fields.temperature.value = data.temperature;
    fields.max_sentences.value = data.max_sentences;
    syncOutputs();
    editorEl.classList.remove('hidden');
    await fillVoices(data.language, data.voice_id);
  }

  function closeEditor() {
    editorEl.classList.add('hidden');
    editingId = null;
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
      volume: '+0%',
      temperature: parseFloat(fields.temperature.value),
      max_sentences: parseInt(fields.max_sentences.value, 10) || 3,
      greeting: fields.greeting.value.trim(),
    };
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const data = readForm();
    const saved = editingId ? await api.updatePersona(editingId, data) : await api.createPersona(data);
    await load();
    closeEditor();
    onChanged();
    select(saved.id);
  });

  deleteButton.addEventListener('click', async () => {
    if (!editingId || !confirm('确定删除这个风格吗？')) return;
    const deletedSelected = editingId === selectedId;
    await api.deletePersona(editingId);
    await load();
    closeEditor();
    onChanged();
    if (deletedSelected) {
      if (personas.length) select(personas[0].id);
      else onSelect(null);
    }
  });

  document.getElementById('btn-new-persona').addEventListener('click', () => openEditor(null));
  document.getElementById('btn-cancel').addEventListener('click', closeEditor);
  fields.language.addEventListener('change', () => fillVoices(fields.language.value, ''));
  ['rate', 'pitch', 'temperature'].forEach((key) => fields[key].addEventListener('input', syncOutputs));
  document.getElementById('btn-preview').addEventListener('click', () => {
    if (fields.voice_id.value) new Audio(`/api/voices/${encodeURIComponent(fields.voice_id.value)}/preview`).play();
  });

  return { load, select, current, all: () => personas };
}
