import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.session import ChatSession
from app.core.vad import SILENCE_MS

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
    if start.get("type") != "start" or persona is None:
        await ws.send_text(
            json.dumps(
                {"type": "error", "stage": "start", "message": "首条消息必须是 start，且 persona_id 有效"},
                ensure_ascii=False,
            )
        )
        await ws.close()
        return

    session_id = start.get("session_id")
    if session_id and store.get_session(session_id):
        history = store.list_messages(session_id)
    else:
        session_id = store.create_session(persona.id).id
        history = []

    registry = ws.app.state.registry
    session = ChatSession(
        ws=ws,
        session_id=session_id,
        persona=persona,
        history=history,
        mode="auto" if start.get("mode") == "auto" else "ptt",
        stt=registry.stt(),
        llm=registry.llm(),
        tts=registry.tts(persona.language),
        store=store,
        history_window=ws.app.state.settings.history_window,
        denoiser=registry.denoise(),
        denoise_enabled=bool(start.get("denoise", True)),
        pause_ms=int(start.get("pause_ms") or SILENCE_MS),
    )
    await session.run()
