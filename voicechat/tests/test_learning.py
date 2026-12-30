"""学习辅助：查一句怎么说、聊天小结、说完判定的停顿时长。"""

import json

import numpy as np
import pytest
from test_chat import FakeLLM, client, collect  # noqa: F401

from app.core.learning import parse_review
from app.core.vad import FRAME_MS, EndpointDetector
from test_core import frame

REVIEW = {
    "good": "主动反问了对方，对话接得很自然。",
    "tips": [{"said": "I very like coffee", "better": "I really like coffee.", "why": "very 不能直接修饰动词。"}],
}


class ScriptedLLM:
    """每次调用依次返回一段完整输出。"""

    name = "scripted"

    def __init__(self, *outputs: str):
        self.outputs = list(outputs)
        self.calls: list[list[dict]] = []

    async def stream(self, messages, temperature=0.7):
        self.calls.append(messages)
        output = self.outputs.pop(0)
        for start in range(0, len(output), 7):
            yield output[start : start + 7]


class BrokenLLM:
    name = "broken"

    async def stream(self, messages, temperature=0.7):
        raise RuntimeError("model overloaded")
        yield ""


def start_session(client, *texts: str, language: str = "en") -> str:
    form = {"name": "陪练", "description": "a barista", "language": language}
    persona = client.post("/api/personas", json=form).json()
    session = client.app.state.store.create_session(persona["id"])
    for text in texts:
        client.app.state.store.add_message(session.id, "user", text)
        client.app.state.store.add_message(session.id, "assistant", "Nice! What else?")
    return session.id


# ---------- 这句怎么说 ----------


def test_phrase_uses_conversation_but_stays_out_of_history(client):
    client, registry = client
    registry._llm = ScriptedLLM('"Could I get this to go?"\n')
    session_id = start_session(client, "Hi, one latte please")

    response = client.post(f"/api/sessions/{session_id}/phrase", json={"text": "打包带走怎么说"})
    assert response.json() == {"text": "Could I get this to go?"}
    system, question = registry._llm.calls[0]
    assert "英语" in system["content"] and "a barista" in system["content"]
    assert "one latte please" in system["content"]
    assert question["content"] == "打包带走怎么说"
    assert len(client.get(f"/api/sessions/{session_id}/messages").json()) == 2


def test_phrase_errors(client):
    client, registry = client
    session_id = start_session(client, "Hi")
    assert client.post("/api/sessions/nope/phrase", json={"text": "你好"}).status_code == 404
    assert client.post(f"/api/sessions/{session_id}/phrase", json={"text": ""}).status_code == 422
    registry._llm = BrokenLLM()
    response = client.post(f"/api/sessions/{session_id}/phrase", json={"text": "你好"})
    assert (response.status_code, response.json()["detail"]) == (502, "model overloaded")
    registry._llm = ScriptedLLM("……")
    assert client.post(f"/api/sessions/{session_id}/phrase", json={"text": "你好"}).status_code == 502


def test_transcribe_uses_requested_language(client):
    client, registry = client
    seen = []

    async def transcribe(pcm16, sample_rate=16000, language=None):
        seen.append((len(pcm16), language))
        return " 我想打包 "

    registry._stt.transcribe = transcribe
    pcm = np.zeros(1600, dtype=np.int16).tobytes()
    assert client.post("/api/transcribe", content=pcm).json() == {"text": "我想打包"}
    assert seen == [(3200, "zh")]
    assert client.post("/api/transcribe", content=b"").json() == {"text": ""}
    assert client.post("/api/transcribe", content=bytes(16000 * 2 * 61)).status_code == 413
    assert len(seen) == 1


def test_preview_speaks_given_text(client):
    client, _ = client
    response = client.get("/api/voices/default/preview", params={"lang": "en", "text": "To go, please."})
    assert response.content == b"AUDIO:To go, please."


# ---------- 聊天小结 ----------


def test_review_is_cached_until_new_message(client):
    client, registry = client
    registry._llm = ScriptedLLM(f"```json\n{json.dumps(REVIEW)}\n```", json.dumps({"good": "继续保持。", "tips": []}))
    session_id = start_session(client, "I very like coffee.", "And you?")

    url = f"/api/sessions/{session_id}/review"
    assert client.post(url).json() == REVIEW
    assert client.post(url).json() == REVIEW
    assert len(registry._llm.calls) == 1
    assert "学习者：I very like coffee." in registry._llm.calls[0][1]["content"]

    client.app.state.store.add_message(session_id, "user", "See you")
    assert client.post(url).json()["good"] == "继续保持。"

    client.delete(f"/api/sessions/{session_id}")
    assert client.post(url).status_code == 404


