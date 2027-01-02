"""每种语言固定一个女声、一个男声。想换声音，改这里对应的一行就行。

edge-tts 的全部音色可以用 `edge-tts --list-voices` 查看。
"""

from typing import NamedTuple


class VoicePick(NamedTuple):
    id: str
    name: str  # 界面上显示的名字


EDGE_VOICES = {
    "zh": {"female": VoicePick("zh-CN-XiaoxiaoNeural", "晓晓"), "male": VoicePick("zh-CN-YunxiNeural", "云希")},
    "en": {"female": VoicePick("en-US-AvaNeural", "Ava"), "male": VoicePick("en-US-AndrewNeural", "Andrew")},
    "es": {"female": VoicePick("es-ES-ElviraNeural", "Elvira"), "male": VoicePick("es-ES-AlvaroNeural", "Álvaro")},
    "fr": {"female": VoicePick("fr-FR-YvetteNeural", "Yvette"), "male": VoicePick("fr-FR-YvesNeural", "Yves")},
    "it": {"female": VoicePick("it-IT-IsabellaNeural", "Isabella"), "male": VoicePick("it-IT-DiegoNeural", "Diego")},
    "ja": {"female": VoicePick("ja-JP-NanamiNeural", "Nanami"), "male": VoicePick("ja-JP-KeitaNeural", "Keita")},
    "ko": {"female": VoicePick("ko-KR-SunHiNeural", "SunHi"), "male": VoicePick("ko-KR-InJoonNeural", "InJoon")},
}

# 在线声音连不上时的本地备用音色（Kokoro v1.1-zh），TTS_PROVIDER=sherpa 时生效。
# 只用来念中文：英文词典缺常用词（that's、movies 会被整个跳过），也没有英语男声
LOCAL_VOICES = {
    "zh": {"female": "56", "male": "88"},
}
