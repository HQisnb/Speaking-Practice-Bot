import { api } from './api.js?v=20270102';
import { button, preview } from './voices.js?v=20270102';

function signed(value, unit) {
  return `${value >= 0 ? '+' : ''}${value}${unit}`;
}

function parseSigned(text) {
  return parseInt(text, 10) || 0;
}

export function createPersonaPanel({ getSpeaker, onSelect, onSaved, onDeleted }) {
  const $ = (id) => document.getElementById(id);
  const listEl = $('persona-list');
  const dialog = $('persona-editor');
  const form = $('persona-form');
  const errorEl = $('editor-error');
  const fields = form.elements;
  const deleteButton = $('btn-delete');
  let personas = [];
  let editing = null;
  let previewSpeaker = null;

  // ---------- 风格卡片 ----------

  function render() {
    listEl.replaceChildren(...personas.map(renderCard), renderNewCard());
  }

  function renderCard(persona) {
    const li = document.createElement('li');
    li.className = 'card';
    const main = button('', 'card-main', () => onSelect(persona));
    const name = document.createElement('span');
    name.className = 'name';
    name.textContent = persona.name;
    const about = document.createElement('span');
    about.className = 'about';
    about.textContent = persona.prompt || '还没写提示词，先当普通朋友聊';
    main.append(name, about);
    const edit = button('编辑', 'text', () => openEditor(persona));
    edit.setAttribute('aria-label', `编辑${persona.name}`);
    li.append(main, edit);
    return li;
  }

  function renderNewCard() {
    const li = document.createElement('li');
    li.className = 'card card-new';
    li.append(button('写一个新风格', 'card-main', () => openEditor(null)));
    return li;
  }

  async function load() {
    personas = await api.listPersonas();
    render();
    return personas;
  }

  // ---------- 编辑 ----------

  function syncOutputs() {
    $('out-rate').textContent = signed(parseSigned(fields.rate.value), '%');
    $('out-pitch').textContent = signed(parseSigned(fields.pitch.value), 'Hz');
    $('out-temperature').textContent = fields.temperature.value;
  }

  function showError(message) {
    errorEl.textContent = message;
    errorEl.hidden = !message;
  }

  /** speaker 是试听用的语言和声音，从对话里打开时就是正在聊的那个。 */
  function openEditor(persona, speaker = getSpeaker()) {
    preview.stop();
    editing = persona;
    previewSpeaker = speaker;
    showError('');
    $('editor-title').textContent = persona ? '编辑风格' : '新建风格';
    deleteButton.hidden = !persona;
    const data = persona ?? {
      name: '', prompt: '', rate: '+0%', pitch: '+0Hz', temperature: 0.7, max_sentences: 3, speaks_first: true,
    };
    fields.name.value = data.name;
    fields.prompt.value = data.prompt;
    fields.rate.value = parseSigned(data.rate);
    fields.pitch.value = parseSigned(data.pitch);
    fields.temperature.value = data.temperature;
    fields.max_sentences.value = data.max_sentences;
    fields.speaks_first.checked = data.speaks_first;
    form.querySelector('details').open = false;
    syncOutputs();
    dialog.dataset.lang = speaker.language;
    dialog.showModal();
    dialog.scrollTop = 0;
  }

  function readForm() {
    return {
      name: fields.name.value.trim(),
      prompt: fields.prompt.value.trim(),
      rate: signed(parseSigned(fields.rate.value), '%'),
      pitch: signed(parseSigned(fields.pitch.value), 'Hz'),
      volume: editing?.volume ?? '+0%',
      temperature: parseFloat(fields.temperature.value),
      max_sentences: parseInt(fields.max_sentences.value, 10) || 3,
      speaks_first: fields.speaks_first.checked,
    };
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const data = readForm();
    const submit = form.querySelector('[type="submit"]');
    submit.disabled = true;
    try {
      const saved = editing ? await api.updatePersona(editing.id, data) : await api.createPersona(data);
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
  ['rate', 'pitch', 'temperature'].forEach((key) => fields[key].addEventListener('input', syncOutputs));
  $('btn-preview').addEventListener('click', (event) => {
    preview.toggle(event.currentTarget, { ...readForm(), ...previewSpeaker });
  });

  return {
    load,
    openEditor,
    find: (id) => personas.find((persona) => persona.id === id) ?? null,
  };
}
