"""PSG・SSG の矩形波とノイズ。"""

from collections.abc import Mapping
from typing import Any

import numpy as np

from retro_synth.steps import Samples, render_steps

_SHORT_NOISE_LENGTH = 93


def _cycle_times(frequency: Samples, sample_rate: int) -> tuple[Samples, Samples]:
    """各標本点での通算の周期数と、標本点の番号を返す。"""
    cycles = np.concatenate([[0.0], np.cumsum(frequency) / sample_rate])
    return cycles, np.arange(len(cycles), dtype=np.float64)


def _square(frequency: Samples, duty: Samples, sample_rate: int) -> Samples:
    cycles, positions = _cycle_times(frequency, sample_rate)
    starts = np.arange(np.floor(cycles[-1]) + 1)
    rise = np.interp(starts, cycles, positions)
    # 幅は1周期の始まりごとに読み取る
    width = duty[np.minimum(rise.astype(np.int64), len(duty) - 1)] / 100
    fall = np.interp(starts + width, cycles, positions, right=np.inf)
    # 平均が0になり、大きいほうの振幅が1になる高さにする
    scale = np.maximum(width, 1 - width)
    high, low = (1 - width) / scale, -width / scale
    times = np.stack([rise, fall], axis=1).ravel()[1:]
    levels = np.stack([high, low], axis=1).ravel()[1:]
    return render_steps(times, levels, float(high[0]), len(frequency))


def _noise(rate: Samples, kind: str, seed: int, sample_rate: int) -> Samples:
    updates, positions = _cycle_times(rate, sample_rate)
    count = int(updates[-1]) + 1
    # RandomState の乱数列は、NumPy の版が変わっても同じになることが保証されている
    random = np.random.RandomState(seed)
    if kind == "short":
        pattern = random.permutation(np.arange(_SHORT_NOISE_LENGTH) % 2)
        bits = np.resize(pattern, count)
    else:
        packed = np.frombuffer(random.bytes(count // 8 + 1), dtype=np.uint8)
        bits = np.unpackbits(packed)[:count]
    levels = bits * 2.0 - 1.0
    times = np.interp(np.arange(1, count), updates, positions)
    return render_steps(times, levels[1:], float(levels[0]), len(rate))


def render_psg(
    tone: Mapping[str, Any],
    frequency: Samples,
    overrides: Mapping[str, Samples],
    sample_rate: int,
) -> Samples:
    square_level = tone["square_volume"] ** 2
    noise_level = tone["noise_volume"] ** 2
    output = np.zeros(len(frequency))
    if square_level:
        output += square_level * _square(frequency, overrides["duty"], sample_rate)
    if noise_level:
        output += noise_level * _noise(
            overrides["noise_rate"], tone["noise_type"], tone["noise_seed"], sample_rate
        )
    return output / max(1.0, square_level + noise_level)
