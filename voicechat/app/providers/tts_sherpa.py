import asyncio
import re

import numpy as np
import sherpa_onnx

from app.models import Voice

SAMPLE_RATE = 24000
CHUNK_SAMPLES = 2880  # 每块 0.12s，与前端抖动缓冲的批次粒度对齐

# kokoro v1.1-zh 前 8 个音色的惯用名，其余以编号呈现
VOICE_NAMES = {
    0: "女声·小贝",
    1: "女声·小妮",
    2: "女声·小晓",
    3: "女声·小怡",
    4: "男声·云健",
    5: "男声·云希",
    6: "男声·云夏",
    7: "男声·云阳",
}


def _percent(value: str, default: float = 0.0) -> float:
    match = re.search(r"([+-]?\d+(?:\.\d+)?)", value or "")
    return float(match.group(1)) if match else default


class SherpaTTS:
    """本地离线 TTS（sherpa-onnx + Kokoro）。零成本、无网络依赖、不受限流影响。

    注意：模型只支持语速调整，pitch 参数会被忽略；volume 以增益方式近似实现。
    """

    name = "sherpa"
    audio_format = "pcm"
    languages = {"zh", "en"}  # 模型只带中英词典，其他语言会整词跳过

    def __init__(
        self,
        model: str,
        voices: str,
        tokens: str,
        data_dir: str = "",
        dict_dir: str = "",
        lexicon: str = "",
        rule_fsts: str = "",
        num_threads: int = 2,
        default_voice: str = "",
    ):
        self._default_sid = int(default_voice) if default_voice.isdigit() else 0
        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                    model=model,
                    voices=voices,
                    tokens=tokens,
                    lexicon=lexicon,
                    data_dir=data_dir,
                    dict_dir=dict_dir,
                ),
                num_threads=num_threads,
            ),
            rule_fsts=rule_fsts,
        )
        self._tts = sherpa_onnx.OfflineTts(config)
        self.sample_rate = self._tts.sample_rate

    async def list_voices(self, language: str | None = None) -> list[Voice]:
        # 本地模型支持多语言文本，音色不按语言过滤，避免选英语/日语时音色列表变空
        del language
        result = []
        for sid in range(self._tts.num_speakers):
            name = VOICE_NAMES.get(sid, f"本地音色 {sid:02d}")
            result.append(Voice(id=str(sid), name=name, gender="", locale="zh"))
        return result

    async def synthesize(
        self,
        text: str,
        voice_id: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
        volume: str = "+0%",
    ) -> "asyncio.AsyncIterator[bytes]":
        sid = int(voice_id) if str(voice_id).isdigit() else self._default_sid
        sid = min(sid, self._tts.num_speakers - 1)
        speed = max(0.5, min(2.0, 1.0 + _percent(rate) / 100))
        gain = max(0.2, min(2.0, 1.0 + _percent(volume) / 100))

        # 生成是 CPU 密集操作，放到线程池避免阻塞事件循环
        audio = await asyncio.to_thread(self._tts.generate, text, sid, speed)
        samples = np.asarray(audio.samples, dtype=np.float32) * gain

        for start in range(0, len(samples), CHUNK_SAMPLES):
            chunk = np.clip(samples[start : start + CHUNK_SAMPLES], -1.0, 1.0)
            yield (chunk * 32767).astype(np.int16).tobytes()
