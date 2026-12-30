"""大模型冒烟测试：流式打印一句回复。用法：python scripts/smoke_llm.py [文本]"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings  # noqa: E402
from app.providers.llm_openai_compat import OpenAICompatLLM  # noqa: E402


async def main() -> None:
    text = sys.argv[1] if len(sys.argv) > 1 else "用一句话打个招呼。"
    settings = Settings()
    llm = OpenAICompatLLM(settings.llm_base_url, settings.llm_api_key, settings.llm_model, settings.llm_timeout)
    messages = [{"role": "system", "content": "你是一个语音助手，只用口语短句回复。"}, {"role": "user", "content": text}]
    async for delta in llm.stream(messages):
        print(delta, end="", flush=True)
    print()


asyncio.run(main())
