"""変化曲線を、画面に描く折れ線にする。画面のライブラリには依存しない。"""

import math
from collections.abc import Callable
from typing import Any

from retro_sound_master.effect.pitch import to_frequency

type Line = list[tuple[float, float]]

# 繰り返しが細かすぎて線が塗りつぶされる場合は、先頭からこの回数までを描く
_MAXIMUM_CYCLES = 500


def to_octave(pitch: float | str) -> float:
    return math.log2(to_frequency(pitch))


def curve_line(value: Any, length: float, convert: Callable[[Any], float] = float) -> Line:
    """区間の開始を0とした、時刻と値の折れ線を返す。"""
    if not isinstance(value, dict):
        return [(0.0, convert(value)), (length, convert(value))]
    period = value.get("repeat", length)
    cycle = _cycle(value["points"], period, convert)
    line: Line = []
    start, count = 0.0, 0
    while start < length and count < _MAXIMUM_CYCLES:
        line += [(start + time, level) for time, level in cycle]
        count += 1
        start = period * count
    return _cut(line, length)


def _cycle(points: list[Any], period: float, convert: Callable[[Any], float]) -> Line:
    line: Line = [(0.0, convert(points[0][1]))]
    for point, following in zip(points, [*points[1:], None]):
        time, level = point[0], convert(point[1])
        line.append((time, level))
        if following and point[2:] == ["step"]:
            # 次の点の直前まで、同じ値を保つ
            line.append((following[0], level))
    line.append((max(period, line[-1][0]), line[-1][1]))
    return _cut(line, period)


def _cut(line: Line, end: float) -> Line:
    """end より後ろを切り落とす。"""
    result: Line = []
    for time, level in line:
        if time > end:
            previous, value = result[-1]
            ratio = (end - previous) / (time - previous)
            result.append((end, value + (level - value) * ratio))
            break
        result.append((time, level))
    return result
