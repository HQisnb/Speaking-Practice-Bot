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


def decode_whole(mp3: bytes) -> np.ndarray:
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    frames = av.open(io.BytesIO(mp3)).decode(audio=0)
    return np.concatenate([out.to_ndarray()[0] for frame in frames for out in resampler.resample(frame)])


def test_stream_decoder_matches_whole_file(mp3_bytes):
    """分块解码要和整段解码一致：mp3 帧之间有依赖，分批重开解码器会损坏每批开头。"""
    decoder = _Mp3StreamDecoder()
    out = b"".join(decoder.feed(mp3_bytes[i : i + 300]) for i in range(0, len(mp3_bytes), 300)) + decoder.flush()

    # 容器解码会按 LAME 头裁掉编码器延迟，先对齐再比较
    whole = decode_whole(mp3_bytes).astype(np.float64)
    pcm = np.frombuffer(out, dtype=np.int16).astype(np.float64)
    probe = whole[4000:8000]
    lag = int(np.argmax([np.dot(probe, pcm[4000 + k : 8000 + k]) for k in range(2400)]))
    length = min(len(whole), len(pcm) - lag) - 2000
    noise = np.mean((whole[2000:length] - pcm[2000 + lag : length + lag]) ** 2)
    assert 10 * np.log10(np.mean(whole[2000:length] ** 2) / max(noise, 1e-9)) > 40


@pytest.mark.parametrize("seconds", [0.5, 0.53, 0.56, 0.59, 0.62])
def test_stream_decoder_flush_never_fails(seconds):
    """句尾剩几帧都要能正常收尾，不能整句报错。"""
    mp3 = make_mp3(seconds)
    decoder = _Mp3StreamDecoder()
    for i in range(0, len(mp3), 144):
        decoder.feed(mp3[i : i + 144])
    decoder.flush()
