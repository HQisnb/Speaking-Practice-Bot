"""语音识别冒烟测试：用 edge-tts 生成一句已知文本的语音，再用 faster-whisper 识别并对比。

用法：python scripts/smoke_stt.py [文本] [语言]
"""

import asyncio
import io
import sys
from pathlib import Path

import av

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings  # noqa: E402
from app.providers.stt_faster_whisper import FasterWhisperSTT  # noqa: E402
from app.providers.tts_edge import EdgeTTS  # noqa: E402


def mp3_to_pcm16(mp3: bytes) -> bytes:
    with av.open(io.BytesIO(mp3)) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        chunks = []
        for packet in container.demux(container.streams.audio[0]):
            for frame in packet.decode():
                chunks.extend(out.to_ndarray().tobytes() for out in resampler.resample(frame))
        chunks.extend(out.to_ndarray().tobytes() for out in resampler.resample(None))
    return b"".join(chunks)


async def main() -> None:
    text = sys.argv[1] if len(sys.argv) > 1 else "今天天气怎么样？我想去公园散步。"
    language = sys.argv[2] if len(sys.argv) > 2 else "zh"
    mp3 = b"".join([chunk async for chunk in EdgeTTS().synthesize(text, "zh-CN-XiaoxiaoNeural")])
    pcm = mp3_to_pcm16(mp3)

    settings = Settings()
    stt = FasterWhisperSTT(settings.whisper_model_path, settings.whisper_device, settings.whisper_compute_type)
    result = await stt.transcribe(pcm, language=language)
    print(f"原文：{text}")
    print(f"识别：{result}")
    print(f"音频时长：{len(pcm) / 2 / 16000:.1f} 秒")


asyncio.run(main())
