import time

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from app.api.deps import get_registry
from app.core.audio import pcm_to_wav
from app.core.languages import LANGUAGES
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
    voices = await registry.tts(lang).list_voices(lang)
    _cache[lang or ""] = (time.monotonic(), voices)
    return voices


@router.get("/{voice_id}/preview")
async def preview_voice(
    voice_id: str,
    lang: str = "zh",
    rate: str = "+0%",
    pitch: str = "+0Hz",
    text: str | None = Query(default=None, max_length=300),
    registry: ProviderRegistry = Depends(get_registry),
):
    tts = registry.tts(lang)
    voice_id = "" if voice_id == "default" else voice_id  # 没选音色的角色，用该语言的默认音色
    text = text or LANGUAGES.get(lang, LANGUAGES["en"]).preview
    audio = b"".join([chunk async for chunk in tts.synthesize(text, voice_id, rate, pitch)])
    if getattr(tts, "audio_format", "mp3") == "pcm":
        return Response(content=pcm_to_wav(audio, tts.sample_rate), media_type="audio/wav")
    return Response(content=audio, media_type="audio/mpeg")
