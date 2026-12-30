TERMINALS = "。！？!?；;\n"
CLOSERS = "”’」』）)》\"'"
SOFT_BREAKS = "，,、：:"


class SentenceSplitter:
    """把 LLM 的流式文本增量切成完整句子，句子一完整就送去合成语音。"""

    def __init__(self, max_chars: int = 60):
        self._max_chars = max_chars
        self._buf = ""

    def push(self, delta: str) -> list[str]:
        self._buf += delta
        sentences: list[str] = []
        while (cut := self._find_cut()) is not None:
            sentence = self._buf[:cut].strip()
            self._buf = self._buf[cut:]
            if sentence:
                sentences.append(sentence)
        return sentences

    def flush(self) -> str:
        tail = self._buf.strip()
        self._buf = ""
        return tail

    def _find_cut(self) -> int | None:
        for i, ch in enumerate(self._buf):
            if ch in TERMINALS or (ch == "." and self._buf[i + 1 : i + 2] == " "):
                end = i + 1
                # 句末标点后面紧跟的引号、括号归入同一句
                while (closer := self._buf[end : end + 1]) and closer in CLOSERS:
                    end += 1
                return end
        if len(self._buf) >= self._max_chars:
            # 迟迟没有句末标点：在最后一个逗号处切开，避免长句拖慢首句
            for i in range(len(self._buf) - 1, -1, -1):
                if self._buf[i] in SOFT_BREAKS:
                    return i + 1
            return self._max_chars
        return None
