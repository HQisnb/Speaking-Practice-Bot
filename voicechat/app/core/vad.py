import numpy as np

from app.core.audio import pcm16_to_float32

FRAME_MS = 20
FRAME_BYTES = 320 * 2  # 16kHz、16bit、20ms
SILENCE_MS = 450
SILENCE_RANGE_MS = (300, 3000)


class EndpointDetector:
    """按帧 RMS 能量判断一句话何时开始、何时结束。"""

    def __init__(
        self,
        threshold: float = 0.012,
        start_frames: int = 3,
        silence_ms: int = SILENCE_MS,
        min_speech_ms: int = 300,
    ):
        self._threshold = threshold
        self._start_frames = start_frames
        self.set_silence(silence_ms)
        self._min_speech_frames = min_speech_ms // FRAME_MS
        self.reset()

    def set_silence(self, silence_ms: int) -> None:
        """停顿多久算说完；说话途中也可以改，从下一帧生效。"""
        low, high = SILENCE_RANGE_MS
        self._silence_frames = min(high, max(low, silence_ms)) // FRAME_MS

    def reset(self) -> None:
        self._speaking = False
        self._leading = 0
        self._silence = 0
        self._speech_frames = 0

    @property
    def speech_frames(self) -> int:
        return self._speech_frames

    def process(self, frame: bytes) -> str:
        """返回 'silent' | 'speech' | 'end' | 'discard'（声音太短，当作噪声）。"""
        rms = float(np.sqrt(np.mean(pcm16_to_float32(frame) ** 2)))
        if rms > self._threshold:
            self._silence = 0
            if self._speaking:
                self._speech_frames += 1
                return "speech"
            self._leading += 1
            if self._leading >= self._start_frames:
                self._speaking = True
                self._speech_frames = self._leading
                return "speech"
            return "silent"
        if not self._speaking:
            self._leading = 0
            return "silent"
        self._silence += 1
        if self._silence < self._silence_frames:
            return "speech"
        enough = self._speech_frames >= self._min_speech_frames
        self.reset()
        return "end" if enough else "discard"
