import io
from typing import AsyncIterator

import av
import edge_tts

from app.models import Voice

SAMPLE_RATE = 24000
FRAMES_PER_BATCH = 4  # 每凑 4 个 mp3 帧解码一次（约 0.12s 音频），块越小前端抖动缓冲越平滑

# mp3 帧头参数表（只用 Layer III）
BITRATES_MPEG1 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
BITRATES_MPEG2 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0]
SAMPLERATES_MPEG1 = [44100, 48000, 32000]
SAMPLERATES_MPEG2 = [22050, 24000, 16000]
SAMPLERATES_MPEG25 = [11025, 12000, 8000]


def _frame_length(data: bytes, pos: int) -> int:
    """返回 pos 处 mp3 帧的字节长度；帧头无效返回 -1，数据不足返回 0。"""
    if pos + 4 > len(data):
        return 0
    b1, b2, b3 = data[pos], data[pos + 1], data[pos + 2]
    if b1 != 0xFF or (b2 & 0xE0) != 0xE0 or ((b2 >> 1) & 0x03) != 0x01:  # 同步字 + Layer III
        return -1
    version = (b2 >> 3) & 0x03  # 3=MPEG1, 2=MPEG2, 0=MPEG2.5
    bitrate_index = (b3 >> 4) & 0x0F
    samplerate_index = (b3 >> 2) & 0x03
    padding = (b3 >> 1) & 0x01
    if bitrate_index in (0, 15):
        return -1
    if version == 3:
        bitrate, samplerate = BITRATES_MPEG1[bitrate_index], SAMPLERATES_MPEG1[samplerate_index]
        coefficient = 144
    elif version == 2:
        bitrate, samplerate = BITRATES_MPEG2[bitrate_index], SAMPLERATES_MPEG2[samplerate_index]
        coefficient = 72
    elif version == 0:
        bitrate, samplerate = BITRATES_MPEG2[bitrate_index], SAMPLERATES_MPEG25[samplerate_index]
        coefficient = 72
    else:
        return -1
    return coefficient * bitrate * 1000 // samplerate + padding


class _Mp3StreamDecoder:
    """把流式 mp3 块按帧切分、凑批解码成 24kHz 单声道 s16le PCM，不需要等整段音频。"""

    def __init__(self):
        self._buffer = bytearray()
        self._frames: list[bytes] = []

    def feed(self, data: bytes) -> bytes:
        self._buffer += data
        self._split_frames()
        if len(self._frames) >= FRAMES_PER_BATCH:
            return self._decode()
        return b""

    def flush(self) -> bytes:
        self._split_frames()
        if self._buffer:
            self._frames.append(bytes(self._buffer))
            self._buffer.clear()
        return self._decode()

    def _split_frames(self) -> None:
        while True:
            if len(self._buffer) < 4:
                return
            length = _frame_length(self._buffer, 0)
            if length == 0:
                return  # 帧头不完整，等下一块数据
            if length < 0:
                sync = self._buffer.find(b"\xff", 1)  # 帧头无效，跳到下一个同步字
                if sync == -1:
                    self._buffer.clear()
                    return
                del self._buffer[:sync]
                continue
            if length > len(self._buffer):
                return  # 帧体不完整，等下一块数据
            self._frames.append(bytes(self._buffer[:length]))
            del self._buffer[:length]

    def _decode(self) -> bytes:
        if not self._frames:
            return b""
        data = b"".join(self._frames)
        self._frames.clear()
        container = av.open(io.BytesIO(data))
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        parts = []
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                parts.append(out.to_ndarray()[0].tobytes())
        for out in resampler.resample(None):
            parts.append(out.to_ndarray()[0].tobytes())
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
        communicate = edge_tts.Communicate(
            text, voice=voice_id or self._default_voice, rate=rate, pitch=pitch, volume=volume
        )
        decoder = _Mp3StreamDecoder()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio" and (pcm := decoder.feed(chunk["data"])):
                yield pcm
        if pcm := decoder.flush():
            yield pcm
