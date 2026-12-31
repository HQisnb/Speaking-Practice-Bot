/** 界面上可选的对话语言。hello 用作头像文字，pause 是自动聆听时停顿多少毫秒算说完：外语边想边说，要多等一会儿。 */
export const LANGUAGES = {
  zh: { name: '中文', native: '中文', hello: '嗨', pause: 450 },
  en: { name: '英语', native: 'English', hello: 'Hi', pause: 1000 },
  es: { name: '西班牙语', native: 'Español', hello: 'Hola', pause: 1000 },
  fr: { name: '法语', native: 'Français', hello: 'Salut', pause: 1000 },
  it: { name: '意大利语', native: 'Italiano', hello: 'Ciao', pause: 1000 },
  ja: { name: '日语', native: '日本語', hello: 'やあ', pause: 1000 },
  ko: { name: '韩语', native: '한국어', hello: '안녕', pause: 1000 },
};

export function languageOf(code) {
  return LANGUAGES[code] ?? { name: code, native: code, hello: '···', pause: 1000 };
}

export function writeHello(el, code) {
  el.textContent = languageOf(code).hello;
  el.lang = code;
}
