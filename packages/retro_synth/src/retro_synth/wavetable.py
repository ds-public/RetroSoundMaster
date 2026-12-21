"""波形メモリ音源。"""

import math
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

import numpy as np

from retro_synth.steps import Samples

_TABLE_SIZE = 16384
# 音程に応じて使い分ける表の細かさ。1オクターブあたりの数とする
_TABLES_PER_OCTAVE = 6


def render_wavetable(tone: Mapping[str, Any], frequency: Samples, sample_rate: int) -> Samples:
    """折り返しノイズを防ぐため、音程に応じて含める倍音の数を減らした表を読む。"""
    wave = tuple(tone["wave"])
    phase = (np.cumsum(frequency) - frequency[0]) / sample_rate % 1.0 * _TABLE_SIZE
    index = phase.astype(np.int64)
    fraction = phase - index

    # 使える倍音の数を対数で表し、それ以下で最も近い2つの表を混ぜる
    limit = np.log2(sample_rate / 2 / frequency) * _TABLES_PER_OCTAVE
    number = np.floor(limit).astype(np.int64)
    weight = limit - number
    output = np.zeros(len(frequency))
    for current in range(int(number.min()) - 1, int(number.max()) + 1):
        upper, lower = number == current, number - 1 == current
        used = upper | lower
        if not used.any():
            continue
        table = _limited_table(wave, current)
        position, share = index[used], np.where(upper[used], weight[used], 1 - weight[used])
        value = table[position] * (1 - fraction[used]) + table[position + 1] * fraction[used]
        output[used] += value * share
    return output


@lru_cache(maxsize=256)
def _limited_table(wave: tuple[int, ...], number: int) -> Samples:
    """倍音の数を制限した1周期分の表を返す。補間のため、先頭の値を末尾に加える。"""
    values = np.repeat(np.array(wave, dtype=np.float64), _TABLE_SIZE // len(wave))
    # 上下の偏りを取り除き、最大の振幅が1を超えないようにする
    values = (values - values.mean()) / 128
    values /= max(1.0, np.abs(values).max())
    spectrum = np.fft.rfft(values)
    spectrum[math.floor(2 ** (number / _TABLES_PER_OCTAVE)) + 1 :] = 0
    table = np.fft.irfft(spectrum, _TABLE_SIZE)
    table = np.append(table, table[0])
    table.flags.writeable = False
    return table
