# AI 语音聊天应用：工具调研与实现方案（Web 优先）

> 版本：v0.2 实现版 · 日期：2026-12-18（v0.1 讨论稿为 2026-12-11）
> 现状：Web 端已按本文方案实现，代码在 `voicechat/`；本文已按实测结果更新，标注「实测」的数字来自本机（i5-14600KF + RTX 5070）。
> 目标：用 Python 实现一个「语音输入 → AI 按风格回复 → 语音播报」的多轮语音聊天应用，先在电脑上跑通 Web 端，后续扩展 iOS / Android。
> 说明：文中价格、免费额度、版本号均检索于 2026-12-11，厂商会调整，落地前请以官网为准。

---

## 0. 结论速览

| 环节 | 首选（零成本起步） | 备选 |
| --- | --- | --- |
| 语音识别 STT | **faster-whisper**（本地，MIT，99 种语言） | SenseVoice（中文更准）/ Groq Whisper API（免部署）/ Azure / 阿里云 Paraformer |
| 语音增强降噪 | **sherpa-onnx GTCRN**（本地，模型仅 536KB，已接入，默认开启、前端可关） | dpdfnet 系列 / WebRTC 内置 noiseSuppression（已有） |
| 大模型 LLM | **MiniMax-M3**（已接入，OpenAI 兼容） | 智谱 GLM-4.7-Flash（免费）/ DeepSeek-flash / Ollama 本地（完全离线） |
| 语音合成 TTS | **edge-tts**（免费、约 300+ 音色，可调语速音调）· **sherpa-onnx Kokoro 本地离线版已接入**（中文的备用声音，edge-tts 连不上时自动顶上） | sherpa-onnx（Kokoro / Matcha，本地离线）/ Azure / ElevenLabs / OpenAI |
| 通信方式 | **FastAPI + WebSocket**，浏览器 AudioWorklet 采集 PCM | — |
| 存储 | **SQLite**（风格 / 会话 / 消息） | — |

核心思路：**三个环节都做成可插拔的 Provider 接口**，通过配置切换具体工具，不绑定任何一家服务；不做「一个实时语音大模型 API 直接出声音」的一体化方案。

**实现现状（2026-12-18）**：采用上表首选组合。语音识别（faster-whisper，GPU）和语音合成（edge-tts）已在本机实测跑通；大模型环节需要 API Key（智谱或 DeepSeek），联调时用模拟的 OpenAI 兼容接口验证了「识别 → 回复 → 播报」整条链路，真实 Key 尚未接入。

---

## 1. 需求与边界

### 1.1 功能需求

| 编号 | 需求 |
| --- | --- |
| F1 | 用户说话 → 识别成文本（类似语音输入法） |
| F2 | 文本 + 用户设定的对话风格 → AI 生成符合风格的回复文本 |
| F3 | 回复文本 + 用户选择的音色 → 生成语音并播放 |
| F4 | 多轮循环，直到用户关闭 session；保留上下文 |
| F5 | 用户可创建 / 编辑 / 删除自己的对话风格（人设） |
| F6 | 用户可选择对话语言和声音（每种语言一女一男），并试听；任何风格都能配任何声音 |
| F7 | 本期只做 Web（桌面浏览器优先，兼容手机浏览器） |

### 1.2 非功能需求

- **延迟**：一轮对话从说完话到听到声音，目标 2–3.5 秒。
- **可打断**：AI 说话时用户开口，应能立即停止播报并进入下一轮。
- **成本**：个人使用，优先零成本或接近零成本。
- **隐私**：提供「完全本地」的组合选项（音频不出本机）。
- **可扩展**：后端协议与平台无关，后续 iOS / Android 客户端可复用。

### 1.3 本期不做

- 账号体系与多用户隔离（先单用户本地使用）。
- 实时语音大模型一体式 API（OpenAI Realtime、Gemini Live 等）。
- iOS / Android 原生客户端。

---

## 2. 总体架构

### 2.1 架构图

```mermaid
flowchart LR
    subgraph Browser["浏览器（Web 前端）"]
        MIC["麦克风<br/>getUserMedia"] --> AW["AudioWorklet<br/>PCM16 / 16kHz"]
        AW --> WSJS["WebSocket 客户端"]
        WSJS --> PLAY["音频播放队列<br/>Web Audio（常驻 AudioContext）"]
        UI["界面<br/>聊天区 · 风格编辑 · 音色选择"]
    end

    subgraph Server["Python 后端（FastAPI）"]
        WS["/ws/chat 会话通道"]
        SESS["ChatSession<br/>会话编排 + 状态机"]
        VADX["EndpointDetector<br/>端点检测"]
        PROMPT["PromptBuilder<br/>风格 → System Prompt"]
        SPLIT["SentenceSplitter<br/>流式分句"]
        REST["REST API<br/>personas / voices / sessions"]
        STORE["SQLite<br/>风格 · 会话 · 消息"]
    end

    subgraph Providers["可插拔工具层"]
        STT["STTProvider<br/>faster-whisper / SenseVoice / Groq"]
        LLM["LLMProvider<br/>GLM / DeepSeek / Ollama"]
        TTS["TTSProvider<br/>edge-tts / Kokoro / Azure"]
    end

    WSJS <-->|"JSON 控制 + 二进制音频"| WS
    UI <--> REST
    WS --> SESS
    SESS --> VADX
    SESS --> STT
    SESS --> PROMPT
    PROMPT --> LLM
    LLM --> SPLIT
    SPLIT --> TTS
    TTS -->|"音频块"| SESS
    SESS --> STORE
    REST --> STORE
```

### 2.2 设计要点

1. **浏览器只负责采集和播放**：音频在浏览器内转成 16kHz 单声道 PCM16 帧，后端直接拿到裸 PCM，不需要 ffmpeg、不需要处理 webm/opus 容器。
2. **一轮对话是一个异步流水线**：STT → LLM（流式）→ 分句 → TTS（流式）→ 推给前端播放。
3. **流式分句**：LLM 每吐出一句完整的话就立刻送去合成，不必等整段回复生成完，首句延迟明显降低。
4. **Provider 抽象**：三个环节各自定义接口，新增工具只需新增一个类，不改会话逻辑。
5. **会话状态机**：明确 idle / listening / transcribing / thinking / speaking 五个状态，前端据此显示状态并决定何时允许打断。

---

## 3. 工具调研

### 3.1 语音识别 STT（语音 → 文本）

| 工具 | 形态 | 费用 | 支持语言 | 许可 | 优点 | 局限 |
| --- | --- | --- | --- | --- | --- | --- |
| **faster-whisper** | 本地开源 | 免费 | Whisper 系 99 种语言（中英日韩等） | MIT | `pip` 即用；CPU int8 可跑；比原版 Whisper 快约 4 倍、省内存；模型档位多 | 非真正流式（靠分块）；中文准确率弱于国产模型；静音可能「幻听」 |
| **FunASR / SenseVoiceSmall** | 本地开源 | 免费 | 中 / 英 / 日 / 韩 / 粤 | 代码 MIT，模型权重另有模型许可（商用前核对） | 234M 参数、非自回归、延迟低；同时输出语种、情感、事件；厂商自测中文 CER 约 8%，明显优于 Whisper 系（22–31%） | 依赖 PyTorch；输出带 `<\|zh\|>` 等标签需清洗；仅 5 个语种；基准为厂商自测 |
| **sherpa-onnx**（内置 SenseVoice / Paraformer） | 本地开源 | 免费 | 中 / 英 / 日 / 韩 / 粤（SenseVoice 模型） | Apache-2.0 | 一个包同时提供 ASR、VAD、TTS；纯 onnxruntime，不需要 PyTorch；Windows 友好 | 需手动下载模型文件；文档偏工程 |
| **Groq Whisper API** | 云 | 免费层有限速；付费 whisper-large-v3-turbo **$0.04/小时音频**，large-v3 $0.111/小时 | 99 种 | 商业服务 | 极快（约 228 倍实时）；OpenAI 兼容接口；免部署 | 需联网；音频出境；免费层有限速 |
| **OpenAI Whisper API** | 云 | whisper-1 **$0.006/分钟**（约 $0.36/小时） | 99 种 | 商业服务 | 稳定、免部署 | 需国外支付方式 |
| **Azure Speech** | 云 | F0 免费层：实时转写 **5 小时/月** | 140+ 语言区域 | 商业服务 | 企业级稳定；与 Azure TTS 同一账号 | 需 Azure 账号；超额按量计费 |
| **阿里云 Paraformer** | 云 | paraformer-1 **0.00008 元/秒**；每主账号每月免费 36,000 秒（10 小时）；实时版 0.00024 元/秒 | 中文为主 | 商业服务 | 国内访问稳定；中文识别好 | 需实名认证 |
| **讯飞语音听写** | 云 | 个人认证免费包 2 万次 / 90 天 | 中英 | 商业服务 | 国内稳定；方言支持好 | 免费包有有效期 |
| **Web Speech API** | 浏览器内置 | 免费 | 取决于浏览器 | 浏览器能力 | 零后端成本 | Chrome 会把音频送到 Google；不可控；Firefox Android 不支持 → 只做兜底，不做主方案 |

**如何使用**

