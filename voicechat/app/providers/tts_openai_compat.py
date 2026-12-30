from typing import AsyncIterator

from openai import AsyncOpenAI

from app.models import Voice

VOICES = ["alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse"]


class OpenAICompatTTS:
    """OpenAI /audio/speech 接口。"""

    name = "openai_compat"
    audio_format = "mp3"

    def __init__(self, base_url: str, api_key: str, model: str):
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url or None)
        self._model = model

    async def list_voices(self, language: str | None = None) -> list[Voice]:
        return [Voice(id=voice, name=voice) for voice in VOICES]

    async def synthesize(
        self,
        text: str,
        voice_id: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
        volume: str = "+0%",
    ) -> AsyncIterator[bytes]:
        # OpenAI 接口不接受语速、音调参数，忽略即可
        response = await self._client.audio.speech.create(
            model=self._model,
            voice=voice_id or "alloy",
            input=text,
            response_format="mp3",
        )
        yield response.read()
