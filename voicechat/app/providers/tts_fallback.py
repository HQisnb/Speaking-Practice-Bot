import asyncio
import logging
import time
from typing import AsyncIterator

from app.providers.base import TTSProvider

logger = logging.getLogger(__name__)

ONLINE_TIMEOUT = 8  # 在线合成一句最多等这么久；要给本地合成留出时间，合计不能超过 session 的 TTS_TIMEOUT
ONLINE_ATTEMPTS = 2  # edge-tts 偶尔会掐断连接，先重试一次再换本地
COOLDOWN = 60  # 换到本地后保持这么久，避免一句一个声音，也不用每句都重新等超时


class FallbackTTS:
    """优先用在线声音，连不上或太慢时这一句改用本地声音。两边都输出同样采样率的 PCM。"""

    name = "fallback"
    audio_format = "pcm"

    def __init__(self, online: TTSProvider, local: TTSProvider, local_voices: dict[str, str]):
        self._online = online
        self._local = local
        self._local_voices = local_voices  # 在线音色编号 → 本地音色编号
        self._local_until = 0.0
        self.sample_rate = local.sample_rate

    async def synthesize(
        self,
        text: str,
        voice_id: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
        volume: str = "+0%",
    ) -> AsyncIterator[bytes]:
        if time.monotonic() >= self._local_until:
            try:
                # 收齐整句再交出去：中途断掉时整句换本地重念，不会半句一个声音
                chunks = await asyncio.wait_for(
                    self._synthesize_online(text, voice_id, rate, pitch, volume), ONLINE_TIMEOUT
                )
            except Exception as error:
                self._local_until = time.monotonic() + COOLDOWN
                logger.warning("在线语音不可用，%d 秒内改用本地声音：%r", COOLDOWN, error)
            else:
                for chunk in chunks:
                    yield chunk
                return
        async for chunk in self._local.synthesize(text, self._local_voices[voice_id], rate, pitch, volume):
            yield chunk

    async def _synthesize_online(self, *args: str) -> list[bytes]:
        for attempt in range(1, ONLINE_ATTEMPTS + 1):
            try:
                return [chunk async for chunk in self._online.synthesize(*args)]
            except Exception:
                if attempt == ONLINE_ATTEMPTS:
                    raise
