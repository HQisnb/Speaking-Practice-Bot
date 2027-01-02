from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    # TLS 自签名证书（手机访问需要 HTTPS）：留空关闭；python make_cert.py 生成
    tls_certfile: str = "certs/dev.crt"
    tls_keyfile: str = "certs/dev.key"

    # 语音识别：faster_whisper | openai_compat
    stt_provider: str = "faster_whisper"
    whisper_model: str = "models/faster-whisper-large-v3-turbo"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    stt_base_url: str = ""
    stt_api_key: str = ""
    stt_model: str = "whisper-large-v3-turbo"

    # 语音增强（降噪）：sherpa | none
    denoise_provider: str = "sherpa"
    denoise_model: str = "models/denoise/gtcrn_simple.onnx"
    denoise_threads: int = 2

    # 大模型（OpenAI 兼容接口）
    llm_base_url: str = "https://open.bigmodel.cn/api/paas/v4"
    llm_api_key: str = ""
    llm_model: str = "glm-4.7-flash"
    llm_timeout: float = 20.0
    # 推理模型开关：disabled 关闭思考过程，enabled 开启；留空表示不传该参数（目前只有 MiniMax 支持）
    llm_thinking: str = ""

    # 语音合成：edge | sherpa（edge 加中文本地备用）| openai_compat
    tts_provider: str = "edge"

    # sherpa 本地 TTS（Kokoro）模型文件
    tts_sherpa_model: str = "models/tts-kokoro/kokoro-multi-lang-v1_1/model.onnx"
    tts_sherpa_voices: str = "models/tts-kokoro/kokoro-multi-lang-v1_1/voices.bin"
    tts_sherpa_tokens: str = "models/tts-kokoro/kokoro-multi-lang-v1_1/tokens.txt"
    # 多语言模型必须同时挂美式英语、英式英语、中文三个词典，缺英语词典会整词跳过英文
    tts_sherpa_lexicon: str = (
        "models/tts-kokoro/kokoro-multi-lang-v1_1/lexicon-us-en.txt,"
        "models/tts-kokoro/kokoro-multi-lang-v1_1/lexicon-gb-en.txt,"
        "models/tts-kokoro/kokoro-multi-lang-v1_1/lexicon-zh.txt"
    )
    tts_sherpa_rule_fsts: str = (
        "models/tts-kokoro/kokoro-multi-lang-v1_1/number-zh.fst,"
        "models/tts-kokoro/kokoro-multi-lang-v1_1/date-zh.fst,"
        "models/tts-kokoro/kokoro-multi-lang-v1_1/phone-zh.fst"
    )
    tts_sherpa_data_dir: str = "models/tts-kokoro/kokoro-multi-lang-v1_1/espeak-ng-data"
    tts_sherpa_dict_dir: str = "models/tts-kokoro/kokoro-multi-lang-v1_1/dict"
    tts_sherpa_threads: int = 2
    tts_base_url: str = ""
    tts_api_key: str = ""
    tts_model: str = "tts-1"
    tts_voice_female: str = "nova"
    tts_voice_male: str = "onyx"

    history_window: int = 12
    db_path: Path = BASE_DIR / "data" / "voicechat.db"

    @property
    def whisper_model_path(self) -> str:
        path = Path(self.whisper_model)
        return str(path if path.is_absolute() else BASE_DIR / path)

    @property
    def denoise_model_path(self) -> str:
        path = Path(self.denoise_model)
        return str(path if path.is_absolute() else BASE_DIR / path)

    @property
    def tts_sherpa_model_path(self) -> str:
        path = Path(self.tts_sherpa_model)
        return str(path if path.is_absolute() else BASE_DIR / path)

    @property
    def tts_sherpa_voices_path(self) -> str:
        path = Path(self.tts_sherpa_voices)
        return str(path if path.is_absolute() else BASE_DIR / path)

    @property
    def tts_sherpa_tokens_path(self) -> str:
        path = Path(self.tts_sherpa_tokens)
        return str(path if path.is_absolute() else BASE_DIR / path)

    @property
    def tts_sherpa_lexicon_path(self) -> str:
        parts = [Path(p) for p in self.tts_sherpa_lexicon.split(",") if p.strip()]
        return ",".join(str(p if p.is_absolute() else BASE_DIR / p) for p in parts)

    @property
    def tts_sherpa_rule_fsts_paths(self) -> str:
        parts = [Path(p) for p in self.tts_sherpa_rule_fsts.split(",") if p.strip()]
        return ",".join(str(p if p.is_absolute() else BASE_DIR / p) for p in parts)

    @property
    def tts_sherpa_data_dir_path(self) -> str:
        path = Path(self.tts_sherpa_data_dir)
        return str(path if path.is_absolute() else BASE_DIR / path)

    @property
    def tts_sherpa_dict_dir_path(self) -> str:
        path = Path(self.tts_sherpa_dict_dir)
        return str(path if path.is_absolute() else BASE_DIR / path)

    @property
    def tls_certfile_path(self) -> str:
        path = Path(self.tls_certfile)
        return str(path if path.is_absolute() else BASE_DIR / path)

    @property
    def tls_keyfile_path(self) -> str:
        path = Path(self.tls_keyfile)
        return str(path if path.is_absolute() else BASE_DIR / path)
