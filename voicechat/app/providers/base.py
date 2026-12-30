from typing import AsyncIterator, Protocol

from app.models import Voice


class STTProvider(Protocol):
    name: str

    async def transcribe(self, pcm16: bytes, sample_rate: int = 16000, language: str | None = None) -> str: ...


class DenoiseProvider(Protocol):
    """流式语音增强：按顺序逐帧喂入 16kHz 单声道 PCM16，返回降噪后的 PCM16。"""

    name: str

    def process(self, pcm16: bytes) -> bytes: ...

    def flush(self) -> bytes: ...

    def reset(self) -> None: ...


class LLMProvider(Protocol):
    name: str

    def stream(self, messages: list[dict], temperature: float = 0.7) -> AsyncIterator[str]: ...


class TTSProvider(Protocol):
    name: str

    async def list_voices(self, language: str | None = None) -> list[Voice]: ...

    def synthesize(
        self,
        text: str,
        voice_id: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
        volume: str = "+0%",
    ) -> AsyncIterator[bytes]: ...