```python
# 1) faster-whisper（本地，推荐起步）
# pip install faster-whisper
from faster_whisper import WhisperModel
model = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8")   # GPU: device="cuda", compute_type="float16"
segments, info = model.transcribe(pcm_float32_16k, language="zh", beam_size=5, vad_filter=True)
text = "".join(s.text for s in segments).strip()

# 2) SenseVoice（FunASR）
# pip install funasr   （需要 torch）
from funasr import AutoModel
model = AutoModel(model="iic/SenseVoiceSmall", trust_remote_code=True, device="cuda:0")
res = model.generate(input=pcm_float32_16k, language="auto", use_itn=True)
text = res[0]["text"]          # 形如 "<|zh|><|NEUTRAL|><|Speech|><|woitn|>你好"，需要清洗标签

# 3) sherpa-onnx（免 torch 的本地方案）
# pip install sherpa-onnx，并下载 sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17
import sherpa_onnx
recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
    model=".../model.int8.onnx", tokens=".../tokens.txt", num_threads=4, use_itn=True, language="auto")
stream = recognizer.create_stream()
stream.accept_waveform(16000, pcm_float32_16k)
recognizer.decode_stream(stream)
text = stream.result.text

# 4) Groq（云，OpenAI 兼容）
from openai import OpenAI
client = OpenAI(api_key=GROQ_KEY, base_url="https://api.groq.com/openai/v1")
text = client.audio.transcriptions.create(model="whisper-large-v3-turbo", file=open("a.wav", "rb"), language="zh").text
```

**模型档位（Whisper 系）**：tiny 39M / base 74M / small 244M / medium 769M / large-v3 约 1.55B / large-v3-turbo 约 798M。CPU 上 turbo 基本可实时，small/base 更快；中文建议至少 small 起步。

### 3.2 大模型 LLM（文本 → 回复文本）

所有候选都提供 OpenAI 兼容接口，因此**一个 `LLMProvider` 实现即可切换所有家**。

| 工具 | 费用 | 上下文 | 特点 | 适用 |
| --- | --- | --- | --- | --- |
| **MiniMax-M3** | 输入约 2.1、输出约 8.4 元每百万 token（官网标注为五折后价） | 1M | OpenAI 兼容 `https://api.minimax.cn/v1`；输出约 100+ TPS；另有 M2.7、M2.7-highspeed，角色扮演向的 M2-her | **本项目已选用** |
| **智谱 GLM-4.7-Flash** | **免费**（GLM-4-Flash 亦免费） | 200K | 30B 总参 / 3B 激活；新用户另赠 2000 万 token；有频率限制 | 零成本首选 |
| **DeepSeek deepseek-flash** | 输入（缓存未命中）$0.15 / $0.30 每百万 token（闲 / 峰）；缓存命中 $0.003 / $0.006；输出 $0.60 / $1.20 | 1M | 便宜；支持思考 / 非思考模式；高峰时段为北京时间 09:00–12:00、14:00–18:00（工作日） | 质量更高、仍很便宜 |
| **DeepSeek deepseek-v4-pro** | 输入 $0.66 / $1.32；输出 $1.98 / $3.96（每百万 token） | 1M | 更强 | 高质量对话 |
| **Ollama**（qwen3 / llama 等） | 免费（本地） | 依模型 | 完全离线、隐私最好；OpenAI 兼容 `http://localhost:11434/v1` | 32GB 内存 + 12GB 显存可跑 7B–14B 量化模型 |
| 通义千问（百炼） | 部分模型在华北2 有免费额度，其余按量 | 依模型 | 国内稳定 | 备选 |
| Moonshot Kimi / 火山方舟豆包 / OpenAI / Anthropic | 按量计费 | 依模型 | 各有优势 | 备选 |

**如何使用**

```python
# pip install openai
from openai import AsyncOpenAI

# 智谱（免费）
client = AsyncOpenAI(api_key=ZHIPU_KEY, base_url="https://open.bigmodel.cn/api/paas/v4")
# MiniMax（本项目使用）
# client = AsyncOpenAI(api_key=MINIMAX_KEY, base_url="https://api.minimax.cn/v1")
# DeepSeek
# client = AsyncOpenAI(api_key=DEEPSEEK_KEY, base_url="https://api.deepseek.com")
# Ollama 本地
# client = AsyncOpenAI(api_key="ollama", base_url="http://localhost:11434/v1")

stream = await client.chat.completions.create(
    model="glm-4.7-flash", messages=[{"role": "system", "content": "..."}, {"role": "user", "content": "你好"}],
    temperature=0.7, stream=True)
async for chunk in stream:
    delta = chunk.choices[0].delta.content or ""
```

**提示**：语音对话对 LLM 的要求是「短、准、口语化」，不必用最贵的模型；延迟比参数规模更重要。

**实测（2026-12-20）**：用 Token Plan 订阅 Key 调用 MiniMax 返回 `429 已达到 Token Plan 用量上限，请升级 Token Plan 套餐或购买积分补充用量`，需要购买积分或升级套餐后才能正常使用。应用层表现正常：识别照常、界面弹出「生成回复失败」并提供「重试」按钮。

**思考过程（thinking）**：M3 等推理模型会把思考过程混在正文里返回，形如 `<think>...</think>`，直接朗读会很奇怪。两条处理办法：请求时带 `thinking: {"type": "disabled"}` 关掉它（实测首 token 从 2.6s 降到 1.1s），同时代码里加了一层过滤兜底（`app/core/reasoning.py`），把可能出现的思考内容从流里剔掉。注意只有 M3 支持关闭，M2.7 系列关不掉。

### 3.3 语音合成 TTS（文本 → 语音）

| 工具 | 形态 | 费用 | 语言 / 音色 | 许可 | 优点 | 局限 |
| --- | --- | --- | --- | --- | --- | --- |
| **edge-tts**（v7.3.1） | 云（微软 Edge 朗读服务） | **免费，无需 API Key** | 约 300+ 音色，覆盖 100+ 语言地区；中文含 Xiaoxiao / Yunxi / Yunjian / Xiaoyi / Yunyang / Yunxia 及东北话、陕西话 | 库 LGPLv3 | 音色多、自然；可调语速 / 音量 / 音调；输出 mp3 流；一行命令试听 | **非官方接口**，微软未授权商用，可能限流或变更，无 SLA |
| **sherpa-onnx TTS**（Kokoro / Matcha / VITS / Piper / KittenTTS） | 本地 | 免费 | Kokoro v1.1-zh 含 100 个中文音色；Matcha zh-baker 中文女声 | Apache-2.0 | CPU 可跑；离线；与 ASR / VAD 同一个包 | 需下载模型；自然度与音色数不如云端 |
| **Kokoro-82M** | 本地 | 免费 | v1.0：54 音色 / 9 种语言；v1.1-zh：追加 100 位中文说话人；24kHz | Apache-2.0 | 仅 82M 参数，CPU 友好 | 不支持声音克隆 |
| **Piper** | 本地 | 免费 | 语言覆盖广，中文音色少（如 zh_CN-huayan） | GPL-3.0-or-later（2025 年起） | 延迟极低、部署轻 | 中文音色少 |
| **CosyVoice**（FunAudioLLM） | 本地 | 免费 | 中 / 英 / 日 / 韩 + 方言；支持零样本声音克隆 | Apache-2.0 | 可克隆音色 | 需 GPU，部署较重 |
| **ChatTTS** | 本地 | 免费 | 中 / 英 | 非商用许可（代码 AGPL，模型 CC BY-NC） | 对话语气自然 | 商用受限；音色随机需固定随机种子 |
| **OpenAI TTS** | 云 | tts-1 $15 / 百万字符；tts-1-hd $30；gpt-4o-mini-tts $0.60 / 百万文本 token | 多语言 | 商业服务 | 稳定、音质好 | 需国外支付 |
| **ElevenLabs** | 云 | 免费 10,000 credits/月（约 10 分钟）；付费 $0.08 / 千字符（旗舰）或 $0.04（Turbo / Flash） | 70+ 语言 | 商业服务 | 音质与表现力最好 | 免费版 API 不能用声音库音色；额度小 |
| **Azure Speech TTS** | 云 | F0 免费层：Neural **50 万字符/月**；标准 $15 / 百万字符，HD $22，定制音色 $24 | 140+ 语言区域 | 商业服务 | 与 edge-tts 同源音色但有 SLA、可商用 | 需 Azure 账号 |
| **DeepSeek TTS** | 云 | $0.45 / 万字符（限时 $0.225） | 语言支持需实测 | 商业服务 | 与 DeepSeek LLM 同一账号 | 较新，文档与稳定性待验证 |

**如何使用**

```python
# edge-tts（推荐起步）
# pip install edge-tts
import edge_tts

voices = await edge_tts.list_voices()                 # 列出全部音色（含 ShortName / Gender / Locale）
communicate = edge_tts.Communicate("你好，今天过得怎么样？", voice="zh-CN-XiaoxiaoNeural", rate="+0%", pitch="+0Hz", volume="+0%")
async for chunk in communicate.stream():
    if chunk["type"] == "audio":                      # mp3 数据块，可边收边转发给前端
        await ws.send_bytes(chunk["data"])
```

```powershell
# 命令行直接试听 / 查看音色
edge-tts --list-voices
edge-tts --voice zh-CN-YunxiNeural --text "你好" --write-media hello.mp3
```

```python
# sherpa-onnx 本地 TTS（以 Kokoro 为例，参数以官方文档为准）
import sherpa_onnx
tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
    model=sherpa_onnx.OfflineTtsModelConfig(
        kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(model=".../model.onnx", voices=".../voices.bin", tokens=".../tokens.txt"),
        num_threads=4, provider="cpu")))
audio = tts.generate("你好", sid=0, speed=1.0)        # audio.samples / audio.sample_rate
```

**常用中文音色（edge-tts，以 `--list-voices` 实际输出为准）**

