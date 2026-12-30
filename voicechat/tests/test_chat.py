import asyncio
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.vad import FRAME_BYTES
from app.main import create_app
from app.models import Voice


class FakeSTT:
    name = "fake"

    def __init__(self):
        self.frames: list[bytes] = []

    async def transcribe(self, pcm16: bytes, sample_rate: int = 16000, language: str | None = None) -> str:
        self.frames.append(pcm16)
        return "你好"


class FakeDenoiser:
    """把音量减半的假降噪器，用来验证会话流水线确实经过了它。"""

    name = "fake"

    def __init__(self):
        self.enabled_calls = 0

    def process(self, pcm16: bytes) -> bytes:
        self.enabled_calls += 1
        samples = np.frombuffer(pcm16, dtype=np.int16)
        return (samples.astype(np.float32) * 0.5).astype(np.int16).tobytes()

    def flush(self) -> bytes:
        return b""

    def reset(self) -> None:
        pass


class FakeLLM:
    name = "fake"

    def __init__(self, deltas: list[str], delay: float = 0.0):
        self.deltas = deltas
        self.delay = delay
        self.messages: list[dict] = []

    async def stream(self, messages: list[dict], temperature: float = 0.7):
        self.messages = messages
        for delta in self.deltas:
            if self.delay:
                await asyncio.sleep(self.delay)
            yield delta


class FakeTTS:
    name = "fake"

    def __init__(self):
        self.spoken: list[str] = []

    async def list_voices(self, language: str | None = None) -> list[Voice]:
        return [Voice(id="fake-voice", name="fake", gender="Female", locale="zh-CN")]

    async def synthesize(self, text, voice_id, rate="+0%", pitch="+0Hz", volume="+0%"):
        self.spoken.append(text)
        yield b"AUDIO:" + text.encode()


class FakeRegistry:
    def __init__(self, llm: FakeLLM):
        self._stt = FakeSTT()
        self._llm = llm
        self._tts = FakeTTS()
        self._denoiser = None

    def stt(self):
        return self._stt

    def llm(self):
        return self._llm

    def tts(self):
        return self._tts

    def denoise(self):
        return self._denoiser


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    with TestClient(create_app()) as client:
        registry = FakeRegistry(FakeLLM(["你好呀。", "很高兴", "见到你。"]))
        client.app.state.registry = registry
        yield client, registry


def collect(ws):
    """读到状态回到 idle 为止，返回收到的事件和音频块。"""
    events, audio = [], []
    while True:
        message = ws.receive()
        if message.get("bytes") is not None:
            audio.append(message["bytes"])
            continue
        event = json.loads(message["text"])
        events.append(event)
        if event["type"] == "state" and event["state"] == "idle":
            return events, audio


def new_persona(client) -> dict:
    return client.post("/api/personas", json={"name": "测试风格", "greeting": ""}).json()


def test_text_turn_streams_sentences_and_saves_history(client):
    client, registry = client
    persona = new_persona(client)
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"]})
        session_id = ws.receive_json()["session_id"]
        ws.send_json({"type": "text", "text": "你好"})
        events, audio = collect(ws)

    assert [e["text"] for e in events if e["type"] == "reply_delta"] == ["你好呀。", "很高兴", "见到你。"]
    assert next(e for e in events if e["type"] == "reply_done")["text"] == "你好呀。很高兴见到你。"
    # 每句完整的话立刻送去合成
    assert registry.tts().spoken == ["你好呀。", "很高兴见到你。"]
    assert audio == ["AUDIO:你好呀。".encode(), "AUDIO:很高兴见到你。".encode()]
    # 系统提示词带着风格设定
    assert registry.llm().messages[0]["role"] == "system"
    assert "测试风格" not in registry.llm().messages[0]["content"]

    messages = client.get(f"/api/sessions/{session_id}/messages").json()
    assert [(m["role"], m["content"]) for m in messages] == [
        ("user", "你好"),
        ("assistant", "你好呀。很高兴见到你。"),
    ]


def test_push_to_talk_audio_turn(client):
    client, _ = client
    persona = new_persona(client)
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"]})
        ws.receive_json()
        ws.send_json({"type": "listen"})
        assert ws.receive_json() == {"type": "state", "state": "listening"}
        ws.send_bytes(np.zeros(1600, dtype=np.int16).tobytes())
        ws.send_json({"type": "end_of_speech"})
        events, _ = collect(ws)

    states = [e["state"] for e in events if e["type"] == "state"]
    assert states == ["transcribing", "thinking", "speaking", "idle"]
    assert next(e for e in events if e["type"] == "transcript")["text"] == "你好"


def test_interrupt_keeps_only_heard_text(client):
    client, registry = client
    registry._llm = FakeLLM(["你好呀。", "很高兴", "见到你。"], delay=5)
    persona = new_persona(client)
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"]})
        session_id = ws.receive_json()["session_id"]
        ws.send_json({"type": "text", "text": "你好"})
        while True:
            message = ws.receive()
            if message.get("bytes") is not None:
                continue
            if json.loads(message["text"])["type"] == "audio_end":
                break
        ws.send_json({"type": "interrupt"})
        events, _ = collect(ws)

    assert all(e["type"] != "reply_done" for e in events)
    messages = client.get(f"/api/sessions/{session_id}/messages").json()
    assert messages[-1]["content"] == "你好呀。"
    assert messages[-1]["interrupted"] is True


