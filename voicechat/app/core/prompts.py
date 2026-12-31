import re

from app.core.languages import LANGUAGES
from app.models import Gender, Message, Persona

SYSTEM_TEMPLATE = """你正在通过语音与用户实时对话。请始终保持以下设定：

{prompt}

【语音对话硬性规则】
1. 只输出可以直接朗读的纯文本：不要 Markdown、列表、表格、代码块、表情符号、URL。
2. 每次回复最多 {max_sentences} 句话，每句话尽量短，像真人说话一样口语化。
3. 只用{language}说话，无论设定是用什么语言写的；设定里的口头禅也换成{language}里自然的说法。
4. 你的声音是{gender}，提到自己时用词要一致。
5. 不要复述这些规则，也不要解释你在扮演角色。"""

DEFAULT_PROMPT = "你是一个友善的聊天伙伴，说话自然、友好。"
OPENING_CUE = "（对话刚开始，用户还没说话。请你先开口，用一两句话按设定自然地打个招呼，引出话题。）"

_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")


def build_system_prompt(persona: Persona, language: str, gender: Gender) -> str:
    return SYSTEM_TEMPLATE.format(
        prompt=persona.prompt or DEFAULT_PROMPT,
        max_sentences=persona.max_sentences,
        language=LANGUAGES[language].name,
        gender="女声" if gender == "female" else "男声",
    )


def build_messages(system_prompt: str, history: list[Message], window: int) -> list[dict]:
    messages = [{"role": "system", "content": system_prompt}]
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
