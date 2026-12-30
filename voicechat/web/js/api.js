async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `请求失败（${response.status}）`);
  }
  return response.status === 204 ? null : response.json();
}

export const api = {
  listPersonas: () => request('/api/personas'),
  createPersona: (form) => request('/api/personas', { method: 'POST', body: JSON.stringify(form) }),
  updatePersona: (id, form) => request(`/api/personas/${id}`, { method: 'PUT', body: JSON.stringify(form) }),
  deletePersona: (id) => request(`/api/personas/${id}`, { method: 'DELETE' }),
  listVoices: (lang) => request(`/api/voices${lang ? `?lang=${encodeURIComponent(lang)}` : ''}`),
  /** text 留空时念该语言的试听文本。 */
  previewUrl: ({ voice_id, language, rate, pitch }, text) =>
    `/api/voices/${encodeURIComponent(voice_id || 'default')}/preview?${new URLSearchParams({
      lang: language, rate, pitch, ...(text && { text }),
    })}`,
  async speak(voice, text) {
    const response = await fetch(this.previewUrl(voice, text));
    if (!response.ok) throw new Error(`请求失败（${response.status}）`);
    return response.arrayBuffer();
  },
  listSessions: () => request('/api/sessions'),
  listMessages: (id) => request(`/api/sessions/${id}/messages`),
  transcribe: (audio, lang) => request(`/api/transcribe?lang=${lang}`, {
    method: 'POST', body: audio, headers: { 'Content-Type': 'application/octet-stream' },
  }),
  askPhrase: (id, text) => request(`/api/sessions/${id}/phrase`, { method: 'POST', body: JSON.stringify({ text }) }),
  reviewSession: (id) => request(`/api/sessions/${id}/review`, { method: 'POST' }),
  deleteSession: (id) => request(`/api/sessions/${id}`, { method: 'DELETE' }),
};
