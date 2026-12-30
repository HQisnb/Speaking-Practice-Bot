import asyncio
import logging
import os
import site
import sys
import threading
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

from app.core.audio import pcm16_to_float32

logger = logging.getLogger(__name__)


def _add_cuda_dll_directories() -> None:
    """Windows 上 ctranslate2 找不到 pip 安装的 cuBLAS，这里把它所在的目录加入 PATH。"""
    if sys.platform != "win32":
        return
    for site_dir in site.getsitepackages():
        for bin_dir in Path(site_dir).glob("nvidia/*/bin"):
            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


class FasterWhisperSTT:
    name = "faster_whisper"

    def __init__(self, model_path: str, device: str, compute_type: str):
        self._model_path = model_path
        self._device = device
        self._compute_type = compute_type
        self._model: WhisperModel | None = None
        self._lock = threading.Lock()

    def _load(self) -> WhisperModel:
        if self._device == "cuda":
            _add_cuda_dll_directories()
        try:
            return WhisperModel(self._model_path, device=self._device, compute_type=self._compute_type)
        except RuntimeError:
            if self._device == "cpu":
                raise
            logger.warning("CUDA 不可用，改用 CPU 推理（识别会明显变慢）", exc_info=True)
            self._device = "cpu"
            return WhisperModel(self._model_path, device="cpu", compute_type="int8")

    def _transcribe_sync(self, audio: np.ndarray, language: str | None) -> str:
        with self._lock:
            if self._model is None:
                self._model = self._load()
            segments, _ = self._model.transcribe(
                audio,
                language=language,
                beam_size=5,
                vad_filter=True,
                condition_on_previous_text=False,
                # 不给提示词时，中文经常被识别成繁体字
                initial_prompt="以下是普通话的句子。" if language == "zh" else None,
            )
            return "".join(segment.text for segment in segments).strip()

    def warmup(self) -> None:
        """提前加载模型并跑一次完整推理，避免第一轮对话卡顿。"""
        with self._lock:
            if self._model is None:
                self._model = self._load()
            noise = np.random.default_rng(0).normal(0, 0.05, 16000).astype(np.float32)
            list(self._model.transcribe(noise, language="zh", beam_size=5, vad_filter=False))

    async def transcribe(self, pcm16: bytes, sample_rate: int = 16000, language: str | None = None) -> str:
        if sample_rate != 16000:
            raise ValueError("faster-whisper 只接受 16kHz 音频")
        audio = pcm16_to_float32(pcm16)
        return await asyncio.to_thread(self._transcribe_sync, audio, language or None)
