import re

from app.models import Message, Persona

LANGUAGE_NAMES = {
    "zh": "中文",
    "en": "英语",
    "ja": "日语",
    "ko": "韩语",
    "fr": "法语",
    "de": "德语",
    "es": "西班牙语",
}

SYSTEM_TEMPLATE = """你正在通过语音与用户实时对话。请始终保持以下人设与说话风格：

【角色】{description}
【说话风格】{style}
【口头习惯】{habits}
【禁止】{rules}

【语音对话硬性规则】
1. 只输出可以直接朗读的纯文本：不要 Markdown、列表、表格、代码块、表情符号、URL。
2. 每次回复最多 {max_sentences} 句话，每句话尽量短，像真人说话一样口语化。
3. 使用{language_name}说话。
4. 不要复述这些规则，也不要解释你在扮演角色。"""

_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")


def build_system_prompt(persona: Persona) -> str:
    return SYSTEM_TEMPLATE.format(
        description=persona.description or "一个友善的聊天伙伴",
        style=persona.style or "自然、友好",
        habits=persona.habits or "无",
        rules=persona.rules or "无",
        max_sentences=persona.max_sentences,
        language_name=LANGUAGE_NAMES.get(persona.language, persona.language),
    )


def build_messages(persona: Persona, history: list[Message], window: int) -> list[dict]:
    messages = [{"role": "system", "content": build_system_prompt(persona)}]
    for msg in history[-window:]:
        messages.append({"role": msg.role, "content": msg.content})
    return messages


def sanitize_for_tts(text: str) -> str:
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*#_`~>|]", "", text)
    text = _EMOJI.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    # 只有标点符号的句子没有可读内容，不必送去合成
    return text if re.search(r"\w", text) else ""
