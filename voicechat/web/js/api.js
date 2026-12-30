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
  listSessions: () => request('/api/sessions'),
  listMessages: (id) => request(`/api/sessions/${id}/messages`),
  deleteSession: (id) => request(`/api/sessions/${id}`, { method: 'DELETE' }),
};
