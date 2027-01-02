import logging
import threading
from pathlib import Path
from typing import get_args

from app.config import Settings
from app.core.languages import LANGUAGES
from app.core.voices import EDGE_VOICES, LOCAL_VOICES, VoicePick
from app.models import Gender, Voice
from app.providers.base import DenoiseProvider, LLMProvider, STTProvider, TTSProvider

logger = logging.getLogger(__name__)


class ProviderRegistry:
    """按配置创建三个环节的 Provider，实例只创建一次。"""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._stt: STTProvider | None = None
        self._llm: LLMProvider | None = None
        self._tts: dict[str, TTSProvider] = {}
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

    def tts(self, language: str, gender: Gender) -> tuple[TTSProvider, str]:
        """取念这种语言的服务和音色编号。"""
        provider, voice = self._pick_voice(language, gender)
        return self._tts_provider(provider), voice.id

    def voices(self) -> list[Voice]:
        """界面上可选的声音：每种语言一女一男。"""
        return [
            Voice(language=language, gender=gender, name=self._pick_voice(language, gender)[1].name)
            for language in LANGUAGES
            for gender in get_args(Gender)
        ]

    def _pick_voice(self, language: str, gender: Gender) -> tuple[str, VoicePick]:
        s = self._settings
        if s.tts_provider == "openai_compat":  # 这类音色不分语言
            voice = s.tts_voice_female if gender == "female" else s.tts_voice_male
            return s.tts_provider, VoicePick(voice, voice)
        if s.tts_provider == "sherpa" and language not in LOCAL_VOICES:
            return "edge", EDGE_VOICES[language][gender]  # 本地模型念不好的语言没有备用声音
        return s.tts_provider, EDGE_VOICES[language][gender]

    def _tts_provider(self, name: str) -> TTSProvider:
        with self._tts_lock:
            if name not in self._tts:
                self._tts[name] = self._create_tts(name)
            return self._tts[name]

    def _create_tts(self, name: str) -> TTSProvider:
        s = self._settings
        if name == "edge":
            from app.providers.tts_edge import EdgeTTS

            return EdgeTTS()
        if name == "sherpa":
            from app.providers.tts_edge import EdgeTTS
            from app.providers.tts_fallback import FallbackTTS
            from app.providers.tts_sherpa import SherpaTTS

            local = SherpaTTS(
                s.tts_sherpa_model_path,
                s.tts_sherpa_voices_path,
                s.tts_sherpa_tokens_path,
                data_dir=s.tts_sherpa_data_dir_path,
                dict_dir=s.tts_sherpa_dict_dir_path,
                lexicon=s.tts_sherpa_lexicon_path,
                rule_fsts=s.tts_sherpa_rule_fsts_paths,
                num_threads=s.tts_sherpa_threads,
            )
            local_voices = {
                EDGE_VOICES[language][gender].id: voice_id
                for language, voices in LOCAL_VOICES.items()
                for gender, voice_id in voices.items()
            }
            return FallbackTTS(EdgeTTS(), local, local_voices)
        if name == "openai_compat":
            from app.providers.tts_openai_compat import OpenAICompatTTS

            return OpenAICompatTTS(s.tts_base_url, s.tts_api_key, s.tts_model)
        raise ValueError(f"未知的 TTS Provider: {name}")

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
            self._tts_provider(self._settings.tts_provider)
        except Exception:
            logger.warning("语音合成模型预热失败，将在首次使用时重试", exc_info=True)
        try:
            if warmup := getattr(self.stt(), "warmup", None):
                warmup()
        except Exception:
            logger.warning("语音识别模型预热失败，将在首次使用时重试", exc_info=True)
