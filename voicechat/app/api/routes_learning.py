import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import get_registry, get_store
from app.core.languages import LANGUAGES
from app.core.learning import ask_phrase, review_session
from app.core.session import STT_TIMEOUT
from app.models import Phrase, PhraseForm, Review, Session, Transcript
from app.providers.registry import ProviderRegistry
from app.store.db import SessionStore

router = APIRouter(prefix="/api", tags=["learning"])

MAX_PCM_BYTES = 16000 * 2 * 60  # 查一句话最多录一分钟


def _session_of(session_id: str, store: SessionStore) -> Session:
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if session.language not in LANGUAGES:
        raise HTTPException(status_code=409, detail="不支持这段对话的语言")
    return session


def _upstream_error(error: Exception) -> HTTPException:
    if isinstance(error, TimeoutError):
        return HTTPException(status_code=504, detail="等待超时，请稍后再试")
    return HTTPException(status_code=502, detail=str(error))


@router.post("/transcribe", response_model=Transcript)
async def transcribe(request: Request, lang: str = "zh", registry: ProviderRegistry = Depends(get_registry)):
    """识别一段 16kHz 单声道 PCM16，语言由调用方指定，不受对话语言限制。"""
    pcm = bytearray()
    async for chunk in request.stream():
        pcm += chunk
        if len(pcm) > MAX_PCM_BYTES:
            raise HTTPException(status_code=413, detail="录音太长了")
    pcm = bytes(pcm[: len(pcm) - len(pcm) % 2])
    if not pcm:
        return Transcript(text="")
    try:
        text = await asyncio.wait_for(registry.stt().transcribe(pcm, language=lang), STT_TIMEOUT)
    except Exception as error:
        raise _upstream_error(error) from error
    return Transcript(text=text.strip())


@router.post("/sessions/{session_id}/phrase", response_model=Phrase)
async def phrase(
    session_id: str,
    form: PhraseForm,
    store: SessionStore = Depends(get_store),
    registry: ProviderRegistry = Depends(get_registry),
):
    session = _session_of(session_id, store)
    persona = store.get_persona(session.persona_id or "")
    if persona is None:
        raise HTTPException(status_code=404, detail="风格已删除")
    try:
        text = await ask_phrase(registry.llm(), persona, session.language, store.list_messages(session_id), form.text)
    except Exception as error:
        raise _upstream_error(error) from error
    return Phrase(text=text)


@router.post("/sessions/{session_id}/review", response_model=Review)
async def review(
    session_id: str,
    store: SessionStore = Depends(get_store),
    registry: ProviderRegistry = Depends(get_registry),
):
    """生成聊天小结；之后没有新消息就直接用上次的结果。"""
    session = _session_of(session_id, store)
    history = store.list_messages(session_id)
    if not any(msg.role == "user" for msg in history):
        raise HTTPException(status_code=409, detail="这次还没有开口说过话")
    last_id = history[-1].id
    if cached := store.get_review(session_id, last_id):
        return cached
    try:
        result = await review_session(registry.llm(), session.language, history)
    except Exception as error:
        raise _upstream_error(error) from error
    store.save_review(session_id, last_id, result)
    return result
