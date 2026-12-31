from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.api.deps import get_registry
from app.core.audio import pcm_to_wav
from app.core.languages import LANGUAGES
from app.models import Gender, Voice
from app.providers.registry import ProviderRegistry

router = APIRouter(prefix="/api/voices", tags=["voices"])


@router.get("", response_model=list[Voice])
def list_voices(registry: ProviderRegistry = Depends(get_registry)):
    return registry.voices()


@router.get("/{language}/{gender}/preview")
async def preview_voice(
    language: str,
    gender: Gender,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    text: str | None = Query(default=None, max_length=300),
    registry: ProviderRegistry = Depends(get_registry),
):
    if language not in LANGUAGES:
        raise HTTPException(status_code=404, detail="不支持这种语言")
    tts, voice_id = registry.tts(language, gender)
    text = text or LANGUAGES[language].greeting
    audio = b"".join([chunk async for chunk in tts.synthesize(text, voice_id, rate, pitch)])
    if getattr(tts, "audio_format", "mp3") == "pcm":
        return Response(content=pcm_to_wav(audio, tts.sample_rate), media_type="audio/wav")
    return Response(content=audio, media_type="audio/mpeg")
