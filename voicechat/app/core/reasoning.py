"""过滤推理模型输出里的思考过程。

MiniMax 等推理模型在 OpenAI 兼容接口中会把思考过程混在 content 里返回，
形如 <think>...</think>，这部分不该被朗读出来。
"""

_OPEN = "<think>"
_CLOSE = "</think>"


def _partial_tag(buffer: str, tag: str) -> int:
    """返回 buffer 末尾可能是 tag 前缀的长度，用于处理标签被拆到两段的情况。"""
    for size in range(min(len(tag) - 1, len(buffer)), 0, -1):
        if buffer.endswith(tag[:size]):
            return size
    return 0


class ReasoningFilter:
    """把流式输出里 <think>...</think> 之间的内容去掉。"""

    def __init__(self) -> None:
        self._buffer = ""
        self._in_reasoning = False

    def feed(self, text: str) -> str:
        """输入一段增量文本，返回其中属于正文的部分。"""
        self._buffer += text
        parts: list[str] = []
        while self._buffer:
            if self._in_reasoning:
                index = self._buffer.find(_CLOSE)
                if index == -1:
                    keep = _partial_tag(self._buffer, _CLOSE)
                    self._buffer = self._buffer[-keep:] if keep else ""
                    break
                self._buffer = self._buffer[index + len(_CLOSE):]
                self._in_reasoning = False
                continue
            index = self._buffer.find(_OPEN)
            if index == -1:
                keep = _partial_tag(self._buffer, _OPEN)
                if keep:
                    parts.append(self._buffer[:-keep].replace(_CLOSE, ""))
                    self._buffer = self._buffer[-keep:]
                else:
                    parts.append(self._buffer.replace(_CLOSE, ""))
                    self._buffer = ""
                break
            parts.append(self._buffer[:index].replace(_CLOSE, ""))
            self._buffer = self._buffer[index + len(_OPEN):]
            self._in_reasoning = True
        return "".join(parts)

    def flush(self) -> str:
        """流结束时把剩下的内容交出来，没有闭合的思考块直接丢弃。"""
        if self._in_reasoning:
            self._buffer = ""
            return ""
        text = self._buffer.replace(_CLOSE, "")
        self._buffer = ""
        return text
