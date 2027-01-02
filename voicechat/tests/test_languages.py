"""多语言相关：声音、内置风格、试听、老数据库升级。"""

import asyncio
import sqlite3
from pathlib import Path

import pytest
from test_chat import client  # noqa: F401

from app.config import Settings
from app.core.languages import LANGUAGES
from app.core.voices import EDGE_VOICES
from app.models import PersonaForm
from app.providers import tts_edge, tts_fallback
from app.providers.registry import ProviderRegistry
from app.store.db import DEFAULT_PERSONAS, SessionStore, make_title

V2_DUMP = Path(__file__).with_name("voicechat_v2.sql")


def names(store):
    return [persona.name for persona in store.list_personas()]


def preset_names(*versions):
    return [form.name for version in versions for form in DEFAULT_PERSONAS[version]]


def registry_for(**settings):
    return ProviderRegistry(Settings(_env_file=None, **settings))


# ---------- 声音 ----------


def test_every_language_has_one_female_and_one_male_voice():
    assert set(LANGUAGES) == {"zh", "en", "es", "fr", "it", "ja", "ko"}
    assert set(EDGE_VOICES) == set(LANGUAGES)
    for language, voices in EDGE_VOICES.items():
        assert set(voices) == {"female", "male"}
        assert all(voice.id.startswith(f"{language}-") for voice in voices.values())
    voices = registry_for(tts_provider="edge").voices()
    assert len(voices) == 14 and len({(voice.language, voice.gender) for voice in voices}) == 14


def test_local_backup_only_covers_chinese():
    registry = registry_for(tts_provider="sherpa")
    registry._tts["sherpa"] = with_backup = object()
    assert registry.tts("zh", "male") == (with_backup, EDGE_VOICES["zh"]["male"].id)
    assert [voice.name for voice in registry.voices() if voice.language == "zh"] == ["晓晓", "云希"]
    for language in set(LANGUAGES) - {"zh"}:
        tts, voice_id = registry.tts(language, "female")
        assert isinstance(tts, tts_edge.EdgeTTS)
        assert voice_id == EDGE_VOICES[language]["female"].id


class FakeTTS:
    sample_rate = 24000

    def __init__(self, label, failures=0, delay=0):
        self.label, self.failures, self.delay = label, failures, delay
        self.voices = []

    async def synthesize(self, text, voice_id, rate, pitch, volume):
        self.voices.append(voice_id)
        await asyncio.sleep(self.delay)
        yield self.label
        if self.failures:
            self.failures -= 1
            raise OSError("断线")
        yield self.label


def speak_with_backup(online, sentences=1):
    local = FakeTTS(b"L")
    tts = tts_fallback.FallbackTTS(online, local, {"zh-online": "56"})

    async def speak():
        return [b"".join([chunk async for chunk in tts.synthesize("你好", "zh-online")]) for _ in range(sentences)]

    return asyncio.run(speak()), local


def test_online_voice_survives_one_dropped_connection():
    spoken, local = speak_with_backup(FakeTTS(b"O", failures=1))
    assert spoken == [b"OO"] and local.voices == []


def test_local_voice_takes_over_whole_sentences_and_stays():
    online = FakeTTS(b"O", failures=2)
    spoken, local = speak_with_backup(online, sentences=2)
    assert spoken == [b"LL", b"LL"]
    assert local.voices == ["56", "56"] and len(online.voices) == 2


def test_online_voice_returns_after_cooldown(monkeypatch):
    monkeypatch.setattr(tts_fallback, "COOLDOWN", 0)
    spoken, _ = speak_with_backup(FakeTTS(b"O", failures=2), sentences=2)
    assert spoken == [b"LL", b"OO"]


def test_local_voice_takes_over_when_online_is_slow(monkeypatch):
    monkeypatch.setattr(tts_fallback, "ONLINE_TIMEOUT", 0.01)
    spoken, _ = speak_with_backup(FakeTTS(b"O", delay=1))
    assert spoken == [b"LL"]


def test_openai_compat_voices_come_from_settings():
    registry = registry_for(tts_provider="openai_compat", tts_api_key="k", tts_voice_male="anna")
    assert registry.tts("fr", "male")[1] == "anna"


def test_unknown_tts_provider_is_rejected():
    with pytest.raises(ValueError, match="azure"):
        registry_for(tts_provider="azure").tts("en", "female")