def test_review_retries_bad_output_once(client):
    client, registry = client
    session_id = start_session(client, "I very like coffee.")
    registry._llm = ScriptedLLM("好的，下面是小结", json.dumps(REVIEW))
    assert client.post(f"/api/sessions/{session_id}/review").json() == REVIEW

    session_id = start_session(client, "I very like coffee.")
    registry._llm = ScriptedLLM("不是 JSON", "{坏的}")
    response = client.post(f"/api/sessions/{session_id}/review")
    assert (response.status_code, response.json()["detail"]) == (502, "模型没有按格式输出")


def test_review_needs_user_messages(client):
    client, registry = client
    registry._llm = ScriptedLLM()
    assert client.post(f"/api/sessions/{start_session(client)}/review").status_code == 409


def test_review_drops_sentences_the_user_never_said():
    tip = REVIEW["tips"][0]
    invented = {"said": "I goes home", "better": "I went home", "why": ""}
    unchanged = {"said": "and you", "better": "And you?", "why": ""}
    spoken = ["I very like coffee.", "And you?"]
    review = parse_review(json.dumps({"good": "", "tips": [invented, unchanged, tip]}), spoken)
    assert [item.said for item in review.tips] == ["I very like coffee"]
    with pytest.raises(ValueError):
        parse_review(json.dumps({"good": "", "tips": [invented]}), spoken)
    assert len(parse_review(json.dumps({"tips": [tip] * 5}), spoken).tips) == 3


# ---------- 停顿时长 ----------


def silence_until_end(vad: EndpointDetector) -> int:
    for _ in range(30):
        vad.process(frame(0.2))
    for count in range(1, 300):
        if vad.process(frame(0.0)) == "end":
            return count * FRAME_MS
    raise AssertionError("一直没有判定说完")


def test_silence_length_is_adjustable_and_clamped():
    vad = EndpointDetector()
    assert silence_until_end(vad) == 440
    vad.set_silence(1000)
    assert silence_until_end(vad) == 1000
    vad.set_silence(10)
    assert silence_until_end(vad) == 300
    vad.set_silence(99999)
    assert silence_until_end(vad) == 3000


def test_pause_setting_applies_to_auto_mode(client):
    client, registry = client
    registry._llm = FakeLLM(["Hi."])
    persona = client.post("/api/personas", json={"name": "陪练", "language": "en"}).json()
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"], "mode": "auto", "pause_ms": 1000})
        ws.receive_json()
        # 中间停 0.8 秒不算说完，前后两段合成一句
        for amplitude, frames in ((0.2, 30), (0.0, 40), (0.2, 30), (0.0, 50)):
            for _ in range(frames):
                ws.send_bytes(frame(amplitude))
        events, _ = collect(ws)
        assert [e["type"] for e in events].count("transcript") == 1
        assert len(registry._stt.frames[0]) >= 640 * 145

        ws.send_json({"type": "pause", "ms": 400})
        for amplitude, frames in ((0.2, 30), (0.0, 20)):
            for _ in range(frames):
                ws.send_bytes(frame(amplitude))
        events, _ = collect(ws)
        assert [e["type"] for e in events].count("transcript") == 1


def test_looking_up_a_phrase_discards_half_sentence(client):
    client, registry = client
    persona = client.post("/api/personas", json={"name": "陪练", "language": "en"}).json()
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"], "mode": "auto", "pause_ms": 1000})
        ws.receive_json()
        for _ in range(30):
            ws.send_bytes(frame(0.2))
        assert ws.receive_json() == {"type": "state", "state": "listening"}
        ws.send_json({"type": "interrupt", "discard": True})
        assert ws.receive_json() == {"type": "state", "state": "idle"}
        for _ in range(60):
            ws.send_bytes(frame(0.0))
        ws.send_json({"type": "text", "text": "Hi"})
        assert ws.receive_json() == {"type": "transcript", "text": "Hi"}
    assert registry._stt.frames == []