| 音色 ID | 性别 | 风格 |
| --- | --- | --- |
| zh-CN-XiaoxiaoNeural | 女 | 温暖、亲切 |
| zh-CN-YunxiNeural | 男 | 自然、年轻 |
| zh-CN-YunjianNeural | 男 | 浑厚、激昂（体育解说风） |
| zh-CN-XiaoyiNeural | 女 | 活泼、可爱 |
| zh-CN-YunyangNeural | 男 | 新闻播报 |
| zh-CN-YunxiaNeural | 男 | 童声 |
| zh-CN-liaoning-XiaobeiNeural | 女 | 东北话 |
| zh-CN-shaanxi-XiaoniNeural | 女 | 陕西话 |
| en-US-AriaNeural / en-US-JennyNeural / en-US-GuyNeural / en-GB-SoniaNeural / en-GB-RyanNeural | — | 英语（口语陪练用） |

### 3.4 辅助组件

| 组件 | 选型 | 说明 |
| --- | --- | --- |
| 录音采集 | 浏览器 `getUserMedia` + `AudioContext({sampleRate:16000})` + `AudioWorklet` | 直接产出 PCM16，无需 ffmpeg；**必须 https 或 localhost** |
| 播放 | **Web Audio**：`AudioContext` + `decodeAudioData` + `AudioBufferSourceNode`，常驻一个音频流顺序播放 | 采样级可控，可对句首做增益补偿；打断时清空队列并 `stop()` 当前音源 |
| 端点检测 VAD | 起步：帧 RMS 能量阈值；进阶：`silero-vad`（`pip install silero-vad`，MIT）或 sherpa-onnx 内置 VAD | 决定「一句话什么时候说完」 |
| 语音增强降噪 | **sherpa-onnx GTCRN**（本地，`gtcrn_simple.onnx` 仅 536KB，Apache-2.0）| 流式逐帧处理，CPU 实时率约 4%；压掉稳态噪声，避免 VAD 误触发和 Whisper 幻听。备选模型 dpdfnet（稳态噪声上信噪比更高，但人声干扰场景反而更差、耗时翻倍） |
| Web 框架 | FastAPI + `uvicorn[standard]`（自带 WebSocket 支持） | 同时托管静态前端，零构建 |
| HTTP / SDK | `openai`（LLM 与云端语音）、`httpx` | — |
| 存储 | 标准库 `sqlite3` | 风格、会话、消息三张表 |
| 配置 | `pydantic-settings` + `.env` | API Key 只留在服务端 |
| 数值处理 | `numpy` | PCM 与 float32 互转 |

### 3.5 推荐组合与成本估算

| 方案 | STT | LLM | TTS | 费用 | 特点 |
| --- | --- | --- | --- | --- | --- |
| **A：零成本推荐** | faster-whisper 本地 | 智谱 GLM-4.7-Flash | edge-tts | **0 元** | 只需注册智谱；语音不出本机（但文本会发给智谱） |
| **B：高质量低成本** | faster-whisper 本地 | DeepSeek-flash | edge-tts | 约 **0.1 元 / 10 分钟** | 回复质量更好 |
| **C：完全离线** | faster-whisper / SenseVoice 本地 | Ollama 本地 | sherpa-onnx Kokoro / Matcha | **0 元** | 隐私最好；依赖本机算力（你的机器 32GB 内存 + RTX 5070 足够） |
| **D：全云免部署** | Groq Whisper | DeepSeek-flash | Azure / DeepSeek TTS | 约 $0.01–0.05 / 10 分钟 | 本机无需装模型；需要联网 |

**成本测算口径**（10 分钟会话）：用户说话约 4 分钟；AI 回复约 1500 字符、20 轮；LLM 输入约 4 万 token、输出约 1600 token。
- DeepSeek-flash 高峰价：40,000 × $0.30/百万 + 1,600 × $1.20/百万 ≈ $0.014 ≈ 0.1 元；闲时减半。
- Groq STT：4 分钟 = 1/15 小时 × $0.04 ≈ $0.003。
- Azure F0：每月 5 小时转写 + 50 万字符合成，轻度使用不超免费额度。

---

## 4. 系统设计

### 4.1 目录结构

```text
voicechat/
├─ app/
│  ├─ main.py                    # FastAPI 入口：挂载静态文件、注册路由
│  ├─ config.py                  # 读取 .env 的配置对象
│  ├─ models.py                  # Persona / Message / Voice 等数据类
│  ├─ api/
│  │  ├─ deps.py                 # 从 app.state 取存储与 Provider
│  │  ├─ routes_personas.py      # 风格 CRUD
│  │  ├─ routes_voices.py        # 声音列表 / 试听
│  │  ├─ routes_sessions.py      # 会话与历史
│  │  ├─ routes_learning.py      # 查一句怎么说 / 聊天小结
│  │  └─ ws_chat.py              # /ws/chat 会话通道
│  ├─ core/
│  │  ├─ session.py              # ChatSession：一轮对话的编排与状态机
│  │  ├─ languages.py            # 支持的对话语言
│  │  ├─ voices.py               # 每种语言的女声和男声
│  │  ├─ prompts.py              # 风格 → System Prompt
│  │  ├─ splitter.py             # 流式分句
│  │  ├─ vad.py                  # 端点检测
│  │  ├─ learning.py             # 查说法与小结的提示词、结果校验
│  │  ├─ reasoning.py            # 过滤推理模型混在正文里的 <think> 思考内容
│  │  └─ audio.py                # PCM 工具（int16 ↔ float32、WAV 封装）
│  ├─ providers/
│  │  ├─ base.py                 # STTProvider / LLMProvider / TTSProvider / DenoiseProvider 协议
│  │  ├─ registry.py             # 按配置名创建 Provider
│  │  ├─ stt_faster_whisper.py
│  │  ├─ stt_openai_compat.py    # Groq / OpenAI / DeepSeek
│  │  ├─ denoise_sherpa.py       # 流式降噪（sherpa-onnx + GTCRN）
│  │  ├─ llm_openai_compat.py    # 智谱 / DeepSeek / Ollama 通用
│  │  ├─ tts_edge.py
│  │  └─ tts_openai_compat.py
│  └─ store/
│     ├─ db.py                   # SQLite 读写
│     └─ migrate.py              # 老数据库升级
├─ web/                          # 前端（无构建步骤）
│  ├─ index.html
│  ├─ css/style.css
│  └─ js/
│     ├─ pcm-worklet.js          # AudioWorkletProcessor
│     ├─ audio-capture.js        # 麦克风 → PCM16 帧
│     ├─ audio-player.js         # Web Audio 播放队列：PCM 流式播放 + 起音补偿
│     ├─ ws-client.js            # 连接 / 事件分发
│     ├─ languages.js            # 语言名称、招呼、默认停顿时长
│     ├─ voices.js               # 选语言和声音、试听
│     ├─ persona.js              # 风格管理
│     ├─ helper.js               # 「这句怎么说」
│     ├─ review.js               # 聊天小结
│     └─ app.js                  # 页面状态与交互
├─ scripts/                      # 冒烟测试：smoke_stt.py / smoke_llm.py / smoke_tts.py
├─ tests/                        # test_core.py（分句 / 端点检测 / 提示词）、test_chat.py（WebSocket 集成）
├─ models/                       # 本地 Whisper 模型（从 ModelScope 下载，不入库）
├─ data/                         # SQLite 数据库
├─ .env.example
├─ requirements.txt
└─ .gitignore
```

SenseVoice、本地 sherpa TTS 的 Provider 尚未实现，接口已预留，按同样的模式加一个文件、注册到 `registry.py` 即可。

### 4.2 模块依赖

```mermaid
flowchart TD
    main["app/main.py"] --> ws["api/ws_chat.py"]
    main --> rest["api/routes_*.py"]
    ws --> session["core/session.py"]
    session --> models["app/models.py"]
    session --> prompts["core/prompts.py"]
    session --> splitter["core/splitter.py"]
    session --> vad["core/vad.py"]
    session --> audio["core/audio.py"]
    session --> registry["providers/registry.py"]
    session --> store["store/db.py"]
    registry --> base["providers/base.py"]
    registry --> stt["providers/stt_*.py"]
    registry --> llm["providers/llm_openai_compat.py"]
    registry --> tts["providers/tts_*.py"]
    rest --> store
    rest --> registry
```

### 4.3 核心类图

```mermaid
classDiagram
    class ChatSession {
        +str id
        +Persona persona
        +str language
        +str voice_id
        +list~Message~ history
        +str state
        +run()
        +handle_utterance(pcm)
        +stream_reply()
        +interrupt()
        +close()
    }
    class STTProvider {
        <<interface>>
        +transcribe(pcm, sample_rate, language) str
    }
    class LLMProvider {
        <<interface>>
        +stream(messages, temperature) AsyncIterator~str~
    }
    class TTSProvider {
        <<interface>>
        +synthesize(text, voice_id, rate, pitch, volume) AsyncIterator~bytes~
    }
    class Persona {
        +str id
        +str name
        +str prompt
        +str rate
        +str pitch
        +str volume
        +float temperature
        +int max_sentences
        +bool speaks_first
    }
    class Message {
        +str role
        +str content
        +datetime created_at
    }
    class SentenceSplitter {
        +push(delta) list~str~
        +flush() str
    }
    class EndpointDetector {
        +process(frame) str
        +reset()
    }
    class SessionStore {
        +list_personas() list~Persona~
        +save_persona(p) Persona
        +create_session(persona_id, language, voice) Session
        +save_message(session_id, role, content)
        +list_messages(session_id) list~Message~
    }
    class ProviderRegistry {
        +get_stt(name) STTProvider
        +get_llm(name) LLMProvider
        +tts(language, gender) TTSProvider, voice_id
    }

    ChatSession --> Persona
    ChatSession --> "many" Message
    ChatSession --> STTProvider
    ChatSession --> LLMProvider
    ChatSession --> TTSProvider
    ChatSession --> SentenceSplitter
    ChatSession --> EndpointDetector
    ChatSession --> SessionStore
    ProviderRegistry --> STTProvider
    ProviderRegistry --> LLMProvider
    ProviderRegistry --> TTSProvider
```

