/**
 * 界面上可选的对话语言。hello 用作头像文字，region 是音色列表里排在最前的地区，
 * pause 是自动聆听时停顿多少毫秒算说完：外语边想边说，要多等一会儿。
 */
export const LANGUAGES = {
  zh: { name: '中文', native: '中文', hello: '嗨', region: 'CN', pause: 450 },
  en: { name: '英语', native: 'English', hello: 'Hi', region: 'US', pause: 1000 },
  es: { name: '西班牙语', native: 'Español', hello: 'Hola', region: 'ES', pause: 1000 },
  fr: { name: '法语', native: 'Français', hello: 'Salut', region: 'FR', pause: 1000 },
  ja: { name: '日语', native: '日本語', hello: 'やあ', region: 'JP', pause: 1000 },
  ko: { name: '韩语', native: '한국어', hello: '안녕', region: 'KR', pause: 1000 },
};

export function languageOf(code) {
  return LANGUAGES[code] ?? { name: code, native: code, hello: '···', region: '', pause: 1000 };
}

/** 头像上的招呼：取角色自己开场白的第一句（哟 / Qué onda / Bonjour），太长或没有就用该语言的招呼。 */
export function writeHello(el, persona) {
  const opening = (persona.greeting ?? '').replace(/^[¡¿\s]+/, '').match(/^[^!！,，.。?？…~～]+/)?.[0].trim() ?? '';
  const width = (text) => [...text].reduce((sum, char) => sum + (char > '\u2e80' ? 2 : 1), 0);
  const word = opening && width(opening) <= 9 ? opening : languageOf(persona.language).hello;
  el.textContent = word;
  el.lang = persona.language;
  el.classList.toggle('long', width(word) > 5);
}
