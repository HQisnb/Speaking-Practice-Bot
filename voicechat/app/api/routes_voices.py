import time

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from app.api.deps import get_registry
from app.core.audio import pcm_to_wav
from app.models import Voice
from app.providers.registry import ProviderRegistry

router = APIRouter(prefix="/api/voices", tags=["voices"])

CACHE_TTL = 600
_cache: dict[str, tuple[float, list[Voice]]] = {}


@router.get("", response_model=list[Voice])
async def list_voices(lang: str | None = None, registry: ProviderRegistry = Depends(get_registry)):
    cached = _cache.get(lang or "")
    if cached and time.monotonic() - cached[0] < CACHE_TTL:
        return cached[1]
    voices = await registry.tts().list_voices(lang)
    _cache[lang or ""] = (time.monotonic(), voices)
    return voices


@router.get("/{voice_id}/preview")
async def preview_voice(voice_id: str, registry: ProviderRegistry = Depends(get_registry)):
    tts = registry.tts()
    # 本地音色的 id 是数字编号，也用中文试听
    is_chinese = voice_id.lower().startswith("zh") or voice_id[:1].isdigit()
    text = "你好，很高兴和你聊天。" if is_chinese else "Hello, nice to talk with you."
    audio = b"".join([chunk async for chunk in tts.synthesize(text, voice_id)])
    if getattr(tts, "audio_format", "mp3") == "pcm":
        return Response(content=pcm_to_wav(audio, tts.sample_rate), media_type="audio/wav")
    return Response(content=audio, media_type="audio/mpeg")