Provider 接口定义（`providers/base.py`）：

```python
from typing import Protocol, AsyncIterator

class STTProvider(Protocol):
    name: str
    async def transcribe(self, pcm16: bytes, sample_rate: int = 16000, language: str | None = None) -> str: ...

class LLMProvider(Protocol):
    name: str
    async def stream(self, messages: list[dict], temperature: float = 0.7) -> AsyncIterator[str]: ...

class TTSProvider(Protocol):
    name: str
    async def synthesize(self, text: str, voice_id: str, rate: str = "+0%", pitch: str = "+0Hz", volume: str = "+0%") -> AsyncIterator[bytes]: ...
```

> 本地同步模型（faster-whisper、SenseVoice、sherpa-onnx）用 `asyncio.to_thread` 包装，避免阻塞事件循环。

### 4.4 一轮对话时序

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户
    participant B as 浏览器
    participant S as ChatSession
    participant STT as STT 工具
    participant L as LLM 工具
    participant T as TTS 工具

    U->>B: 按住说话 / 自动监听
    B->>S: 二进制 PCM 帧（16kHz 16bit）
    Note over S: 端点检测判定这句话说完
    S-->>B: 事件 state=transcribing
    S->>STT: transcribe(pcm)
    STT-->>S: "今天天气怎么样"
    S-->>B: 事件 transcript 文本
    S->>S: 写入历史（user）
    S-->>B: 事件 state=thinking
    S->>L: stream(system=风格提示词 + 历史 + 本轮文本)
    loop 流式生成
        L-->>S: 文本增量
        S-->>B: 事件 reply_delta 文本
        S->>S: 累积到句末标点，切出完整句子
        S->>T: synthesize(句子, 音色, 语速, 音调)
        T-->>S: 音频块
        S-->>B: 二进制音频块
    end
    S-->>B: 事件 state=speaking
    S->>S: 写入历史（assistant）
    S-->>B: 事件 reply_done 完整文本
    S-->>B: 事件 state=idle
    U->>B: 继续下一轮，或开口打断
```

### 4.5 会话状态机

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> listening: 收到音频帧或用户按下说话
    listening --> transcribing: 端点检测判定结束或用户松开
    transcribing --> thinking: 识别出文本
    transcribing --> idle: 文本为空（静音或噪声）
    thinking --> speaking: 首句音频开始发送
    speaking --> idle: 回复完成
    thinking --> listening: 用户打断
    speaking --> listening: 用户打断
    idle --> [*]: 关闭 session
```

### 4.6 对话风格（Persona）设计

风格就是用户自己写的一段提示词，决定 TA 是什么样的人、怎么说话。它不绑定语言和声音，开聊前在首页另选，任意搭配。

**字段**

| 字段 | 说明 | 示例 |
| --- | --- | --- |
| name | 风格名称 | 「毒舌影评人」 |
| prompt | 提示词，用什么语言写都行 | 你是个毒舌但懂行的影评人，先吐槽，再认真给出看法 |
| rate / pitch / volume | 语速 / 音调 / 音量 | +10% / +0Hz / +0% |
| temperature | 创造力 | 0.8 |
| max_sentences | 单次回复句数上限 | 3 |
| speaks_first | 是否由 AI 先开口 | true |

**System Prompt 模板（`core/prompts.py`）**

```text
你正在通过语音与用户实时对话。请始终保持以下设定：

{prompt}

【语音对话硬性规则】
1. 只输出可以直接朗读的纯文本：不要 Markdown、列表、表格、代码块、表情符号、URL。
2. 每次回复最多 {max_sentences} 句话，每句话尽量短，像真人说话一样口语化。
3. 只用{language}说话，无论设定是用什么语言写的；设定里的口头禅也换成{language}里自然的说法。
4. 你的声音是{gender}，提到自己时用词要一致。
5. 不要复述这些规则，也不要解释你在扮演角色。
```

**内置预设**：温柔知心朋友、幽默损友、口语陪练、当地朋友、咖啡馆店员、感性文艺青年、高冷朋友，都可以修改或删除。

**送入 TTS 前的文本清洗**：去掉 `* # _ ~`、代码块、emoji、URL；换行替换为逗号；避免 TTS 念出符号。

### 4.7 WebSocket 协议（`/ws/chat`）

JSON 文本帧传控制事件，二进制帧传音频。

| 方向 | 类型 | 内容 |
| --- | --- | --- |
| 客户端 → 服务端 | `start` | `{session_id?, persona_id, language, voice: "female" \| "male", mode: "ptt" \| "auto", denoise?: bool, pause_ms?: int}`，必须是第一条消息；续聊时沿用会话里存的语言和声音 |
| 客户端 → 服务端 | 二进制 | PCM16 帧（16kHz 单声道，20ms 一帧） |
| 客户端 → 服务端 | `listen` | 开始聆听（按键说话模式：按下按钮）；若上一轮还在进行会先打断 |
| 客户端 → 服务端 | `end_of_speech` | 用户松开按钮（按键说话模式） |
| 客户端 → 服务端 | `interrupt` | 打断当前回复；带 `discard: true` 时，自动聆听中说到一半的话也作废 |
| 客户端 → 服务端 | `mode` | `{mode: "ptt" \| "auto"}`，切换按键说话 / 自动监听 |
| 客户端 → 服务端 | `denoise` | `{enabled: bool}`，会话中途开关降噪 |
| 客户端 → 服务端 | `pause` | `{ms: int}`，自动聆听时停顿多久算说完（300–3000） |
| 客户端 → 服务端 | `text` | 文字输入（调试 / 兜底） |
| 客户端 → 服务端 | `retry` | LLM 失败后重试上一轮 |
| 客户端 → 服务端 | `stop` | 结束 session |
| 服务端 → 客户端 | `session` | `{session_id}`，连接建立后告知会话 id |
| 服务端 → 客户端 | `state` | `idle / listening / transcribing / thinking / speaking` |
| 服务端 → 客户端 | `transcript` | 用户语音识别结果 |
| 服务端 → 客户端 | `reply_delta` | 回复文本增量 |
| 服务端 → 客户端 | `reply_done` | 完整回复文本 |
| 服务端 → 客户端 | `audio_start` / `audio_end` | 一段音频的开始 / 结束（含格式、采样率、是否被打断） |
| 服务端 → 客户端 | 二进制 | 音频块（edge-tts 为 mp3；本地 TTS 可为 PCM） |
| 服务端 → 客户端 | `error` | 错误信息（环节、原因、是否可重试） |

### 4.8 REST API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/personas` | 风格列表 |
| POST | `/api/personas` | 新建风格 |
| PUT | `/api/personas/{id}` | 修改风格 |
| DELETE | `/api/personas/{id}` | 删除风格 |
| GET | `/api/voices` | 可选声音：每种语言一女一男 |
| GET | `/api/voices/{language}/{gender}/preview` | 试听；可带 `rate`、`pitch`，以及 `text` 朗读指定句子（最长 300 字） |
| GET | `/api/sessions` | 会话列表（最近 50 条） |
| GET | `/api/sessions/{id}/messages` | 历史消息 |
| DELETE | `/api/sessions/{id}` | 删除会话 |
| POST | `/api/transcribe?lang=zh` | 识别一段 PCM16 录音（最长 1 分钟），不进入对话 |
| POST | `/api/sessions/{id}/phrase` | 查一句话用这次聊天的语言怎么说 |
| POST | `/api/sessions/{id}/review` | 生成聊天小结，没有新消息时返回上次的结果 |
| GET | `/api/health` | 当前各环节的 Provider 配置 |

会话由 WebSocket 的 `start` 消息创建（不带 `session_id` 即新建），没有单独的创建接口。

### 4.9 数据模型（SQLite）

```sql
CREATE TABLE personas (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, prompt TEXT DEFAULT '', rate TEXT DEFAULT '+0%', pitch TEXT DEFAULT '+0Hz', volume TEXT DEFAULT '+0%',
  temperature REAL DEFAULT 0.7, max_sentences INTEGER DEFAULT 3, speaks_first INTEGER DEFAULT 1,
  created_at TEXT, updated_at TEXT);

CREATE TABLE sessions (
  id TEXT PRIMARY KEY, persona_id TEXT, language TEXT DEFAULT '', voice TEXT DEFAULT 'female', title TEXT, started_at TEXT, ended_at TEXT);

CREATE TABLE messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, interrupted INTEGER DEFAULT 0, created_at TEXT);

CREATE TABLE reviews (
  session_id TEXT PRIMARY KEY, last_message_id INTEGER NOT NULL, content TEXT NOT NULL);
```

上下文窗口：System Prompt + 最近 N 条消息（默认 12 条）；更早的消息后续可做摘要压缩。

### 4.10 前端设计

**三个区域**

1. **对话区**：消息气泡（用户文本 / AI 文本）、状态指示（聆听中 / 思考中 / 说话中）、底部控制条（按住说话按钮、降噪开关、自动监听开关、停止 / 打断按钮）。
2. **风格面板**：风格列表 + 编辑表单（名字、提示词，更多设置里有语速 / 音调滑块、创造力、是否先开口）；语言和声音在首页单独选。
3. **会话面板**：历史会话列表。

