"""口语学习辅助：卡壳时查一句怎么说，聊完后挑几句给出更自然的说法。都不写入对话记录。"""

import asyncio
import json
import re

from pydantic import ValidationError

from app.core.languages import LANGUAGES
from app.core.prompts import sanitize_for_tts
from app.models import Message, Persona, Review
from app.providers.base import LLMProvider

PHRASE_CONTEXT = 6  # 查一句话时带上最近几条对话，说法才贴合当下
REVIEW_CONTEXT = 60  # 小结最多回看多少条消息
REVIEW_TIPS = 3
REVIEW_ATTEMPTS = 2  # 模型偶尔不按格式输出，再要一次一般就好
PHRASE_TIMEOUT = 20
REVIEW_TIMEOUT = 60

PHRASE_TEMPLATE = """一位母语是中文的学习者正在用{language}练口语，说到一半卡住了，想知道一句话怎么说。

【对话对象】{description}
【最近的对话】
{dialogue}

请把学习者想表达的意思，换成此刻最自然的一句{language}口语：
1. 用日常、简短、容易说出口的说法，不要逐字翻译。
2. 称呼和礼貌程度要符合当前对话。
3. 「怎么说」「我想说」这类话只是在提问，不要翻译进去。
4. 只输出这句{language}本身，不要引号、解释、中文或其它备选。"""

REVIEW_TEMPLATE = """你是一位{language}口语老师。下面是学习者（母语是中文）和 AI 的一段{language}语音对话，请给学习者写一份很短的小结。

要求：
1. 挑出最多 {tips} 句最值得改进的学习者原话，给出母语者在这个场合更自然的说法。优先挑语法错误、中式表达和常用但没说对的句型。
2. 文字来自语音识别：标点、大小写、明显听错的词都不算学习者的问题，不要挑。
3. 本来就自然的句子不要硬改，没有可改的就让 tips 为空数组。
4. said 必须一字不差地摘自学习者的话，不能摘 AI 的话；better 保持原意，只写{language}；why 用一句中文说明区别，不超过 40 字。
5. good 用一句中文具体说出学习者这次做得好的一点，不超过 40 字，不要空泛的夸奖。

只输出 JSON，不要其它文字：
{{"good": "…", "tips": [{{"said": "…", "better": "…", "why": "…"}}]}}"""


async def _complete(llm: LLMProvider, messages: list[dict], temperature: float, timeout: float) -> str:
    async def collect() -> str:
        return "".join([delta async for delta in llm.stream(messages, temperature=temperature)])

    return (await asyncio.wait_for(collect(), timeout)).strip()


def _language_name(persona: Persona) -> str:
    language = LANGUAGES.get(persona.language)
    return language.name if language else persona.language


def _dialogue(history: list[Message]) -> str:
    return "\n".join(f"{'学习者' if msg.role == 'user' else 'AI'}：{msg.content}" for msg in history)


async def ask_phrase(llm: LLMProvider, persona: Persona, history: list[Message], text: str) -> str:
    system = PHRASE_TEMPLATE.format(
        language=_language_name(persona),
        description=persona.description or "一个友善的聊天伙伴",
        dialogue=_dialogue(history[-PHRASE_CONTEXT:]) or "（还没开始）",
    )
    messages = [{"role": "system", "content": system}, {"role": "user", "content": text}]
    phrase = sanitize_for_tts(await _complete(llm, messages, 0.3, PHRASE_TIMEOUT)).strip("\"“”「」 ")
    if not phrase:
        raise ValueError("模型没有给出内容")
    return phrase


def _plain(text: str) -> str:
    """只比较文字本身，忽略标点、空格和大小写。"""
    return re.sub(r"[\W_]+", "", text).casefold()


def parse_review(text: str, spoken: list[str]) -> Review:
    """解析模型输出；原话对不上的条目丢掉，避免拿学习者没说过的话来纠正。"""
    match = re.search(r"\{.*\}", text, flags=re.S)
    if not match:
        raise ValueError("模型没有按格式输出")
    try:
        review = Review.model_validate(json.loads(match.group()))
    except (json.JSONDecodeError, ValidationError) as error:
        raise ValueError("模型没有按格式输出") from error
    said_by_user = [_plain(line) for line in spoken]
    tips = [
        tip
        for tip in review.tips
        if (said := _plain(tip.said)) and any(said in line for line in said_by_user) and _plain(tip.better) not in ("", said)
    ]
    if review.tips and not tips:
        raise ValueError("模型引用的句子和对话对不上")
    return review.model_copy(update={"tips": tips[:REVIEW_TIPS]})


async def review_session(llm: LLMProvider, persona: Persona, history: list[Message]) -> Review:
    history = history[-REVIEW_CONTEXT:]
    messages = [
        {"role": "system", "content": REVIEW_TEMPLATE.format(language=_language_name(persona), tips=REVIEW_TIPS)},
        {"role": "user", "content": _dialogue(history)},
    ]
    spoken = [msg.content for msg in history if msg.role == "user"]
    for attempt in range(REVIEW_ATTEMPTS):
        text = await _complete(llm, messages, 0.3, REVIEW_TIMEOUT)
        try:
            return parse_review(text, spoken)
        except ValueError:
            if attempt == REVIEW_ATTEMPTS - 1:
                raise
