from openai import AsyncOpenAI

from app.core.audio import pcm_to_wav


class OpenAICompatSTT:
    """Groq / OpenAI / DeepSeek 等 OpenAI 兼容的 /audio/transcriptions 接口。"""

    name = "openai_compat"

    def __init__(self, base_url: str, api_key: str, model: str):
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url or None)
        self._model = model

    async def transcribe(self, pcm16: bytes, sample_rate: int = 16000, language: str | None = None) -> str:
        response = await self._client.audio.transcriptions.create(
            model=self._model,
            file=("speech.wav", pcm_to_wav(pcm16, sample_rate), "audio/wav"),
            language=language or None,
        )
        return (response.text or "").strip()
