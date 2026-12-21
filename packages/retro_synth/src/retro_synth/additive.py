"""加算合成音源。"""

import math
from collections.abc import Mapping
from typing import Any

import numpy as np

from retro_synth.steps import Samples, fast_sine

# 出力できる周波数の上限の手前で、倍音を滑らかに消し始める位置
_FADE_START = 0.45
# 一度に計算する標本の数。中間の配列が CPU のキャッシュに収まる大きさにする
_BLOCK = 8192


def render_additive(
    tone: Mapping[str, Any],
    frequency: Samples,
    overrides: Mapping[str, Samples],
    sample_rate: int,
) -> Samples:
    count = len(frequency)
    phase = (np.cumsum(frequency) - frequency[0]) / sample_rate
    output = np.zeros(count)
    for start in range(0, count, _BLOCK):
        block = slice(start, min(start + _BLOCK, count))
        time = np.arange(block.start, block.stop) / sample_rate
        output[block] = _render_block(
            tone["harmonics"],
            phase[block],
            frequency[block] / sample_rate,
            overrides["brightness"][block],
            time,
        )
    return output / max(1.0, _peak(tone))


def _render_block(
    harmonics: list[dict[str, Any]],
    phase: Samples,
    step: Samples,
    brightness: Samples,
    time: Samples,
) -> Samples:
    output = np.zeros(len(phase))
    highest, lowest = step.max(), step.min()
    constant = brightness.min() == brightness.max()
    for number, harmonic in enumerate(harmonics, 1):
        ratio, decay = harmonic["ratio"], harmonic["decay"]
        if not harmonic["level"] or lowest * ratio >= 0.5:
            continue
        if decay is not None and time[0] >= decay:
            continue
        shape = brightness[0] if constant else brightness
        amplitude = harmonic["level"] * shape ** math.log2(number)
        if highest * ratio > _FADE_START:
            fade = (0.5 - step * ratio) / (0.5 - _FADE_START)
            amplitude = amplitude * np.clip(fade, 0, 1)
        if decay is not None:
            # 音量と同じく、0〜1の値を直線で下げ、その2乗を振幅とする
            amplitude = amplitude * np.maximum(1 - time / decay, 0) ** 2
        output += amplitude * fast_sine(phase * ratio)
    return output


def _peak(tone: Mapping[str, Any]) -> float:
    """音色の設定どおりに鳴らしたときの、最大の振幅を返す。"""
    harmonics = tone["harmonics"]
    levels = np.array([item["level"] for item in harmonics], dtype=np.float64)
    levels *= tone["brightness"] ** np.log2(np.arange(1, len(harmonics) + 1))
    ratios = np.array([item["ratio"] for item in harmonics], dtype=np.float64)
    if np.any(ratios % 1):
        # 整数でない周波数比では山の位置がずれていくため、すべてが重なる場合に備える
        return float(levels.sum())
    phase = np.arange(4096) / 4096
    return float(np.abs(levels @ np.sin(2 * np.pi * np.outer(ratios, phase))).max())
