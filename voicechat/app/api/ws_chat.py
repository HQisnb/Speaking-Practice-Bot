import json
from typing import get_args

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.languages import LANGUAGES
from app.core.session import ChatSession
from app.core.vad import SILENCE_MS
from app.models import Gender

router = APIRouter()


@router.websocket("/ws/chat")
async def ws_chat(ws: WebSocket) -> None:
    await ws.accept()
    try:
        start = json.loads(await ws.receive_text())
    except (WebSocketDisconnect, json.JSONDecodeError):
        return

    store = ws.app.state.store
    persona = store.get_persona(start.get("persona_id", ""))
    # 续聊沿用当时的语言和声音
    session = store.get_session(start.get("session_id") or "")
    language = session.language if session else start.get("language", "zh")
    voice = session.voice if session else start.get("voice", "female")
    if start.get("type") != "start" or persona is None or language not in LANGUAGES or voice not in get_args(Gender):
        await ws.send_text(
            json.dumps(
                {"type": "error", "stage": "start", "message": "首条消息必须是 start，且风格、语言、声音都有效"},
                ensure_ascii=False,
            )
        )
        await ws.close()
        return

    history = store.list_messages(session.id) if session else []
    session = session or store.create_session(persona.id, language, voice)

    registry = ws.app.state.registry
    tts, voice_id = registry.tts(language, voice)
    chat = ChatSession(
        ws=ws,
        session_id=session.id,
        persona=persona,
        language=language,
        gender=voice,
        history=history,
        mode="auto" if start.get("mode") == "auto" else "ptt",
        stt=registry.stt(),
        llm=registry.llm(),
        tts=tts,
        voice_id=voice_id,
        store=store,
        history_window=ws.app.state.settings.history_window,
        denoiser=registry.denoise(),
        denoise_enabled=bool(start.get("denoise", True)),
        pause_ms=int(start.get("pause_ms") or SILENCE_MS),
    )
    await chat.run()
