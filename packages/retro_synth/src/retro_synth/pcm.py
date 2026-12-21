"""PCM 音源。"""

import math
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

import numpy as np

from retro_synth.sample import decode_sample
from retro_synth.steps import Samples

_REFERENCE_PITCH = 440.0
# 標本点の間を補うために、あらかじめ細かくしておく倍率
_UPSAMPLING = 4
# 速く再生するときに使い分ける、高い成分を除いた波形の細かさ（1オクターブあたり）
_FILTERS_PER_OCTAVE = 6
_MARGIN = 64
_FADE_TIME = 0.002


def render_pcm(tone: Mapping[str, Any], frequency: Samples, sample_rate: int) -> Samples:
    sample = tone["sample"]
    rate = sample["rate"]
    buffer, loop = _playback_buffer(tone)
    speed = frequency / _REFERENCE_PITCH * tone["a4_speed"] * rate / sample_rate
    position = np.cumsum(speed) - speed[0]
    end = len(buffer)
    finished = np.full(len(position), False)
    if loop:
        loop_start, loop_length = loop
        wrapped = loop_start + (position - loop_start) % loop_length
        position = np.where(position >= loop_start, wrapped, position)
    else:
        finished = position >= end
        position = np.minimum(position, end)

    # 元の高い成分が折り返さないよう、速さに応じて成分を除いた波形を読む
    number = np.ceil(np.log2(np.maximum(speed, 1.0)) * _FILTERS_PER_OCTAVE).astype(np.int64)
    output = np.zeros(len(position))
    key = buffer.tobytes()
    for current in np.unique(number):
        used = number == current
        output[used] = _interpolate(_filtered(key, int(current)), position[used])
    output[finished] = 0
    if finished.any():
        # 素材の終わりで値が残っていても、雑音が出ないように止める
        last = int(finished.argmax())
        fade = min(last, round(_FADE_TIME * sample_rate))
        output[last - fade : last] *= 1 - np.arange(1, fade + 1) / fade if fade else 1
    return output


def _playback_buffer(tone: Mapping[str, Any]) -> tuple[Samples, tuple[int, int] | None]:
    """再生する向きに並べた波形と、ループの開始位置と長さを返す。"""
    sample = tone["sample"]
    rate = sample["rate"]
    samples = decode_sample(sample["data"], sample["bits"])

    def index(time: float) -> int:
        return min(len(samples), round(time * rate))

    start = min(index(tone["start"]), len(samples) - 1)
    end = max(start + 1, index(tone["end"]))
    buffer = samples[start:end]
    if tone["reverse"]:
        buffer = buffer[::-1]
    if not tone["loop"]:
        return np.ascontiguousarray(buffer), None
    loop_start = min(index(tone["loop"]["start"]), end - 1) - start
    loop_end = max(loop_start + 1, index(tone["loop"]["end"]) - start)
    if tone["reverse"]:
        loop_start, loop_end = len(buffer) - loop_end, len(buffer) - loop_start
    # つなぎ目の前後でも滑らかに補間できるよう、ループを繰り返して並べておく。
    # 2周目以降を読むことで、つなぎ目の手前にも同じ波形がある状態にする
    part = buffer[loop_start:loop_end]
    repeats = math.ceil(_MARGIN / len(part)) + 1
    unrolled = np.concatenate([buffer[:loop_end], *[part] * (2 * repeats)])
    return unrolled, (loop_end, len(part) * repeats)


@lru_cache(maxsize=32)
def _filtered(key: bytes, number: int) -> Samples:
    """高い成分を除き、標本点の間を細かく補った波形を返す。"""
    samples = np.frombuffer(key, dtype=np.float64)
    # 計算が速くなる長さ（2のべき乗の5、6、7、8分の1倍）まで、末尾に無音を足す
    size = len(samples) + 2 * _MARGIN
    unit = 2 ** max(1, math.ceil(math.log2(size)) - 3)
    padded = np.zeros(math.ceil(size / unit) * unit)
    padded[_MARGIN : _MARGIN + len(samples)] = samples
    spectrum = np.fft.rfft(padded)
    limit = 2 ** (-number / _FILTERS_PER_OCTAVE)
    position = np.arange(len(spectrum)) / (len(spectrum) - 1) / limit
    if number:
        # 急に切ると余計な振動が生じるため、上限の手前から滑らかに下げる
        spectrum = spectrum * (1 - np.clip((position - 0.85) / 0.15, 0, 1))
    # 上限の周波数の成分は、細かくすると正負2つに分かれる
    spectrum[-1] /= 2
    fine = np.fft.irfft(spectrum, len(padded) * _UPSAMPLING) * _UPSAMPLING
    fine.flags.writeable = False
    return fine


def _interpolate(fine: Samples, position: Samples) -> Samples:
    """4点を通る3次曲線で、標本点の間の値を求める。"""
    place = (position + _MARGIN) * _UPSAMPLING
    index = place.astype(np.int64)
    t = place - index
    before, first, second, after = (fine[index + offset] for offset in (-1, 0, 1, 2))
    slope = (second - before) / 2
    a = 2 * before - 5 * first + 4 * second - after
    b = 3 * (first - second) + after - before
    return first + t * (slope + t / 2 * (a + t * b))