**采集（`pcm-worklet.js` 核心逻辑）**

```javascript
class PcmCapture extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0][0];
    if (!ch) return true;
    const pcm = new Int16Array(ch.length);
    for (let i = 0; i < ch.length; i++) {
      const s = Math.max(-1, Math.min(1, ch[i]));
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    this.port.postMessage(pcm.buffer, [pcm.buffer]);
    return true;
  }
}
registerProcessor('pcm-capture', PcmCapture);
```

```javascript
const ctx = new AudioContext({ sampleRate: 16000 });
await ctx.audioWorklet.addModule('/static/js/pcm-worklet.js');
const node = new AudioWorkletNode(ctx, 'pcm-capture');
node.port.onmessage = e => ws.send(e.data);       // 累积到 20–30ms 再发，减少帧数
```

**播放**：每收到一个 `audio_start` → `audio_end` 的音频块序列就播放一句；edge-tts 现在直接输出 **PCM 流**（24kHz 单声道），前端攒够 350ms 就开始播、后续块随到随排程（`audio_start` 事件带 `format` 和 `sample_rate`）；mp3 Provider 仍走整句缓冲解码。播放用 **Web Audio**：常驻一个 `AudioContext`，句首做起音处理（见 4.17），再用 `AudioBufferSourceNode` 顺序播放。收到 `interrupt` 时清空队列并 `stop()` 当前音源。

**注意事项**

- 麦克风需要安全上下文：`https://` 或 `localhost`。局域网内用手机访问必须配 HTTPS（mkcert / Caddy 自签证书）。
- 手机浏览器要求用户手势后才能启动音频播放与录音。
- iOS Safari 的 `AudioContext` 需要在点击事件里 `resume()`。

### 4.11 关键实现细节

**会话编排（`core/session.py` 伪代码）**

```python
class ChatSession:
    async def handle_utterance(self, pcm: bytes):
        await self.set_state("transcribing")
        try:
            text = await self.stt.transcribe(pcm, language=self.persona.language)
        except Exception as e:
            await self.send_error("stt", e); return await self.set_state("idle")
        if not text.strip():
            return await self.set_state("idle")
        await self.send_json({"type": "transcript", "text": text})
        self.history.append(Message("user", text))
        await self.store.save_message(self.id, "user", text)

        await self.set_state("thinking")
        reply = await self.stream_reply()
        self.history.append(Message("assistant", reply))
        await self.store.save_message(self.id, "assistant", reply)
        await self.set_state("idle")

    async def stream_reply(self) -> str:
        splitter, full = SentenceSplitter(), ""
        messages = build_messages(self.persona, self.history)
        async for delta in self.llm.stream(messages, temperature=self.persona.temperature):
            full += delta
            await self.send_json({"type": "reply_delta", "text": delta})
            for sentence in splitter.push(delta):
                await self.speak(sentence)
        tail = splitter.flush()
        if tail:
            await self.speak(tail)
        await self.send_json({"type": "reply_done", "text": full})
        return full

    async def speak(self, sentence: str):
        text = sanitize_for_tts(sentence)
        if not text:
            return
        await self.send_json({"type": "audio_start", "format": "mp3"})
        async for chunk in self.tts.synthesize(text, self.persona.voice_id, self.persona.rate, self.persona.pitch):
            await self.ws.send_bytes(chunk)
        await self.send_json({"type": "audio_end"})
```

**分句规则**：遇到句末标点（`。！？!?；;` 及后跟空格的英文句点）即切出；缓冲区超过约 60 字仍未遇到句末标点，则在最后一个逗号处切分，避免长句拖慢首句。

**端点检测（起步版）**：每 20ms 帧计算 RMS；连续若干帧高于阈值视为开始说话；静音持续 ≥ 450ms 视为说完（外语角色默认 1 秒，可调，见 4.22）；总时长 < 300ms 丢弃。后续可替换为 silero-vad。

### 4.12 延迟预算

| 环节 | 预估 | 实测（本机，4.3 秒语音） | 优化手段 |
| --- | --- | --- | --- |
| 判断说完 | 0.45s（静音阈值；外语角色默认 1s） | — | 缩短阈值；按键说话模式可立即结束 |
| STT | 0.3–1.0s | GPU 0.2s；CPU int8 3.9s | GPU、更小模型、流式 ASR |
| LLM 首 token | 0.3–1.0s | 1.1s（MiniMax-M3，关闭思考） | 关闭思考过程、更小模型、缩短上下文 |
| 首句生成完 | 0.3–0.8s | 0.3s | 提示词强制短句 |
| TTS 首块 | 0.2–0.5s（edge-tts） | 1.7s（含建连） | 换本地 TTS；复用连接 |
| **到第一句声音** | **约 2–3.5s** | **实测约 3.4s（说完到听到声音）** | 见 4.19 |

补充实测：edge-tts 每次合成都有约 1.5 秒的建连开销。多句回复的句间停顿已通过 4.19 的句间流水线消除（实测 0.00s）。

### 4.13 打断（Barge-in）

1. 前端检测到用户开始说话（按键说话模式：按下按钮；自动模式：音量超阈值）→ 立即停止播放、清空队列 → 发送 `interrupt`。
2. 服务端取消当前回复任务（`asyncio.Task.cancel()`），中止 LLM 流与 TTS 流，发送 `audio_end(interrupted=true)`，状态回到 listening。
3. 已经播给用户听过的句子保留在历史里（标记 `interrupted`），使上下文与用户实际听到的内容一致。

### 4.14 错误处理

| 环节 | 失败表现 | 处理 |
| --- | --- | --- |
| STT | 超时 / 模型异常 | 返回 `error(stt)`，回到 idle，会话保留 |
| STT 结果为空 | 静音、噪声 | 静默回到 idle，不打扰用户 |
| LLM | 鉴权失败 / 限流 / 超时 | 返回 `error(llm, retryable)`，前端显示「重试」按钮 |
| LLM Key 未填 | `401 login fail (1004)`：请求头里没有 API Secret Key | 检查 `.env` 的 `LLM_API_KEY` 是否为空 |
| LLM 额度用尽 | `429 已达到 Token Plan 用量上限` | 去开放平台购买积分或升级套餐 |
| TTS | 某句合成失败 | 跳过该句音频，文本照常显示；连续失败则降级为纯文本回复 |
| WebSocket 断开 | 网络问题 | 保存历史；前端自动重连并用 `session_id` 续聊 |
| 超时阈值 | — | STT 15s、LLM 首 token 20s、TTS 单句 15s |

### 4.15 配置（`.env`）

```ini
# STT
STT_PROVIDER=faster_whisper          # faster_whisper | openai_compat
WHISPER_MODEL=models/faster-whisper-large-v3-turbo   # 模型名或本地目录
WHISPER_DEVICE=cuda                  # cpu | cuda
WHISPER_COMPUTE_TYPE=float16         # int8 | float16

# 语音增强（降噪）
DENOISE_PROVIDER=sherpa              # sherpa | none
DENOISE_MODEL=models/denoise/gtcrn_simple.onnx
DENOISE_THREADS=2

# LLM（OpenAI 兼容），只用于生成回复文本
LLM_BASE_URL=https://api.minimax.cn/v1
LLM_API_KEY=your_key_here
LLM_MODEL=MiniMax-M3
LLM_TIMEOUT=20
LLM_THINKING=disabled                 # 关闭推理模型的思考过程（MiniMax 专有）

# TTS
TTS_PROVIDER=edge                    # edge | sherpa | openai_compat；声音在 app/core/voices.py 里选
TTS_VOICE_FEMALE=nova                # 只用于 openai_compat
TTS_VOICE_MALE=onyx

# 服务
HOST=127.0.0.1
PORT=8000
HISTORY_WINDOW=12
```

### 4.16 测试

- **Provider 冒烟脚本**：`scripts/smoke_stt.py`（读一段 wav → 打印文本）、`smoke_llm.py`（打印流式回复）、`smoke_tts.py`（生成 mp3）。先保证三段各自可用，再联调。
- **假 Provider**：返回固定文本与静音音频，用于确定性测试会话编排与分句。
- **WebSocket 集成测试**：用 `fastapi.testclient` 的 `websocket_connect` 模拟一整轮。
- **前端**：用浏览器工具走一遍「按住说话 → 看到文本 → 听到声音 → 打断」。

### 4.17 起音偏小 / 句首被吃掉的定位与修复

**现象**

- 第一版：每条回复开头约 0.3 秒的声音明显比后面小声。
- 第二版（第一版修复之后）：开头几个字几乎听不见，比修复前更糟。

**定位过程**

1. **音源**：把 edge-tts 输出的 mp3 解码成 PCM，按窗口算 RMS。每段语音开头都有 0.14–0.24 秒的数字静音（低于 -70 dBFS），紧接着的第一个音节起音偏软：比整句稳态低 4–8dB，弱起的辅音（h、s、x 等气音）甚至低 30dB 以上。
2. **播放链路**：原来每句话都 `new Audio(blob)` 起一个独立的媒体流，浏览器和系统（蓝牙音箱等）每次新建流都要重新起播，既有 100–200ms 的起播空档，设备端的增益爬坡也会落在每个句子的开头。
3. **第一版修复引入的回归（实测）**：第一版会「裁掉开头静音」，起点用「相对峰值 -32dB」判定。弱起的辅音低于这个阈值，起点就被判晚，于是把句首的真实语音一起裁掉。6 句真实 TTS 音频里有 5 句被裁掉的部分含 -40 ~ -60 dBFS 的真实信号（例如「哈哈」「好的」开头的气音）。另外增益曲线限制「每个窗口最多比前一个窗口高 15%」，一旦某个窗口算出的增益小于 1（即衰减），后面约 0.2 秒的增益都会被压住。

