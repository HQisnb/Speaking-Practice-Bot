import sherpa_onnx

from app.core.audio import float32_to_pcm16, pcm16_to_float32

SAMPLE_RATE = 16000


class SherpaDenoiser:
    """流式语音增强（sherpa-onnx + GTCRN），把带噪声的麦克风音频压成干净人声。

    模型内部带状态，需要按顺序持续喂入；一段话结束后用 flush() 取回还缓存在模型里的尾音。
    """

    name = "sherpa"

    def __init__(self, model_path: str, num_threads: int = 2):
        model = sherpa_onnx.OfflineSpeechDenoiserModelConfig(
            gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(model=model_path),
            num_threads=num_threads,
        )
        self._denoiser = sherpa_onnx.OnlineSpeechDenoiser(sherpa_onnx.OnlineSpeechDenoiserConfig(model=model))

    def process(self, pcm16: bytes) -> bytes:
        result = self._denoiser.run(pcm16_to_float32(pcm16), SAMPLE_RATE)
        return float32_to_pcm16(result.samples)

    def flush(self) -> bytes:
        return float32_to_pcm16(self._denoiser.flush().samples)

    def reset(self) -> None:
        self._denoiser.reset()
