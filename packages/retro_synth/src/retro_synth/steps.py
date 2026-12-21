"""階段状の波形を、折り返しノイズを抑えて作る。

矩形波やノイズを単純に標本化すると、高い成分が折り返して濁る。値が変わる時刻を
標本点より細かく求め、帯域を制限した段差に置き換えることで防ぐ。
"""

from functools import cache

import numpy as np
from numpy.typing import NDArray

type Samples = NDArray[np.float64]

# 段差1つを表す範囲（片側の標本数）と、標本点の間の分割数
_HALF = 32
_PHASES = 2048
# 一度に処理する段差の数。中間の配列が CPU のキャッシュに収まる大きさにする
_BLOCK = 1024
# 標本化周波数に対する遮断周波数の比と、窓の形。
# 上限の周波数を超える成分が約60デシベル小さくなるように選んだ
_CUTOFF = 0.4717
_WINDOW_SHAPE = 5.65


def fast_sine(cycles: Samples) -> NDArray[np.float32]:
    """周期の数で表した位相の正弦を返す。

    1周期の中に収めてから単精度で計算する。誤差は16ビットの音声より十分に小さい。
    """
    return np.sin((2 * np.pi * (cycles - np.floor(cycles))).astype(np.float32))


@cache
def _step_table() -> Samples:
    """帯域を制限した段差の、標本ごとの増分を返す。行は標本点からのずれを表す。"""
    x = np.arange(-_HALF * _PHASES, _HALF * _PHASES + 1) / _PHASES
    impulse = np.sinc(2 * _CUTOFF * x) * np.kaiser(len(x), _WINDOW_SHAPE)
    step = np.concatenate([[0.0], np.cumsum((impulse[1:] + impulse[:-1]) / 2)])
    step /= step[-1]
    taps = np.arange(-_HALF - 1, _HALF + 2)
    offsets = np.arange(_PHASES + 1)[:, None] / _PHASES
    table = np.diff(np.interp(taps - offsets, x, step), axis=1)
    table.flags.writeable = False
    return table


def render_steps(times: Samples, levels: Samples, initial: float, count: int) -> Samples:
    """times（標本単位、0以上）で値が levels に変わる波形を count 標本ぶん返す。"""
    increments = np.zeros(count + 2 * _HALF + 2)
    used = times < count + _HALF
    times, heights = times[used], np.diff(levels[used], prepend=initial)
    base = np.floor(times).astype(np.int64)
    row = np.rint((times - base) * _PHASES).astype(np.int64)
    table = _step_table()
    taps = np.arange(table.shape[1])
    for start in range(0, len(times), _BLOCK):
        block = slice(start, start + _BLOCK)
        first = base[start]
        index = (base[block] - first)[:, None] + taps
        weights = table[row[block]] * heights[block, None]
        sums = np.bincount(index.ravel(), weights=weights.ravel())
        target = increments[first : first + len(sums)]
        target += sums[: len(target)]
    return (initial + np.cumsum(increments))[_HALF : _HALF + count]
