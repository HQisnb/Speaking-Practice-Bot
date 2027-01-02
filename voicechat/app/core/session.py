import asyncio
import json
import logging
from collections import deque
from contextlib import suppress
from typing import AsyncIterator

from fastapi import WebSocket, WebSocketDisconnect

from app.core.languages import LANGUAGES
from app.core.prompts import OPENING_CUE, build_messages, build_system_prompt, sanitize_for_tts
from app.core.splitter import SentenceSplitter, join_sentences
from app.core.vad import FRAME_BYTES, SILENCE_MS, EndpointDetector
from app.models import Gender, Persona
from app.providers.base import DenoiseProvider, LLMProvider, STTProvider, TTSProvider
from app.store.db import SessionStore

logger = logging.getLogger(__name__)

STT_TIMEOUT = 15
FIRST_TOKEN_TIMEOUT = 20
OPENING_TIMEOUT = 5  # 开场白等不了太久，超时就用备好的那句
TTS_TIMEOUT = 15
PREROLL_FRAMES = 15  # 保留最近 300ms，避免句首被切掉
BARGE_IN_FRAMES = 10  # AI 回合里连续说够 200ms 才算打断，咳嗽、敲键盘不算
TTS_PREFETCH = 2  # 最多同时预合成的句子数：能盖住句间空档，又不会因并发连接太多被 edge-tts 限流
TTS_ATTEMPTS = 3  # 合成失败自动重试次数（edge-tts 偶发掐断连接，重试一般能成）
TTS_RETRY_DELAY = 0.8


class _SynthJob:
    """一句话的后台合成任务：合成出的音频块先进队列，句子播完上一句后一次性取出发送。"""

    def __init__(self, text: str, tts: TTSProvider, voice_id: str, persona: Persona):
        self.text = sanitize_for_tts(text)
        self._tts = tts
        self._voice_id = voice_id
        self._persona = persona
        self.error: Exception | None = None
        self.queue: asyncio.Queue = asyncio.Queue()
        self._got_audio = False
        self.task = asyncio.create_task(self._collect())

    async def _collect(self) -> None:
        p = self._persona
        try:
            if not self.text:  # 只有表情或标点，没有可念的内容
                return
            for attempt in range(TTS_ATTEMPTS):
                try:
                    async for chunk in self._tts.synthesize(self.text, self._voice_id, p.rate, p.pitch, p.volume):
                        self._got_audio = True
                        await self.queue.put(chunk)
                    self.error = None  # 重试成功，清除上次失败记录
                    break
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    # 已经播出去一部分就不重试了（会重复）；只在还没出声时重试
                    self.error = error
                    if self._got_audio or attempt == TTS_ATTEMPTS - 1:
                        break
                    await asyncio.sleep(TTS_RETRY_DELAY * (attempt + 1))
        finally:
            await self.queue.put(None)  # 结束哨兵，即使出错也要让消费者解除阻塞

    async def next_chunk(self) -> bytes | None:
        return await self.queue.get()