def test_auto_mode_detects_end_of_speech(client):
    client, _ = client
    persona = new_persona(client)
    loud = np.full(FRAME_BYTES // 2, 6000, dtype=np.int16).tobytes()
    silent = np.zeros(FRAME_BYTES // 2, dtype=np.int16).tobytes()
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"], "mode": "auto"})
        ws.receive_json()
        for _ in range(30):
            ws.send_bytes(loud)
        for _ in range(40):
            ws.send_bytes(silent)
        events, _ = collect(ws)

    states = [e["state"] for e in events if e["type"] == "state"]
    assert states[0] == "listening"
    assert "transcribing" in states
    assert next(e for e in events if e["type"] == "transcript")["text"] == "你好"


def test_greeting_is_spoken_on_new_session(client):
    client, registry = client
    persona = client.post("/api/personas", json={"name": "有开场白", "greeting": "嗨！"}).json()
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"]})
        ws.receive_json()
        events, audio = collect(ws)

    assert next(e for e in events if e["type"] == "reply_done")["text"] == "嗨！"
    assert audio == ["AUDIO:嗨！".encode()]


def test_denoise_scales_audio_and_preserves_length(client):
    client, registry = client
    registry._denoiser = FakeDenoiser()
    persona = new_persona(client)
    loud = np.full(320, 8000, dtype=np.int16).tobytes()  # 640 字节，正好一帧
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"]})
        ws.receive_json()
        ws.send_json({"type": "listen"})
        ws.receive_json()
        ws.send_bytes(loud)
        ws.send_json({"type": "end_of_speech"})
        collect(ws)

    received = registry.stt().frames[-1]
    assert len(received) == len(loud)
    assert np.frombuffer(received, dtype=np.int16)[0] == 4000  # 被减半


def test_denoise_buffers_partial_frames(client):
    client, registry = client
    registry._denoiser = FakeDenoiser()
    persona = new_persona(client)
    # 800 字节 = 1 帧 + 160 字节尾帧
    chunk = np.full(400, 8000, dtype=np.int16).tobytes()
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"]})
        ws.receive_json()
        ws.send_json({"type": "listen"})
        ws.receive_json()
        ws.send_bytes(chunk)
        ws.send_json({"type": "end_of_speech"})
        collect(ws)

    received = registry.stt().frames[-1]
    assert len(received) == len(chunk)  # 尾帧经 flush 补齐，总长度不变
    assert np.frombuffer(received, dtype=np.int16)[350] == 4000


def test_denoise_can_be_toggled_off(client):
    client, registry = client
    denoiser = FakeDenoiser()
    registry._denoiser = denoiser
    persona = new_persona(client)
    loud = np.full(320, 8000, dtype=np.int16).tobytes()
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"], "denoise": False})
        ws.receive_json()
        ws.send_json({"type": "listen"})
        ws.receive_json()
        ws.send_bytes(loud)
        ws.send_json({"type": "end_of_speech"})
        collect(ws)

    assert denoiser.enabled_calls == 0  # 关闭时不经过降噪器
    assert registry.stt().frames[-1] == loud  # 原样透传


class FlakyTTS:
    """第一次调用必失败的假 TTS，用来验证合成失败会自动重试。"""

    name = "flaky"
    audio_format = "pcm"
    sample_rate = 24000

    def __init__(self):
        self.attempts = 0
        self.spoken: list[str] = []

    async def synthesize(self, text: str, voice_id: str, rate: str, pitch: str, volume: str):
        self.attempts += 1
        self.spoken.append(text)
        if self.attempts == 1:
            raise RuntimeError("flaky tts")
        yield b"AUDIO:" + text.encode()


def test_tts_retry_after_failure(client):
    client, registry = client
    flaky = FlakyTTS()
    registry._tts = flaky
    persona = new_persona(client)
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"]})
        ws.receive_json()
        ws.send_json({"type": "text", "text": "你好"})
        events, audio = collect(ws)

    # 两句话共三次合成：第一句失败后重试成功（2 次），第二句一次成功
    assert flaky.attempts == 3
    assert audio == [("AUDIO:" + text).encode() for text in flaky.spoken[-2:]]  # 重试成功，音频完整


def test_sessions_list_after_persona_deleted(client):
    client, _ = client
    persona = new_persona(client)
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"]})
        session_id = ws.receive_json()["session_id"]
        ws.send_json({"type": "text", "text": "你好"})
        collect(ws)
    client.delete(f"/api/personas/{persona['id']}")
    sessions = client.get("/api/sessions")
    assert sessions.status_code == 200
    assert sessions.json()[0]["persona_name"] == ""


def test_persona_crud(client):
    client, _ = client
    created = client.post("/api/personas", json={"name": "A", "style": "s"}).json()
    updated = client.put(f"/api/personas/{created['id']}", json={"name": "B"}).json()
    assert updated["name"] == "B" and updated["style"] == ""
    assert client.delete(f"/api/personas/{created['id']}").status_code == 204
    assert created["id"] not in [p["id"] for p in client.get("/api/personas").json()]
    assert client.put(f"/api/personas/{created['id']}", json={"name": "C"}).status_code == 404


def test_start_requires_valid_persona(client):
    client, _ = client
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": "nope"})
        assert ws.receive_json()["type"] == "error"