**修复（现版本）**

- 播放链路从 `<audio>` 元素改成**常驻 `AudioContext` 的 Web Audio**：整轮对话只开一条音频流，句子之间不再重新起播；`AudioBufferSourceNode` 起播是采样级精确的。
- 播放前做句首增益补偿（`web/js/audio-player.js` 的 `planCompensation` / `applyCompensation`）：
  - **不再裁剪任何采样**：音频长度和内容完全不变，开头的数字静音原样保留（顺带充当设备起播的缓冲）；
  - 补偿**只放大、不衰减**：增益限制在 1–2.5 倍之间，低于 -80 dBFS 的静音窗口不动；
  - 补偿起点取第一个非静音窗口，弱起的辅音也能被覆盖；补偿时长 350ms，结束后 80ms 线性回落；
  - 增益在相邻窗口中心之间线性插值，没有台阶，也没有「逐步抬升」的限制；
  - 排程提前量从 20ms 提到 50ms，避免起播时丢掉开头。

**效果**（6 句真实 TTS 音频，用 Node 跑前端同一份逻辑）

| | 处理前 | 处理后 |
| --- | --- | --- |
| 时长 | — | 完全不变（不裁剪） |
| 增益范围 | — | 1.00–2.50（无衰减） |
| 「好的」句首两个 50ms 窗口 | -53 / -28 dBFS | -45 / -20 dBFS |
| 「说实话」句首两个 50ms 窗口 | -43 / -27 dBFS | -35 / -19 dBFS |

后端单元测试 21 项通过；浏览器侧确认整轮对话正常、控制台无报错。

> 说明：系统输出层面的回环录音在当前环境不可用（Windows WASAPI 回环、PyAudio 的 `as_loopback` 都不支持），所以设备端是否还叠加了增益爬坡，需要实际听一下确认。

### 4.18 语音增强（降噪）：从复杂声音里专注人声

**目标**：过滤环境噪声（空调、风扇、键盘、远处音乐等），让端点检测和语音识别只对「人声」敏感。经确认，本期只做降噪，不区分说话人（任何人说话都会被识别）；「只认我的声音」（声纹门控）作为后续扩展。

**方案**：`sherpa-onnx` 的流式语音增强 `OnlineSpeechDenoiser` + GTCRN 模型（`gtcrn_simple.onnx`，536KB，Apache-2.0）。纯本地、免费、CPU 实时（实测实时率 4.3%，即 20ms 的音频 0.9ms 处理完）。实现为 `providers/denoise_sherpa.py`，协议 `DenoiseProvider`（process / flush / reset），降噪器带流式状态，每个会话单独实例化。

**流水线位置**：音频帧进入 `ChatSession` 后**先降噪，再给 VAD / 端点检测 / STT**。好处是端点检测也基于干净音频做判断，噪声不再误触发对话；代价是识别拿到的是增强后的音频（轻微音质损伤，见下面的实测）。

**开关**：前端页脚「降噪」复选框（localStorage 记忆），通过 `denoise` 字段随 start 消息和 `{type:"denoise", enabled}` 事件传给后端；`.env` 的 `DENOISE_PROVIDER=none` 可整体关闭；模型缺失或加载失败时自动退回不降噪，只打日志不报错。

**模型选型实测**（真实 TTS 语音混噪声，同一套 faster-whisper 识别，CER 为字错误率）

| 场景 | 未降噪 | GTCRN | dpdfnet_baseline | dpdfnet2 |
| --- | --- | --- | --- | --- |
| 白噪声 0dB | 0.28 | **0.28（文本更接近原句）** | 0.34 | 0.47 |
| 粉噪 0dB | 0.06 | 0.06 | 0.06 | 0.06 |
| 其他人说话 0dB | **0.53** | **0.53** | 0.72 | 0.78 |
| 实时率（CPU） | — | **4.3%** | 5.0% | 10.3% |

dpdfnet 在稳态噪声上信噪比提升更高（+28dB vs GTCRN 的 +13dB），但在「其他人说话」场景反而把识别弄得更差、耗时翻倍，且无法解决「只认我」的问题，故选 GTCRN。

**关键实测：降噪的主要价值是抑制误触发，而不是提高低信噪比下的转写准确率**

- 纯噪声（无人说话，电平 = 典型语音音量）喂给自动监听模式 5 秒：**降噪关闭时 VAD 被噪声触发进入 listening**（继续下去会转写出幻听文本并得到一条 AI 回复）；**降噪开启时全程保持空闲**。
- Whisper 对纯噪声本身就会幻听（实测输出「按摩」），降噪后残留仍可能幻听，但在流水线里降噪开启时噪声根本走不到 STT。
- 代价：信噪比极低（≤-5dB）时，降噪对语音的轻微损伤可能让转写略差（实测 -5dB 白噪声下多了几个错字）；日常麦克风场景（浏览器 WebRTC 降噪已先处理一遍）通常在 10dB 以上，影响可忽略。所以做成开关，用户可按环境选择。

**局限与后续**

- 不能区分说话人：别人说话照样会被识别并回复。后续可加声纹门控（sherpa-onnx 的 `SpeakerEmbeddingExtractor`，注册 5 秒声纹，每段话先比对再放行）。
- 「我和别人同时说话」的混合人声分离需要更重的模型（sherpa-onnx 有 `OfflineSourceSeparation`），实时性和音质都有代价，暂不做。
- 打断检测（barge-in）仍在前端用原始音量判断，噪声大的环境可能误打断；可后续改为基于服务端降噪后的音量。

### 4.19 延迟优化：句间流水线 + 流式播放（已实现，含断音修复 4.19.1）

针对 4.12 实测的延迟问题，落地了三个优化（不改任何外部服务、不换音色）：

**① TTS 句间流水线（后端）**

原来每句必须「合成完 → 发送完」才轮到下一句，句间有约 2 秒空档。现在 LLM 流式分句与语音播放解耦（`core/session.py` 的 `_speak_worker`）：分句器每吐出一句就进队列；播放器按顺序播放，同时**最多预合成后面 3 句**（`_SynthJob` 后台任务，边合成边把音频块放进队列）。实测 4 句回复的句间空档从约 2s 降到 **0.00s**，10.8s 的语音在 4.66s 内全部发送完毕。打断时统一取消播放器与所有预合成任务。

**② VAD 静音阈值 700ms → 450ms（后端）**

每轮固定省 0.25s。实测 450ms 不会把正常的句中停顿误判成说完。

**③ TTS 输出改为流式 PCM + 前端边收边播**

- 后端：edge-tts 的 mp3 流用自研的 mp3 帧切分器（`providers/tts_edge.py` 的 `_Mp3StreamDecoder`）按帧切块，凑 8 帧（约 0.4s）用 av 解码成 24kHz 单声道 PCM16，**边合成边产出**，不再等整句。
- 前端：`audio-player.js` 新增 PCM 流式路径——攒够 350ms 起播（正好覆盖起音补偿窗口），后续音频块随到随排程，全程保持常驻 `AudioContext`（不会退回旧版每句新建媒体流的起音问题）。mp3 Provider（openai_compat）仍走旧的整句路径。

**实测效果**（mock LLM 固定文本 + 真实 edge-tts，从发送文本算起）

| 指标 | 优化前 | 优化后 |
| --- | --- | --- |
| 首个音频块到达 | ~3.4s（整句合成完才开始发） | **1.7–2.3s**（首批 PCM 即发） |
| 句间空档 | ~2s/句 | **0.00s** |
| 4 句 10.8s 语音全部送达 | ~12s | **4.7s** |

**修复流式播放的断音（4.19.1）**

上线流式播放后出现「断断续续，像网络卡顿」。实测定位：edge-tts 的音频到达是「突发 + 停顿」式的，且**到达速率会随微软侧限流波动**——正常时 4.7 倍实时，被限流时只有 1.1 倍实时，停顿可达 0.3s。而首版流式播放是「随到随播」，缓存余量只有起播的 350ms，停顿击穿余量就断一下。修复：

- **前端抖动缓冲**：音频到达后先攒着，始终保持播放位置之前有 400ms 余量（`BUFFER_AHEAD`），低于才补排一批（每批 ≥100ms）；起播前缀 350ms 不变（起音补偿用）；
- **后端块粒度** 0.24s → 0.12s，缓冲管理更平滑；
- **合成失败自动重试**：edge-tts 偶发掐断连接（close 1006），还没出过声的句子自动重试最多 3 次（间隔递增）；预合成并发从 3 降到 2，减少被限流的概率；
- 合成超时的报错补充了明确文案。

用 Node 模拟实测到达节奏对比：随到随播会出现周期性间隙，400ms 抖动缓冲下全程连续。**注意**：当 edge-tts 被严重限流（到达速率 ≈1.0–1.1 倍实时）时，任何缓冲都无法完全避免断音——这是免费非官方接口的天花板，彻底解决需要换本地 TTS 或 Azure TTS（见 3.3）。

**附带修复**：删除风格后其历史会话会让 `/api/sessions` 500（LEFT JOIN 出 NULL `persona_name`），已用 `COALESCE` 修复；TTS 音色为空时回退到 `TTS_DEFAULT_VOICE`。

**进一步的空间**（未做）：换更快的 LLM（见 3.2）、流式 STT。TTS 侧已于 4.20 接入本地 Kokoro，彻底摆脱限流问题。

