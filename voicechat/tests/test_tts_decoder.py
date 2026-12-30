import io

import av
import numpy as np
import pytest

from app.providers.tts_edge import SAMPLE_RATE, _Mp3StreamDecoder


def make_mp3(seconds: float = 1.0) -> bytes:
    """用正弦波生成一小段 mp3，作为解码器的输入。"""
    t = np.arange(int(SAMPLE_RATE * seconds)) / SAMPLE_RATE
    samples = (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    buffer = io.BytesIO()
    container = av.open(buffer, "w", format="mp3")
    stream = container.add_stream("libmp3lame", rate=SAMPLE_RATE)
    stream.bit_rate = 48000
    # 编码器要求立体声输入；解码端会重采样回单声道
    stereo = np.stack([samples, samples])
    frame = av.AudioFrame.from_ndarray(stereo, format="fltp")
    frame.sample_rate = SAMPLE_RATE
    for packet in stream.encode(frame):
        container.mux(packet)
    for packet in stream.encode(None):
        container.mux(packet)
    container.close()
    return buffer.getvalue()


@pytest.fixture
def mp3_bytes():
    data = make_mp3()
    if not data:
        pytest.skip("本机 av 缺少 libmp3lame 编码器")
    return data


def test_stream_decoder_roundtrip(mp3_bytes):
    """任意切块喂入 + flush，输出应接近原始采样数且能量非零。"""
    decoder = _Mp3StreamDecoder()
    out = bytearray()
    for i in range(0, len(mp3_bytes), 300):
        out += decoder.feed(mp3_bytes[i : i + 300])
    out += decoder.flush()

    pcm = np.frombuffer(out, dtype=np.int16)
    assert abs(len(pcm) - SAMPLE_RATE) < 4000  # 误差小于 4 帧 mp3
    assert np.abs(pcm.astype(np.float32)).max() > 1000


def test_stream_decoder_emits_early(mp3_bytes):
    """喂入前几帧就应该有输出（流式），而不是等整段结束。"""
    decoder = _Mp3StreamDecoder()
    out = bytearray()
    for i in range(0, len(mp3_bytes) // 3, 300):
        out += decoder.feed(mp3_bytes[i : i + 300])
    assert len(out) > 0  # 只喂了 1/3 的数据就有 PCM 产出


def test_stream_decoder_handles_garbage_prefix(mp3_bytes):
    """帧头前的垃圾字节应被跳过，不产生错误或错位。"""
    decoder = _Mp3StreamDecoder()
    out = bytearray()
    out += decoder.feed(b"\x00\x01\x02garbage" + mp3_bytes[: len(mp3_bytes) // 2])
    out += decoder.feed(mp3_bytes[len(mp3_bytes) // 2 :])
    out += decoder.flush()
    pcm = np.frombuffer(out, dtype=np.int16)
    assert abs(len(pcm) - SAMPLE_RATE) < 4000
