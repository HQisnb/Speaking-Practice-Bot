from typing import AsyncIterator

from openai import AsyncOpenAI

from app.core.reasoning import ReasoningFilter


class OpenAICompatLLM:
    """智谱 / DeepSeek / Ollama 等 OpenAI 兼容的 /chat/completions 接口。"""

    name = "openai_compat"

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float, thinking: str = ""):
        self._client = AsyncOpenAI(api_key=api_key or "none", base_url=base_url, timeout=timeout)
        self._model = model
        self._extra_body = {"thinking": {"type": thinking}} if thinking else None

    async def stream(self, messages: list[dict], temperature: float = 0.7) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            temperature=temperature,
            stream=True,
            extra_body=self._extra_body,
        )
        filtering = ReasoningFilter()
        async for chunk in stream:
            if chunk.choices and (delta := chunk.choices[0].delta.content):
                text = filtering.feed(delta)
                if text:
                    yield text
        if text := filtering.flush():
            yield text
