from typing import AsyncIterator

import av
import edge_tts

from app.models import Voice

SAMPLE_RATE = 24000


class _Mp3StreamDecoder:
    """把流式 mp3 块解码成 24kHz 单声道 s16le PCM。整句共用一个解码器：mp3 帧之间有依赖，分批重开会丢开头两帧。"""

    def __init__(self):
        self._codec = av.CodecContext.create("mp3", "r")
        self._resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)

    def feed(self, data: bytes) -> bytes:
        return self._decode(self._codec.parse(data))

    def flush(self) -> bytes:
        return self._decode([*self._codec.parse(b""), None])

    def _decode(self, packets) -> bytes:
        parts = []
        for packet in packets:
            try:
                frames = self._codec.decode(packet)
            except av.error.InvalidDataError:
                continue  # 坏帧只丢这一帧，不影响整句
            for frame in frames:
                parts += [out.to_ndarray()[0].tobytes() for out in self._resampler.resample(frame)]
        return b"".join(parts)


class EdgeTTS:
    name = "edge"
    audio_format = "pcm"
    sample_rate = SAMPLE_RATE

    def __init__(self, default_voice: str = "zh-CN-XiaoxiaoNeural"):
        self._default_voice = default_voice

    async def list_voices(self, language: str | None = None) -> list[Voice]:
        voices = await edge_tts.list_voices()
        result = [
            Voice(
                id=voice["ShortName"],
                name=voice.get("FriendlyName", voice["ShortName"]),
                gender=voice.get("Gender", ""),
                locale=voice.get("Locale", ""),
            )
            for voice in voices
        ]
        if language:
            result = [voice for voice in result if voice.locale.lower().startswith(language.lower())]
        return result

    async def synthesize(
        self,
        text: str,
        voice_id: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
        volume: str = "+0%",
    ) -> AsyncIterator[bytes]:
        """边合成边解码：产出 24kHz 单声道 PCM16 块（约 0.4s 一块），前端可以流式播放。"""
        # 从本地模型切换过来的风格，音色 id 是数字编号，edge-tts 不认识
        voice = voice_id if "-" in voice_id else self._default_voice
        communicate = edge_tts.Communicate(
            text, voice=voice, rate=rate, pitch=pitch, volume=volume
        )
        decoder = _Mp3StreamDecoder()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio" and (pcm := decoder.feed(chunk["data"])):
                yield pcm
        if pcm := decoder.flush():
            yield pcm
