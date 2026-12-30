"""多语言相关：内置角色、按语言选择语音合成、试听、老数据库升级。"""

import asyncio
import sqlite3

import pytest
from test_chat import client  # noqa: F401

from app.config import Settings
from app.core.languages import LANGUAGES
from app.providers import tts_edge
from app.providers.registry import ProviderRegistry
from app.store.db import DEFAULT_PERSONAS, SessionStore, make_title


def names(store):
    return [persona.name for persona in store.list_personas()]


def test_fresh_database_has_spanish_and_french_presets(tmp_path):
    personas = SessionStore(tmp_path / "new.db").list_personas()
    assert {persona.language for persona in personas} == {"zh", "en", "es", "fr"}
    for persona in personas:
        assert persona.voice_id.startswith(f"{persona.language}-")


def test_existing_database_gets_only_new_presets(tmp_path):
    path = tmp_path / "old.db"
    store = SessionStore(path)
    for persona in store.list_personas():
        if persona.name != "英语口语陪练":  # 模拟 v1 用户：没有新角色，还删掉了两个旧角色
            store.delete_persona(persona.id)
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 1")

    expected = ["英语口语陪练"] + [form.name for form in DEFAULT_PERSONAS[2]]
    assert names(SessionStore(path)) == expected
    assert names(SessionStore(path)) == expected  # 再次启动不会重复添加


class LocalTTS:
    languages = {"zh", "en"}


def test_local_tts_falls_back_to_edge_for_unsupported_languages():
    registry = ProviderRegistry(Settings(_env_file=None, tts_provider="sherpa", tts_default_voice="2"))
    registry._tts = LocalTTS()
    assert registry.tts("zh") is registry._tts
    assert registry.tts("en") is registry._tts
    assert registry.tts() is registry._tts
    spanish = registry.tts("es")
    assert isinstance(spanish, tts_edge.EdgeTTS)
    assert spanish._default_voice == LANGUAGES["es"].voice
    assert registry.tts("es") is spanish


@pytest.mark.parametrize(
    "language, voice_id, expected",
    [
        ("zh", "", "zh-CN-YunxiNeural"),  # 同语言用配置里的默认音色
        ("fr", "", "fr-FR-YvetteNeural"),
        ("fr", "3", "fr-FR-YvetteNeural"),  # 本地模型的数字编号
        ("fr", "fr-FR-YvesNeural", "fr-FR-YvesNeural"),
    ],
)
def test_edge_voice_matches_persona_language(monkeypatch, language, voice_id, expected):
    used = []

    class FakeCommunicate:
        def __init__(self, text, voice, **kwargs):
            used.append(voice)

        async def stream(self):
            return
            yield

    monkeypatch.setattr(tts_edge.edge_tts, "Communicate", FakeCommunicate)
    registry = ProviderRegistry(Settings(_env_file=None, tts_provider="edge", tts_default_voice="zh-CN-YunxiNeural"))

    async def speak():
        async for _ in registry.tts(language).synthesize("x", voice_id):
            pass

    asyncio.run(speak())
    assert used == [expected]


def test_preview_speaks_persona_language(client):  # noqa: F811
    client, registry = client
    tts = registry.tts()
    assert client.get("/api/voices/default/preview", params={"lang": "es", "rate": "-10%"}).status_code == 200
    assert tts.spoken == [LANGUAGES["es"].preview]


def test_accidental_press_is_dropped(client):  # noqa: F811
    client, registry = client
    persona = client.post("/api/personas", json={"name": "测试", "greeting": ""}).json()
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "start", "persona_id": persona["id"]})
        assert ws.receive_json()["type"] == "session"
        ws.send_json({"type": "listen"})
        assert ws.receive_json()["state"] == "listening"
        ws.send_bytes(b"\x01\x00" * 1600)
        ws.send_json({"type": "interrupt"})
        assert ws.receive_json()["state"] == "idle"
        ws.send_json({"type": "end_of_speech"})  # 已作废，不会再触发识别
        ws.send_json({"type": "text", "text": "你好"})
        assert ws.receive_json() == {"type": "transcript", "text": "你好"}


def test_title_is_cut_with_ellipsis():
    assert make_title("Hola, ¿qué tal?") == "Hola, ¿qué tal?"
    title = make_title("I would like to talk about my trip to Barcelona last summer")
    assert len(title) <= 40 and title.endswith("…")