class ChatSession:
    """一次对话 session：接收音频帧，串起 STT → LLM → TTS，并把结果推回前端。"""

    def __init__(
        self,
        ws: WebSocket,
        session_id: str,
        persona: Persona,
        language: str,
        gender: Gender,
        history: list,
        mode: str,
        stt: STTProvider,
        llm: LLMProvider,
        tts: TTSProvider,
        voice_id: str,
        store: SessionStore,
        history_window: int,
        denoiser: DenoiseProvider | None = None,
        denoise_enabled: bool = True,
        pause_ms: int = SILENCE_MS,
    ):
        self._ws = ws
        self._session_id = session_id
        self._persona = persona
        self._language = language
        self._system_prompt = build_system_prompt(persona, language, gender)
        self._history = list(history)
        self._mode = mode
        self._stt = stt
        self._llm = llm
        self._tts = tts
        self._voice_id = voice_id
        self._store = store
        self._window = history_window
        self._denoiser = denoiser
        self._denoise_enabled = denoise_enabled
        self._denoise_pending = bytearray()

        self.state = "idle"
        self._frames = bytearray()
        self._preroll: deque[bytes] = deque(maxlen=PREROLL_FRAMES)
        self._vad = EndpointDetector(silence_ms=pause_ms)
        self._vad_pending = bytearray()
        self._turn: asyncio.Task | None = None
        self._interrupted = False
        self._turn_pcm = b""  # 正在识别的这段录音，用户接着说时要拼回去
        self._last_user_text: str | None = None
        self._closed = False

    async def run(self) -> None:
        await self._send({"type": "session", "session_id": self._session_id})
        if not self._history and self._persona.speaks_first:
            self._turn = asyncio.create_task(self._greet())  # 放后台：开场白也能被打断
        try:
            while True:
                message = await self._ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if (data := message.get("bytes")) is not None:
                    await self._on_audio(data)
                elif (text := message.get("text")) is not None:
                    if await self._on_control(json.loads(text)):
                        break
        except WebSocketDisconnect:
            pass
        finally:
            await self.close()

    # ---------- 接收 ----------

    def _denoise(self, data: bytes) -> bytes:
        """降噪器要求整帧（320 采样）输入，不足一帧的部分攒到下一包。"""
        if self._denoiser is None or not self._denoise_enabled:
            return data
        self._denoise_pending += data
        usable = len(self._denoise_pending) - len(self._denoise_pending) % FRAME_BYTES
        if not usable:
            return b""
        chunk = bytes(self._denoise_pending[:usable])
        del self._denoise_pending[:usable]
        return self._denoiser.process(chunk)

    def _denoise_flush(self) -> bytes:
        """把攒着的尾帧和模型内部缓存全部取出来（一段话结束时调用）。"""
        if self._denoiser is None or not self._denoise_enabled:
            pending = bytes(self._denoise_pending)
            self._denoise_pending.clear()
            return pending
        pending = bytes(self._denoise_pending)
        self._denoise_pending.clear()
        if pending:
            # 不足一帧的部分补零凑整，处理完再裁回原长度
            pad = -len(pending) % FRAME_BYTES
            output = self._denoiser.process(pending + b"\x00" * pad) + self._denoiser.flush()
            pending = output[:len(pending)] if len(output) >= len(pending) else pending
        else:
            pending = self._denoiser.flush()
        return pending

    async def _on_control(self, event: dict) -> bool:
        """返回 True 表示结束 session。"""
        match event.get("type"):
            case "listen":
                await self.interrupt()
                await self._set_state("listening")
            case "end_of_speech":
                await self._end_of_speech()
            case "interrupt":
                # 自动监听时，服务端可能已先一步判定打断并开始录音，此时再清空会丢掉用户开头的话；
                # 按住说话时，录音中收到打断表示误触，直接作废；说到一半去查说法时也作废（discard）
                if self._mode == "ptt" or self.state != "listening" or event.get("discard"):
                    await self.interrupt()
            case "denoise":
                self._denoise_enabled = bool(event.get("enabled", True))
            case "pause":
                self._vad.set_silence(int(event.get("ms") or SILENCE_MS))
            case "mode":
                self._mode = "auto" if event.get("mode") == "auto" else "ptt"
                if self._mode == "ptt" and self.state == "listening":
                    await self._end_of_speech()
            case "text":
                if text := (event.get("text") or "").strip():
                    await self.interrupt()
                    await self._send({"type": "transcript", "text": text})
                    self._start_turn(text=text)
            case "retry":
                if self.state == "idle" and self._last_user_text:
                    self._start_turn(retry=True)
            case "stop":
                return True
        return False

    async def _on_audio(self, data: bytes) -> None:
        if not (data := self._denoise(data)):
            return
        if self._mode == "ptt":
            if self.state == "listening":
                self._frames += data
            return
        self._vad_pending += data
        while len(self._vad_pending) >= FRAME_BYTES:
            frame = bytes(self._vad_pending[:FRAME_BYTES])
            del self._vad_pending[:FRAME_BYTES]
            event = self._vad.process(frame)
            if event == "silent":
                if self.state == "listening":
                    self._frames += frame
                else:
                    self._preroll.append(frame)
            elif event == "speech":
                carry = b""
                if self.state in ("transcribing", "thinking", "speaking"):
                    if self._vad.speech_frames < BARGE_IN_FRAMES:
                        self._preroll.append(frame)
                        continue
                    if self.state == "transcribing":
                        carry = self._turn_pcm  # 还没识别完就接着说：前半句不能丢
                    await self.interrupt(reset_vad=False)
                if self.state != "listening":
                    self._frames = bytearray(carry + b"".join(self._preroll))
                    self._preroll.clear()
                    await self._set_state("listening")
                self._frames += frame
            elif event == "discard" and self.state == "listening":
                self._frames.clear()
                await self._set_state("idle")
            elif event == "end" and self.state == "listening":
                await self._end_of_speech()

    async def _end_of_speech(self) -> None:
        if self.state != "listening":
            return
        pcm = bytes(self._frames) + self._denoise_flush()
        self._frames.clear()
        self._turn_pcm = pcm
        self._start_turn(pcm=pcm)

    # ---------- 一轮对话 ----------

    def _start_turn(self, pcm: bytes | None = None, text: str | None = None, retry: bool = False) -> None:
        self._interrupted = False
        self._turn = asyncio.create_task(self._run_turn(pcm, text, retry))

    async def _run_turn(self, pcm: bytes | None, text: str | None, retry: bool) -> None:
        try:
            if pcm is not None:
                await self._set_state("transcribing")
                try:
                    text = await asyncio.wait_for(
                        self._stt.transcribe(pcm, language=self._language), STT_TIMEOUT
                    )
                except Exception as error:
                    await self._send_error("stt", error)
                    return
                if not text.strip():
                    return
                await self._send({"type": "transcript", "text": text})
            if not retry:
                self._last_user_text = text
                self._history.append(self._store.add_message(self._session_id, "user", text))
            await self._set_state("thinking")
            messages = build_messages(self._system_prompt, self._history, self._window)
            if (reply := await self._stream_reply(self._think(messages))) is not None:
                self._save_assistant(reply)
        finally:
            if not self._interrupted and not self._closed:
                await self._set_state("idle")

    async def _think(self, messages: list[dict], timeout: float = FIRST_TOKEN_TIMEOUT) -> AsyncIterator[str]:
        tokens = self._llm.stream(messages, temperature=self._persona.temperature).__aiter__()
        try:
            yield await asyncio.wait_for(tokens.__anext__(), timeout)
        except StopAsyncIteration:
            raise ValueError("模型没有给出内容") from None
        async for delta in tokens:
            yield delta

    async def _opening(self) -> AsyncIterator[str]:
        """按风格现想一句开场白；模型没能及时想出来就用备好的那句，不让用户干等。"""
        messages = build_messages(self._system_prompt, [], self._window)
        messages.append({"role": "user", "content": OPENING_CUE})
        started = False
        try:
            async for delta in self._think(messages, OPENING_TIMEOUT):
                started = True
                yield delta
        except Exception:
            if started:
                raise
            logger.warning("没能生成开场白，改用默认的", exc_info=True)
            yield LANGUAGES[self._language].greeting

    async def _stream_reply(self, tokens: AsyncIterator[str]) -> str | None:
        splitter = SentenceSplitter()
        full = ""
        spoken: list[str] = []
        jobs: list[_SynthJob] = []
        queue: asyncio.Queue = asyncio.Queue()
        worker = asyncio.create_task(self._speak_worker(queue, jobs, spoken))
        try:
            async for delta in tokens:
                full += delta
                await self._send({"type": "reply_delta", "text": delta})
                for sentence in splitter.push(delta):
                    queue.put_nowait(sentence)
            if tail := splitter.flush():
                queue.put_nowait(tail)
            queue.put_nowait(None)  # 结束哨兵：worker 播完剩下的句子后退出
            await worker
            await self._send({"type": "reply_done", "text": full})
            return full
        except asyncio.CancelledError:
            # 只保留用户实际听到的部分，让上下文与听到的内容一致
            if spoken:
                self._save_assistant(join_sentences(spoken), interrupted=True)
            raise
        except Exception as error:
            await self._send_error("llm", error, retryable=self._last_user_text is not None)
            return None
        finally:
            # 打断或出错时，停掉还没播完的合成任务
            worker.cancel()
            for job in jobs:
                job.task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await worker

    async def _speak_worker(
        self, queue: asyncio.Queue, jobs: list[_SynthJob], spoken: list[str]
    ) -> None:
        """按顺序播放队列里的句子；同时预合成后面最多 TTS_PREFETCH 句，消除句间等待。"""
        running: deque[_SynthJob] = deque()
        ended = False
        while not (ended and not running):
            while len(running) < TTS_PREFETCH:
                try:
                    item = queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                if item is None:
                    ended = True
                    break
                job = _SynthJob(item, self._tts, self._voice_id, self._persona)
                jobs.append(job)
                running.append(job)
            if not running:
                if ended:
                    break
                item = await queue.get()
                if item is None:
                    ended = True
                else:
                    job = _SynthJob(item, self._tts, self._voice_id, self._persona)
                    jobs.append(job)
                    running.append(job)
                continue
            await self._speak_job(running.popleft(), spoken)

    async def _speak_job(self, job: _SynthJob, spoken: list[str]) -> None:
        if not job.text:
            return
        await self._set_state("speaking")
        spoken.append(job.text)
        await self._send(
            {
                "type": "audio_start",
                "format": getattr(self._tts, "audio_format", "mp3"),
                "sample_rate": getattr(self._tts, "sample_rate", 24000),
            }
        )
        try:
            # 等整句合成完（含自动重试）再发送：句内播放连续性有保证，
            # 句间空档由预合成（边播上一句边合成下一句）隐藏
            await asyncio.wait_for(job.task, TTS_TIMEOUT)
            if job.error is not None:
                raise job.error
            while (chunk := await job.queue.get()) is not None:
                if self._interrupted:
                    break
                await self._ws.send_bytes(chunk)
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            await self._send_error("tts", "合成超时（服务响应太慢或网络不稳）")
        except Exception as error:
            await self._send_error("tts", error)
        finally:
            await self._send({"type": "audio_end", "interrupted": self._interrupted})

    async def _greet(self) -> None:
        await self._set_state("thinking")
        if (greeting := await self._stream_reply(self._opening())) is not None:
            self._save_assistant(greeting)
        await self._set_state("idle")

    # ---------- 控制 ----------

    async def interrupt(self, reset_vad: bool = True) -> None:
        self._interrupted = True
        task, self._turn = self._turn, None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        self._frames.clear()
        self._denoise_pending.clear()
        if reset_vad:
            self._vad.reset()
        await self._set_state("idle")

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        task, self._turn = self._turn, None
        if task is not None and not task.done():
            self._interrupted = True
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        self._store.end_session(self._session_id)

    def _save_assistant(self, text: str, interrupted: bool = False) -> None:
        self._history.append(self._store.add_message(self._session_id, "assistant", text, interrupted))

    async def _set_state(self, state: str) -> None:
        if state == self.state:
            return
        self.state = state
        await self._send({"type": "state", "state": state})

    async def _send(self, payload: dict) -> None:
        # 客户端已断开时发送会失败，会话马上结束，忽略即可
        with suppress(Exception):
            await self._ws.send_text(json.dumps(payload, ensure_ascii=False))

    async def _send_error(self, stage: str, error: Exception, retryable: bool = False) -> None:
        message = "等待超时，请稍后再试" if isinstance(error, TimeoutError) else str(error)
        await self._send({"type": "error", "stage": stage, "message": message, "retryable": retryable})