### 4.20 本地 TTS（Kokoro）：彻底解决断音（已实现）

edge-tts 是微软非官方免费接口，到达速率随限流波动（实测 1.1–7 倍实时），限流时段流式播放会出现断音，任何缓冲都无法根治。已接入**本地离线 TTS** 作为替代：

- **模型**：sherpa-onnx + Kokoro v1.1-zh（Apache-2.0），103 个中文音色（含男女声），24kHz；模型 325MB + voices.bin 537MB，下载解压到 `models/tts-kokoro/kokoro-multi-lang-v1_1/` 即可。
- **踩坑：英语被整词跳过**。多语言模型必须同时挂**美式英语、英式英语、中文三个词典**（`lexicon-us-en.txt,lexicon-gb-en.txt,lexicon-zh.txt`，逗号分隔）。最初只挂了中文词典，日志刷 `OOV word skipped: 'practice'`：英语单词全部不在词典里被整词丢弃，77 字符的英语句子只生成 0.63s 音频（正常约 4s），表现为"英语回复卡顿、只有开头一小段有声音"。补齐三个词典后：英语 4.12s、混合文本 3.40s，全部正常，速度 2.6–3.2 倍实时。
- **实现**：`providers/tts_sherpa.py`。生成走 CPU 多线程（`asyncio.to_thread` 不阻塞事件循环），输出与 edge 相同的 PCM16 块，会话流水线 / 前端播放零改动。数字、日期、电话号码用 rule FST 规范化（如「十点半」「13800xxxxxxx」）。
- **实测**（i5-14600KF，2 线程）：生成速度 **2.8–2.9 倍实时**，整轮 4 句 8.8s 语音 4.1s 全部送达（对照 4.19 表）；完全离线，无限流、无网络抖动。
- **限制**：不支持音调调整（pitch 忽略），音量以增益近似；音色自然度略逊于 edge-tts 的微软神经网络音色；语速映射为 0.5–2.0 倍。
- **切换**：`.env` 中 `TTS_PROVIDER=sherpa`（当前已启用）。最初中文全部改用本地声音，现在改为在线优先、本地备用（见 4.23）。
- **回退**：改回 `TTS_PROVIDER=edge` 即可，两套配置随时切换。

### 4.21 多语言角色与界面改版（已实现）

> 角色与语言、音色绑定的部分已被 4.23 取代。

- **语言表**：`app/core/languages.py` 统一存放语言名称、edge-tts 默认音色、试听文本；前端对应 `web/js/languages.js`。新增语言改这两处。
- **语音合成按语言选择**：`registry.tts(language)`。Kokoro 只有中英词典，西语、法语、日语、韩语会自动改用 edge-tts，中英文仍走本地。
- **内置角色分批**：`DEFAULT_PERSONAS` 按数据库版本分批，老数据库升级时只补新增的（西语 2 个、法语 2 个），不会找回用户已删除的角色。
- **界面**：首页选角色（按语言筛选、试听、最近会话），点进去才开始对话，浏览器因此允许开场白出声。对话页中央的声波圆跟随麦克风或 AI 的音量；字幕可以关掉练听力。
- **断线重连**：按 1/2/4/8 秒间隔重试。用户说过话就带 `session_id` 续聊，否则重新开始（只有开场白的会话服务端不保留）。
- **误触**：按住说话不足 0.3 秒视为误触，前端发 `interrupt` 作废，不送识别。
- **缓存**：静态文件返回 `Cache-Control: no-cache`，Service Worker 改为网络优先，更新后不会混用新旧脚本。

### 4.22 口语学习辅助（已实现）

对话本身的流程不变，AI 仍然不在聊天中纠错。前两项只用于外语角色，中文角色不显示。

- **聊天小结**：聊满 2 句后返回首页时出现「看小结」，「最近聊过」里的旧会话也能打开。内容是一句做得好的地方，加最多 3 句「原话 → 更自然的说法」，可以用角色的声音听一遍。
  - 用户点开才调用 LLM，不点不花额度；结果存进 `reviews` 表，之后没有新消息就直接复用。
  - 模型引用的原话必须能在用户说过的话里找到，对不上的丢掉，避免纠正用户没说过的句子。
  - 文字来自语音识别，提示词要求忽略标点和明显听错的词，界面上也注明可能是识别错误。
- **这句怎么说**：卡壳时点按钮，用中文说或打字，换回一句符合当前对话的外语并读出来，用户照着说即可接着聊。
  - 中文录音走单独的识别接口，不进对话记录，AI 不会接话。
  - 自动聆听时，查询和朗读期间不上传麦克风声音，说到一半的话作废，避免 AI 误以为轮到自己。
- **停顿时长可调**：自动聆听时停顿多久算说完，中文默认 0.45 秒，外语默认 1 秒（边想边说容易被抢话）。设置里可调 0.3–2.5 秒，按语言分别记住，拖动后立即生效。代价是自动聆听时外语回复晚约 0.55 秒；按住说话不受影响。

### 4.23 每种语言两个声音，风格与声音分开（已实现）

原来一个角色绑定一种语言和一个音色，想换语言就得重建角色；音色列表又太长（本地 103 个，edge-tts 英语、西语各 40 多个），多数没有区别。现在首页先选语言和声音，再点一个风格开聊。

**声音**（`app/core/voices.py`，换声音改这里）

| 语言 | 女声 | 男声 |
| --- | --- | --- |
| 中文 | 晓晓（备用：本地 56 号） | 云希（备用：本地 88 号） |
| 英语 | Ava | Andrew |
| 西班牙语 | Elvira | Álvaro |
| 法语 | Yvette | Yves |
| 意大利语 | Isabella | Diego |
| 日语 | Nanami | Keita |
| 韩语 | SunHi | InJoon |

- **挑选依据**：先排除新闻、体育解说类，再用自动评分模型 UTMOS 比较候选。这个模型主要用英语训练，分差也小，只作参考，最终以实际试听为准。
- **本地模型只念中文**：Kokoro 念英语时会跳过词典里没有的词，133 个日常词漏了 25 个（movies、that's、weekends 等）。所以只有中文有本地备用，外语聊天需要联网。
- **中文在线优先、本地备用**（`providers/tts_fallback.py`，`TTS_PROVIDER=sherpa` 时生效）：本地声音听起来机械，语速也慢（同样 10 句，56 号比晓晓慢 13%，88 号比云希慢 40%），所以中文默认用晓晓和云希。一句话重试一次仍失败，或 8 秒没合成完，就整句改用本地声音，并保持 60 秒再试在线，避免声音来回切换。
- **旧列表的性别标注有误**：本地 4–7 号标为男声，实测音高 235–247Hz，是女声；58 号起才基本是男声。

**风格**

- 只有一段提示词。系统提示词要求只说所选语言，所以中文写的风格可以直接用于意大利语；自称的用词与女声、男声一致。
- **开场白现场生成**：风格不再对应某种语言，固定的开场白用不了，改由模型按风格先开口。5 秒内没有内容就用该语言备好的一句，不让用户干等。代价是开场比原来多等一次模型的首字时间。
- 语言和声音记在会话上，续聊、查说法、小结都沿用当时的选择。

**老数据库升级**（`app/store/migrate.py`，首次启动时自动执行）

- 先备份为同目录下的 `voicechat.v2.db`，再在一个事务里升级。
- 用户改过或自建的角色保留，原来的设定、风格、习惯、禁止事项、开场白合并成一段提示词。
- 没改过的内置角色换成新版；英、西、法三个口语陪练合成一个，聊天记录跟着转过去。
- 旧会话按原来角色的语言和音色性别补上记录；角色早已删除的查不到语言，只能回看。

---

## 5. 环境与依赖

**本机现状（已核查）**

| 项 | 状态 |
| --- | --- |
| 操作系统 | Windows 11 家庭中文版 64 位 |
| CPU / 内存 | i5-14600KF（14 核 20 线程）/ 约 32GB |
| GPU | NVIDIA RTX 5070（12GB 显存） |
| Python | 已安装 3.11.9（用户目录），项目虚拟环境在 `voicechat/.venv` |
| ffmpeg | 未安装（本方案不需要） |
| Node / Git | Node v26.13.1 / Git 2.53 |

**安装建议**

1. 安装 Python 3.11（3.10–3.12 均可）：`winget install Python.Python.3.11`，或从 python.org 下载安装并勾选 Add to PATH。
2. 创建虚拟环境：`python -m venv .venv` → `.venv\Scripts\Activate.ps1`。
3. 安装依赖（见下）。
4. GPU 加速：已实测可用。ctranslate2 4.9.3 自带 cuDNN，只缺 cuBLAS，装 `nvidia-cublas-cu12` 后 `cuda + float16` 即可跑在这块 RTX 5070 上，识别 4.3 秒语音约 0.2 秒；不装则用 `cpu + int8`，约 3.9 秒。

**依赖清单（`requirements.txt`）**

```text
fastapi
uvicorn[standard]
pydantic-settings
openai
edge-tts
faster-whisper
numpy
# 可选
sherpa-onnx        # 本地 ASR / VAD / TTS 一体，免 torch
silero-vad         # 精准端点检测
funasr             # SenseVoice（需要 torch）
```

---

## 6. 实施路线

当前进度（2026-12-18）：阶段 0–4 已完成，自动化测试 17 项通过；手机浏览器只做了基本自适应，尚未实测。阶段 5–6 未开始。

