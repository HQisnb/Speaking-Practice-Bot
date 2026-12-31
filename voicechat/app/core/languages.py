from typing import NamedTuple


class Language(NamedTuple):
    name: str  # 写进系统提示词的名称
    greeting: str  # 试听文本；模型没能及时开场时也用它


LANGUAGES = {
    "zh": Language("中文", "嗨，今天想聊点什么？"),
    "en": Language("英语", "Hey! What would you like to talk about today?"),
    "es": Language("西班牙语", "¡Hola! ¿De qué te apetece hablar hoy?"),
    "fr": Language("法语", "Salut ! De quoi tu veux parler aujourd'hui ?"),
    "it": Language("意大利语", "Ciao! Di cosa ti va di parlare oggi?"),
    "ja": Language("日语", "こんにちは。今日は何を話しましょうか？"),
    "ko": Language("韩语", "안녕하세요! 오늘은 무슨 이야기를 해 볼까요?"),
}
