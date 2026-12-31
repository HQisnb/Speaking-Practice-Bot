"""语音合成冒烟测试：生成一段语音并保存为 mp3。用法：python scripts/smoke_tts.py [文本] [音色]"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.voices import EDGE_VOICES  # noqa: E402
from app.providers.tts_edge import EdgeTTS  # noqa: E402


async def main() -> None:
    text = sys.argv[1] if len(sys.argv) > 1 else "你好，我是你的语音助手，很高兴和你聊天。"
    voice = sys.argv[2] if len(sys.argv) > 2 else EDGE_VOICES["zh"]["female"].id
    tts = EdgeTTS()
    audio = b"".join([chunk async for chunk in tts.synthesize(text, voice)])
    output = Path(__file__).resolve().parent.parent / "data" / "smoke_tts.mp3"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(audio)
    print(f"音色 {voice}，生成 {len(audio)} 字节 -> {output}")


asyncio.run(main())