def test_edge_uses_the_chosen_voice(monkeypatch):
    used = []

    class FakeCommunicate:
        def __init__(self, text, voice, **kwargs):
            used.append(voice)

        async def stream(self):
            return
            yield

    monkeypatch.setattr(tts_edge.edge_tts, "Communicate", FakeCommunicate)
    tts, voice_id = registry_for(tts_provider="edge").tts("it", "male")

    async def speak():
        async for _ in tts.synthesize("x", voice_id):
            pass

    asyncio.run(speak())
    assert used == ["it-IT-DiegoNeural"]


def test_preview_speaks_chosen_language(client):  # noqa: F811
    client, registry = client
    assert client.get("/api/voices/es/male/preview", params={"rate": "-10%"}).status_code == 200
    assert registry._tts.spoken == [LANGUAGES["es"].greeting]
    assert registry.spoken_as == ("es", "male")
    assert client.get("/api/voices/de/male/preview").status_code == 404
    assert client.get("/api/voices/es/robot/preview").status_code == 422


# ---------- 内置风格与升级 ----------


def test_fresh_database_has_all_presets(tmp_path):
    personas = SessionStore(tmp_path / "new.db").list_personas()
    assert [persona.name for persona in personas] == preset_names(1, 2, 3)
    assert all(persona.prompt and persona.speaks_first for persona in personas)


def test_deleted_presets_do_not_come_back(tmp_path):
    path = tmp_path / "old.db"
    store = SessionStore(path)
    for persona in store.list_personas():
        store.delete_persona(persona.id)
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 2")
    assert names(SessionStore(path)) == preset_names(3)
    assert names(SessionStore(path)) == preset_names(3)  # 再次启动不会重复添加


@pytest.fixture
def v2_db(tmp_path):
    """升级前的数据库：内置角色原样，另有一个改过的和一个自己建的，每个角色聊过一次。"""
    path = tmp_path / "voicechat.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(V2_DUMP.read_text(encoding="utf-8"))
    return path


def test_upgrade_frees_personas_from_language_and_voice(v2_db):
    store = SessionStore(v2_db)
    personas = {persona.name: persona for persona in store.list_personas()}
    builtins = {form.name: form for form in DEFAULT_PERSONAS[1] + DEFAULT_PERSONAS[2] + DEFAULT_PERSONAS[3]}
    # 「温柔知心朋友」被改过，保留用户的版本；三个口语陪练合成一个
    assert set(personas) == {*builtins, "我的面试官"}
    for name in set(builtins) - {"温柔知心朋友"}:
        assert PersonaForm(**personas[name].model_dump()) == builtins[name]
    assert personas["温柔知心朋友"].prompt == "你是我姐姐。\n说话风格：啰嗦\n开场白参考：在吗"
    interviewer = personas["我的面试官"]
    assert interviewer.prompt == "Un entrevistador" and not interviewer.speaks_first and interviewer.rate == "+20%"

    chats = {session.id: (session.persona_name, session.language, session.voice) for session in store.list_sessions()}
    assert chats == {
        "s-gentle": ("温柔知心朋友", "zh", "female"),
        "s-funny": ("幽默损友", "zh", "male"),
        "s-en": ("口语陪练", "en", "female"),
        "s-es": ("口语陪练", "es", "female"),
        "s-fr": ("口语陪练", "fr", "female"),
        "s-jorge": ("当地朋友", "es", "male"),
        "s-cafe": ("咖啡馆店员", "fr", "male"),
        "s-mine": ("我的面试官", "es", "male"),
        "s-gone": ("", "", "female"),
    }


def test_upgrade_keeps_backup_and_runs_once(v2_db):
    before = names(SessionStore(v2_db))
    backup = v2_db.with_suffix(".v2.db")
    with sqlite3.connect(backup) as conn:
        assert conn.execute("SELECT count(*) FROM personas WHERE name = '英语口语陪练'").fetchone()[0] == 1
    saved = backup.read_bytes()
    assert names(SessionStore(v2_db)) == before
    assert backup.read_bytes() == saved


def test_accidental_press_is_dropped(client):  # noqa: F811
    client, registry = client
    persona = client.post("/api/personas", json={"name": "测试", "speaks_first": False}).json()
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
