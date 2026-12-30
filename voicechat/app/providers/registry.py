import logging
import threading
from pathlib import Path

from app.config import Settings
from app.core.languages import LANGUAGES
from app.providers.base import DenoiseProvider, LLMProvider, STTProvider, TTSProvider

logger = logging.getLogger(__name__)


class ProviderRegistry:
    """按配置创建三个环节的 Provider，实例只创建一次。"""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._stt: STTProvider | None = None
        self._llm: LLMProvider | None = None
        self._tts: TTSProvider | None = None
        self._edge: dict[str, TTSProvider] = {}
        self._tts_lock = threading.Lock()  # 预热线程和首个连接可能同时来取

    def stt(self) -> STTProvider:
        if self._stt is None:
            s = self._settings
            if s.stt_provider == "faster_whisper":
                from app.providers.stt_faster_whisper import FasterWhisperSTT

                self._stt = FasterWhisperSTT(s.whisper_model_path, s.whisper_device, s.whisper_compute_type)
            elif s.stt_provider == "openai_compat":
                from app.providers.stt_openai_compat import OpenAICompatSTT

                self._stt = OpenAICompatSTT(s.stt_base_url, s.stt_api_key, s.stt_model)
            else:
                raise ValueError(f"未知的 STT Provider: {s.stt_provider}")
        return self._stt

    def llm(self) -> LLMProvider:
        if self._llm is None:
            s = self._settings
            from app.providers.llm_openai_compat import OpenAICompatLLM

            self._llm = OpenAICompatLLM(s.llm_base_url, s.llm_api_key, s.llm_model, s.llm_timeout, s.llm_thinking)
        return self._llm

    def tts(self, language: str | None = None) -> TTSProvider:
        """按语言取语音合成：本地模型念不了的语言（如西语、法语）自动改用 edge-tts。"""
        with self._tts_lock:
            if self._settings.tts_provider == "edge":
                return self._edge_tts(language)
            tts = self._configured_tts()
            supported = getattr(tts, "languages", None)
            if language and supported and language not in supported:
                return self._edge_tts(language)
            return tts

    def _edge_tts(self, language: str | None) -> TTSProvider:
        language = language or "zh"
        if language not in self._edge:
            from app.providers.tts_edge import EdgeTTS

            configured = self._settings.tts_default_voice
            # 配置的默认音色只用于同语言的风格，避免用中文音色念外语
            matches = configured.lower().startswith(f"{language}-")
            self._edge[language] = EdgeTTS(configured if matches else LANGUAGES.get(language, LANGUAGES["en"]).voice)
        return self._edge[language]

    def _configured_tts(self) -> TTSProvider:
        if self._tts is None:
            s = self._settings
            if s.tts_provider == "sherpa":
                from app.providers.tts_sherpa import SherpaTTS

                self._tts = SherpaTTS(
                    s.tts_sherpa_model_path,
                    s.tts_sherpa_voices_path,
                    s.tts_sherpa_tokens_path,
                    data_dir=s.tts_sherpa_data_dir_path,
                    dict_dir=s.tts_sherpa_dict_dir_path,
                    lexicon=s.tts_sherpa_lexicon_path,
                    rule_fsts=s.tts_sherpa_rule_fsts_paths,
                    num_threads=s.tts_sherpa_threads,
                    default_voice=s.tts_default_voice,
                )
            elif s.tts_provider == "openai_compat":
                from app.providers.tts_openai_compat import OpenAICompatTTS

                self._tts = OpenAICompatTTS(s.tts_base_url, s.tts_api_key, s.tts_model)
            else:
                raise ValueError(f"未知的 TTS Provider: {s.tts_provider}")
        return self._tts

    def denoise(self) -> DenoiseProvider | None:
        """降噪器带流式状态，每个 session 单独创建实例；未配置或模型不可用时返回 None。"""
        s = self._settings
        if s.denoise_provider == "none":
            return None
        if s.denoise_provider != "sherpa":
            raise ValueError(f"未知的降噪 Provider: {s.denoise_provider}")
        if not Path(s.denoise_model_path).exists():
            logger.warning("降噪模型不存在（%s），本次会话不做降噪", s.denoise_model_path)
            return None

        from app.providers.denoise_sherpa import SherpaDenoiser

        try:
            return SherpaDenoiser(s.denoise_model_path, s.denoise_threads)
        except Exception:
            logger.warning("降噪模型加载失败，本次会话不做降噪", exc_info=True)
            return None

    def warmup(self) -> None:
        """启动后在后台预热语音识别和语音合成模型，失败不影响服务启动。"""
        try:
            self.tts()
        except Exception:
            logger.warning("语音合成模型预热失败，将在首次使用时重试", exc_info=True)
        try:
            if warmup := getattr(self.stt(), "warmup", None):
                warmup()
        except Exception:
            logger.warning("语音识别模型预热失败，将在首次使用时重试", exc_info=True)
