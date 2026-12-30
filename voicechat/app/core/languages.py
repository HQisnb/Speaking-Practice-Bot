from typing import NamedTuple


class Language(NamedTuple):
    name: str  # 写进系统提示词的名称
    voice: str  # edge-tts 默认音色
    preview: str  # 试听文本


LANGUAGES = {
    "zh": Language("中文", "zh-CN-XiaoxiaoNeural", "你好，很高兴和你聊天。"),
    "en": Language("英语", "en-US-AriaNeural", "Hello, nice to talk with you."),
    "es": Language("西班牙语", "es-ES-ElviraNeural", "Hola, me alegra mucho hablar contigo."),
    "fr": Language("法语", "fr-FR-YvetteNeural", "Bonjour, ravie de discuter avec toi."),
    "ja": Language("日语", "ja-JP-NanamiNeural", "こんにちは、お話しできて嬉しいです。"),
    "ko": Language("韩语", "ko-KR-SunHiNeural", "안녕하세요, 만나서 반가워요."),
    "de": Language("德语", "de-DE-TanjaNeural", "Hallo, schön, mit dir zu sprechen."),
}