| 阶段 | 内容 | 产出 / 验收 |
| --- | --- | --- |
| 0 环境 | 装 Python、建虚拟环境、装依赖、申请 LLM Key | `python --version` 与依赖导入成功 |
| 1 工具冒烟 | 分别跑通 STT / LLM / TTS 三个脚本 | 能识别一段录音、拿到流式回复、生成一段 mp3 |
| 2 Web MVP | FastAPI + WebSocket + 单页前端；按键说话；一个内置风格、一个音色 | 浏览器里完成一轮「说话 → 文本 → 回复 → 声音」 |
| 3 风格与音色 | 风格 CRUD、音色列表与试听、语速 / 音调、会话历史 | 能自建风格并用新音色对话 |
| 4 体验优化 | 流式分句 TTS、自动监听（VAD）、打断、错误重试、手机浏览器适配 | 多轮对话顺畅，可随时打断 |
| 5 加固 | 自动化测试、日志、HTTPS、PWA | 可在局域网用手机访问 |
| 6 移动端 | iOS / Android 客户端 | 复用同一后端协议 |

---

## 7. 风险与注意事项

| 风险 | 说明 | 应对 |
| --- | --- | --- |
| edge-tts 非官方 | 调用微软 Edge 朗读服务，无官方授权、无 SLA，可能限流或变更 | 抽象 TTSProvider；保留本地 TTS（sherpa-onnx）作为后备；商用改用 Azure |
| 浏览器麦克风限制 | 非 https 无法录音 | 本地用 localhost；局域网用自签证书 |
| Whisper 幻听 | 静音或噪声可能被识别成无关文字 | 端点检测 + `vad_filter` + 空结果过滤 |
| 中文识别准确率 | Whisper 系中文弱于国产模型 | 中文场景可切换 SenseVoice |
| LLM 输出不适合朗读 | Markdown、emoji、长段落 | 提示词约束 + 送 TTS 前清洗 + 句数限制 |
| API Key 泄露 | Key 若进入前端会被直接看到 | Key 只放服务端 `.env`，不随静态文件下发 |
| 隐私 | 云端 LLM / TTS 会拿到对话内容 | 需要隐私时切换到方案 C（完全离线） |
| 成本失控 | 云端按量计费 | 设置用量告警；优先免费额度 |
| GPU 兼容性 | 新显卡需要较新 CUDA | 先用 CPU，必要时再折腾 GPU |

---

## 8. 后续扩展（iOS / Android）

- **后端不变**：WebSocket + PCM16 的协议与平台无关，移动端直接复用。
- **最省力路径：PWA**。加 manifest 与 Service Worker，iOS Safari / Android Chrome 可「添加到主屏幕」，获得接近原生的体验；仍需 HTTPS。
- **原生路径**：Capacitor / React Native 封装同一套前端逻辑，替换采集与播放模块。
- **移动端特有注意点**：录音权限与后台限制、音频会话切换（电话打断）、弱网重连、流量消耗（可改为服务端压缩音频）。

---

## 9. 待确认的决策点

1. **主要语言**：以中文为主，还是中英双语（口语陪练）？
2. **LLM 选择**：已定 MiniMax-M3（`https://api.minimax.cn/v1`，OpenAI 兼容，改配置即可切换）；备选智谱免费 / DeepSeek / Ollama 本地。
3. **STT 选择**：faster-whisper（多语言、简单）还是 SenseVoice（中文更准）？
4. **TTS 选择**：接受 edge-tts（非官方、免费、音色多）还是坚持本地 TTS（离线、音色少）？
5. **是否需要多用户 / 登录**？本期默认单用户本地使用。

以上决策点已按推荐组合落地（faster-whisper + 智谱 GLM-4.7-Flash + edge-tts），随时可在 `.env` 切换。尚未确定的是大模型的真实 Key 与实际首 token 延迟。

---

## 10. 手机端（PWA）

2026-12-24 实现。手机上通过**浏览器安装到主屏**使用（PWA），无需应用商店，Android / iPhone 通用，与电脑端共用同一套后端与页面（响应式布局）。

### 11.1 使用步骤

1. **开启手机访问**：`.env` 里 `HOST=0.0.0.0`（已设置），并生成证书：`python make_cert.py`（需一次性 `pip install cryptography`，产出 `certs/dev.crt + dev.key`，已加入 .gitignore）。
2. **启动**：`python run.py`（读取 .env 的 HOST/PORT/TLS；`--no-tls` 可临时关闭 HTTPS）。日志会打印本机局域网地址（形如 `https://192.168.x.x:8000`）。
3. **手机连接**：手机连同一 Wi-Fi，浏览器打开该地址。
   - **Android（Chrome）**：提示"不安全"时点「高级 → 继续访问」（自签名证书的正常提示）；之后可从浏览器菜单选「安装应用 / 添加到主屏幕」。
   - **iPhone（Safari）**：先装证书——电脑浏览器打开 `http://<电脑IP>:8000/certs/dev.crt` 下载描述文件传到手机安装，再到 设置 → 通用 → VPN与设备管理 里信任；之后 Safari 打开地址「继续访问」，分享菜单选「添加到主屏幕」。
   - **HTTPS 必要性**：手机浏览器的麦克风权限只授予安全上下文（HTTPS），所以局域网访问必须走 TLS，不能直连 http。
4. **主屏图标**：添加到主屏幕后以独立窗口运行，带应用图标（`web/icons/`，由 `make_icons.py` 生成）。

### 11.2 实现要点

| 项 | 说明 |
| --- | --- |
| 响应式布局 | `≤860px` 单列；侧栏变为抽屉（左上角 ☰ 打开，遮罩点击/选中风格后关闭） |
| 触控 | 按住说话按钮用 pointer 事件（触屏/鼠标通用）；输入框字号 16px 防 iOS 聚焦缩放 |
| 安全区 | 刘海屏/底部手势条适配（`env(safe-area-inset-*)`） |
| PWA | `manifest.json` + `sw.js`（静态资源缓存优先+后台更新，API/WS 不缓存）+ 应用图标 |
| 服务端 | `/manifest.json`、`/sw.js`、`/certs/dev.crt` 三个新路由；uvicorn TLS 由 run.py 按配置启用 |
| 复用 | 后端协议零改动；语音采集/播放/识别逻辑与电脑端完全相同 |

### 11.3 注意

- 手机端说话时扬声器外放声音可能触发自动模式的误打断（barge-in），若频繁出现可关掉「自动收音」改按住说话。
- 自签名证书有效期 10 年，换路由器/换 IP 段无需重新生成（SAN 已含全部本机网卡 IP）；若提示失效重新运行 `make_cert.py` 即可。
- 服务关闭后手机端不可用（后端跑在电脑上）。

---

## 11. 参考资料

**语音识别**

- faster-whisper（PyPI）：https://pypi.org/project/faster-whisper/
- FunASR vs faster-whisper 中文对比：https://www.funasr.com/en/blog/funasr-vs-faster-whisper-chinese.html
- SenseVoice 部署指南：https://www.funasr.com/blog/sensevoice-deployment-guide.html
- FunASR（PyPI）：https://pypi.org/project/funasr/
- sherpa-onnx SenseVoice 文档：https://k2-fsa.github.io/sherpa/onnx/sense-voice/
- sherpa-onnx（PyPI）：https://pypi.org/project/sherpa-onnx/
- Groq 定价：https://groq.com/pricing
- OpenAI Whisper API 定价说明：https://www.cartesia.ai/learn/openai-whisper-api-pricing
- Azure Speech 定价：https://azure.microsoft.com/zh-cn/pricing/details/speech/
- 阿里云 Paraformer 计费：https://help.aliyun.com/zh/isi/developer-reference/metering-and-billing
- 讯飞语音听写：https://www.xfyun.cn/services/spark_asr_zh_en_v2.0
- Web Speech API 兼容性（MDN）：https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition

**大模型**

- DeepSeek 模型与价格：https://api-docs.deepseek.com/quick_start/pricing
- 智谱 API 定价：https://docs.bigmodel.cn/cn/guide/start/pricing
- GLM-4.7-Flash 介绍：https://news.qq.com/rain/a/20260120A03LRW00
- 阿里云百炼模型价格：https://help.aliyun.com/zh/model-studio/model-pricing
- 腾讯云 TokenHub 模型价格：https://cloud.tencent.com/document/product/1823/130055

**语音合成**

- edge-tts（PyPI）：https://pypi.org/project/edge-tts/
- edge-tts（GitHub）：https://github.com/rany2/edge-tts
- Kokoro-82M v1.1-zh：https://model.aibase.com/models/details/1915693321273630721
- sherpa-onnx Kokoro 文档：https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/kokoro.html
- sherpa-onnx Matcha 中文示例：https://k2-fsa.github.io/sherpa/onnx/javascript-api/examples/tts_matcha_zh.html
- 开源 TTS 对比（2026）：https://awesomeagents.ai/tools/best-open-source-voice-tts-2026/
- 本地 TTS 模型对比：https://www.yaps.ai/blog/best-local-tts-models
- Piper / Kokoro 许可说明：https://www.promptquorum.com/power-local-llm/local-tts-voice-cloning-piper-coqui-xtts
- ChatTTS：https://chattts.com/zh
- ElevenLabs API 定价：https://elevenlabs.io/zh/pricing/api
- ElevenLabs 免费额度：https://elevenlabs.io/text-to-speech
- TTS API 定价汇总：https://www.assemblyai.com/blog/tts-api-pricing

**辅助**

- silero-vad（PyPI）：https://pypi.org/project/silero-vad/
- silero-vad（GitHub）：https://github.com/snakers4/silero-vad
- 开源 STT 选型（2026）：https://www.assemblyai.com/blog/top-open-source-stt-options-for-voice-applications
