import re

TERMINALS = "。！？!?；;\n"
CLOSERS = "”’」』）)》»\"'"
SOFT_BREAKS = "，,、：:"
ABBREVIATIONS = {
    "mr", "mrs", "ms", "dr", "prof", "st", "vs", "etc", "jr",  # 英语
    "sr", "sra", "srta", "dra", "ud", "uds",  # 西班牙语
    "m", "mme", "mlle",  # 法语
}
_CJK = re.compile("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


class SentenceSplitter:
    """把 LLM 的流式文本增量切成完整句子，句子一完整就送去合成语音。"""

    def __init__(self, max_chars: int = 60):
        self._max_chars = max_chars
        self._open_quotes = 0  # 已切出的句子里还没闭合的 «
        self._buf = ""

    def push(self, delta: str) -> list[str]:
        self._buf += delta
        sentences: list[str] = []
        while (cut := self._find_cut()) is not None:
            sentence = self._buf[:cut].strip()
            self._open_quotes += self._quote_balance(cut)
            self._buf = self._buf[cut:]
            if sentence:
                sentences.append(sentence)
        return sentences

    def flush(self) -> str:
        tail = self._buf.strip()
        self._buf = ""
        return tail

    def _quote_balance(self, end: int) -> int:
        return self._buf.count("«", 0, end) - self._buf.count("»", 0, end)

    def _is_abbreviation(self, dot: int) -> bool:
        """Mr. / Sr. / U.S. / p.m. 这类缩写后的点不是句末。"""
        word = re.split(r"[\s(«“\"']", self._buf[:dot])[-1]
        return word.lower() in ABBREVIATIONS or "." in word or (len(word) == 1 and word.isupper() and word != "I")

    def _find_cut(self) -> int | None:
        for i, ch in enumerate(self._buf):
            is_period = ch == "." and self._buf[i + 1 : i + 2] == " " and not self._is_abbreviation(i)
            if ch in TERMINALS or is_period:
                end = i + 1
                # 句末标点后面紧跟的引号、括号归入同一句（法语的 » 前面有空格）
                if len(self._buf) < end + 2 and self._open_quotes + self._quote_balance(end) > 0:
                    return None  # 引号还没闭合，» 可能在下一块里
                if self._buf[end : end + 2] in (" »", "\u00a0»", "\u202f»"):
                    end += 2
                while (closer := self._buf[end : end + 1]) and closer in CLOSERS:
                    end += 1
                return end
        # 字母文字一个词就占五六个字符，上限要比中文宽
        limit = self._max_chars if _CJK.search(self._buf) else self._max_chars * 3
        if len(self._buf) >= limit:
            # 迟迟没有句末标点：优先在逗号处切，其次在空格处切，绝不把单词切断
            for i in range(len(self._buf) - 2, -1, -1):
                if self._buf[i] in SOFT_BREAKS and not self._buf[i + 1].isdigit():
                    return i + 1
            space = self._buf.rfind(" ")
            return space + 1 if space > 0 else limit
        return None


def join_sentences(sentences: list[str]) -> str:
    """拼回整段文本：中日文直接相连，其他语言句间补空格。"""
    text = ""
    for sentence in sentences:
        text += sentence if not text or _CJK.search(text[-2:]) else f" {sentence}"
    return text
