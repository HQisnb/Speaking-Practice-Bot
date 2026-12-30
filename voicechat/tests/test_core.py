import numpy as np
import pytest

from app.core.prompts import build_messages, build_system_prompt, sanitize_for_tts
from app.core.reasoning import ReasoningFilter
from app.core.splitter import SentenceSplitter, join_sentences
from app.core.vad import FRAME_BYTES, EndpointDetector
from app.models import Message, Persona


def test_splits_on_sentence_end():
    splitter = SentenceSplitter()
    assert splitter.push("你好。") == ["你好。"]
    assert splitter.push("今天") == []
    assert splitter.push("天气不错！") == ["今天天气不错！"]
    assert splitter.flush() == ""


def test_keeps_closing_quote_with_sentence():
    splitter = SentenceSplitter()
    assert splitter.push("他说：“你好。”然后") == ["他说：“你好。”"]
    assert splitter.flush() == "然后"


def test_english_period_needs_following_space():
    splitter = SentenceSplitter()
    assert splitter.push("It costs 3.") == []
    assert splitter.push("14 today. ") == ["It costs 3.14 today."]


def test_long_buffer_falls_back_to_comma():
    splitter = SentenceSplitter(max_chars=10)
    assert splitter.push("一二三四五六七八九十，十一十二") == ["一二三四五六七八九十，"]
    assert splitter.flush() == "十一十二"


def split_all(text: str) -> list[str]:
    """模拟大模型逐字输出。"""
    splitter = SentenceSplitter()
    sentences = [sentence for ch in text for sentence in splitter.push(ch)]
    return sentences + ([tail] if (tail := splitter.flush()) else [])


@pytest.mark.parametrize(
    "text",
    [
        "I met Mr. Smith at 5 p.m. in the U.S. embassy.",
        "El Sr. García vive aquí.",
        "Je me souviens d'un voyage dans un pays où personne ne parlait ma langue.",
    ],
)
def test_latin_sentence_is_not_broken(text):
    assert split_all(text) == [text]


def test_french_closing_quote_stays_with_sentence():
    assert split_all("« Quelle bonne idée ! » dit-il.")[0] == "« Quelle bonne idée ! »"
    assert split_all("« Bonjour ! Ça va ? »") == ["« Bonjour !", "Ça va ? »"]


def test_long_latin_text_is_cut_between_words():
    words = ["palabra"] * 60
    assert " ".join(split_all(" ".join(words))).split() == words


def test_join_sentences_spacing():
    assert join_sentences(["Hello there.", "How are you?"]) == "Hello there. How are you?"
    assert join_sentences(["你好呀。", "很高兴见到你。"]) == "你好呀。很高兴见到你。"


def frame(amplitude: float) -> bytes:
    return np.full(FRAME_BYTES // 2, int(amplitude * 32768), dtype=np.int16).tobytes()


def test_silence_never_starts_speech():
    vad = EndpointDetector()
    assert all(vad.process(frame(0.0)) == "silent" for _ in range(50))


def test_speech_ends_after_silence():
    vad = EndpointDetector()
    events = [vad.process(frame(0.2)) for _ in range(30)]
    assert "speech" in events
    tail = [vad.process(frame(0.0)) for _ in range(40)]
    assert "end" in tail


def test_short_noise_is_discarded():
    vad = EndpointDetector()
    for _ in range(5):
        vad.process(frame(0.2))
    tail = [vad.process(frame(0.0)) for _ in range(40)]
    assert "end" not in tail
    assert "discard" in tail
    assert tail[-1] == "silent"


def test_system_prompt_carries_persona():
    persona = Persona(id="1", name="损友", description="老朋友", style="幽默", habits="说实话", rules="不骂人", language="en")
    prompt = build_system_prompt(persona)
    assert "老朋友" in prompt and "幽默" in prompt and "说实话" in prompt and "不骂人" in prompt
    assert "英语" in prompt


def test_build_messages_keeps_recent_window():
    persona = Persona(id="1", name="p")
    history = [
        Message(id=i, session_id="s", role="user" if i % 2 else "assistant", content=f"m{i}", created_at="")
        for i in range(10)
    ]
    messages = build_messages(persona, history, window=4)
    assert messages[0]["role"] == "system"
    assert [m["content"] for m in messages[1:]] == ["m6", "m7", "m8", "m9"]


def test_sanitize_removes_unreadable_symbols():
    assert sanitize_for_tts("**你好** 😊 `code` https://a.b\n第二行") == "你好 code 第二行"


def test_reasoning_block_is_filtered():
    filtering = ReasoningFilter()
    assert filtering.feed("<think>先想一下</think>你好呀") == "你好呀"


def test_reasoning_block_split_across_chunks():
    filtering = ReasoningFilter()
    assert filtering.feed("<think>") == ""
    assert filtering.feed("想一下") == ""
    assert filtering.feed("</think>正") == "正"
    assert filtering.feed("文") == "文"
    assert filtering.flush() == ""


def test_unclosed_reasoning_block_is_dropped():
    filtering = ReasoningFilter()
    assert filtering.feed("<think>想了很久") == ""
    assert filtering.flush() == ""


def test_text_without_reasoning_is_untouched():
    filtering = ReasoningFilter()
    assert filtering.feed("你好。") == "你好。"
    assert filtering.flush() == ""
