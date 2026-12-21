"""合成した音の特徴を数値にする。項目は documents/05-Commands.md に示す。"""

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from retro_sound_master.effect.pitch import frequency_to_note
from retro_sound_master.effect.synthesis import Samples, Sound

_SILENCE_DB = -60
_SILENCE_TIME = 0.01
_FRAME_TIME = 0.001

# 音高を調べる範囲の長さ（秒）。短い順に試すことで、変化の速い音にも対応する
_PITCH_WINDOWS = (0.015, 0.03, 0.06, 0.2)
# 範囲の中に必要な周期の数。最も長い範囲では、低い音のために少なくてよいとする
_PERIODS = 5
_PERIODS_LAST = 3
# 波形の繰り返しがどのくらい一致すれば、音高があるとみなすか
_CLARITY = 0.9
# 音程が速く変わる音のために仮定する、範囲の中での変化の大きさ（オクターブ）。
# 偶然の一致が増えるため、より高い一致度を求める
_BENDS = tuple(number / 5 for number in range(-7, 8) if number)
_CLARITY_BENT = 0.93
_CLARITY_COARSE = 0.7
_UPSAMPLING = 4


def analyze(sound: Sound, sections: int) -> dict[str, Any]:
    samples, rate = sound.samples, sound.sample_rate
    bounds = [round(len(samples) * index / sections) for index in range(sections + 1)]
    return {
        "duration": round(len(samples) / rate, 4),
        "peak_db": _decibel(sound.peak),
        "clipping": sound.clipping,
        "safe_volume": sound.safe_volume,
        "silences": _silences(samples, rate),
        "sections": [
            _section(samples, start, end, rate) for start, end in zip(bounds, bounds[1:])
        ],
    }


def _section(samples: Samples, start: int, end: int, rate: int) -> dict[str, Any]:
    part = samples[start:end]
    level = math.sqrt(np.mean(part**2)) if len(part) else 0.0
    result = {
        "time": round(start / rate, 4),
        "level_db": None,
        "pitch_hz": None,
        "pitch_note": None,
        "brightness_hz": None,
    }
    if not _is_audible(level):
        return result
    center = (start + end) // 2
    result["level_db"] = _decibel(level)
    result["brightness_hz"] = _brightness(samples, center, max(end - start, rate // 50), rate)
    pitch = estimate_pitch(samples, center, rate)
    if pitch:
        result["pitch_hz"] = round(pitch, 1)
        result["pitch_note"] = frequency_to_note(pitch)
    return result


def _decibel(amplitude: float) -> float | None:
    if not _is_audible(amplitude):
        return None
    return round(20 * math.log10(amplitude), 1)


def _is_audible(amplitude: float) -> bool:
    return amplitude >= 10 ** (_SILENCE_DB / 20)


def _silences(samples: Samples, rate: int) -> list[dict[str, float]]:
    """小さい音が続く部分の、開始と終了の時刻を返す。"""
    frame = round(_FRAME_TIME * rate)
    starts = np.arange(0, len(samples), frame)
    sizes = np.diff(np.append(starts, len(samples)))
    levels = np.sqrt(np.add.reduceat(samples**2, starts) / sizes)
    quiet = levels < 10 ** (_SILENCE_DB / 20)
    edges = np.flatnonzero(np.diff(np.concatenate([[False], quiet, [False]])))
    result = []
    for first, last in zip(edges[::2], edges[1::2]):
        start, end = first * frame / rate, min(last * frame, len(samples)) / rate
        if end - start >= _SILENCE_TIME:
            result.append({"start": round(start, 4), "end": round(end, 4)})
    return result


def _window(samples: Samples, center: int, size: int) -> tuple[Samples, int]:
    """center を中心とする範囲と、その開始位置を返す。端では、はみ出さない位置へずらす。"""
    start = max(0, min(center - size // 2, len(samples) - size))
    return samples[start : start + size], start


def _brightness(samples: Samples, center: int, size: int, rate: int) -> int | None:
    part, _ = _window(samples, center, size)
    spectrum = np.abs(np.fft.rfft(part * np.hanning(len(part))))
    total = spectrum.sum()
    if not total:
        return None
    return round(float(spectrum @ np.fft.rfftfreq(len(part), 1 / rate) / total))


def estimate_pitch(samples: Samples, center: int, rate: int) -> float | None:
    """center 付近の音高を返す。判定できない場合は None とする。"""
    bent = None
    for time in _PITCH_WINDOWS:
        part, start = _window(samples, center, round(time * rate))
        if time == _PITCH_WINDOWS[-1]:
            found = _find_period(part, _PERIODS_LAST)
            return bent or (rate / found[0] if found else None)
        # 低い音の平らな部分だけを見て、小さな揺れを音高と取り違えることを防ぐ
        around, _ = _window(samples, center, 4 * len(part))
        if np.var(part) < np.var(around) / 20:
            continue
        found = _find_period(part, _PERIODS)
        if found:
            return rate / found[0]
        if not bent:
            bent = _find_bent_pitch(part, center - start, rate)
    return None


def _find_bent_pitch(part: Samples, center: int, rate: int) -> float | None:
    """音程が一定の速さで変わると仮定し、変化を打ち消した波形から音高を求める。"""
    position = np.arange(len(part)) / len(part) - 0.5
    best = None
    for bend in _BENDS:
        # 新しい時間の上で周期が一定になるように、時間を伸縮させる
        warped = (2 ** (bend * position) - 1) / (bend * math.log(2))
        even = np.arange(math.ceil(warped[0] * len(part)), warped[-1] * len(part)) / len(part)
        found = _find_period(np.interp(even, warped, part), _PERIODS, _CLARITY_COARSE)
        if found and found[1] >= _CLARITY_BENT and (best is None or found[1] > best[1]):
            best = (rate / found[0] * 2 ** (bend * (center / len(part) - 0.5)), found[1])
    return best[0] if best else None


def _find_period(
    part: Samples, periods: int, expected: float = 0.0
) -> tuple[float, float] | None:
    """波形を自分自身とずらして重ね、最もよく一致する最短の周期と一致度を返す。

    expected を指定すると、粗く調べた一致度がそれより低い場合に計算を打ち切る。
    """
    count = len(part)
    part = part - part.mean()
    energy = np.concatenate([[0.0], np.cumsum(part**2)])
    if count < 16 or not energy[-1]:
        return None
    size = 2 ** math.ceil(math.log2(1.5 * count))
    power = np.abs(np.fft.rfft(part, size)) ** 2
    if expected:
        match, peaks = _match(power, energy, count, 1, periods)
        if not len(peaks) or match[peaks].max() < expected:
            return None
    # 高い音でも周期を細かく求められるよう、一致度を標本点の間まで補う
    match, peaks = _match(power, energy, count, _UPSAMPLING, periods)
    if not len(peaks) or match[peaks].max() < _CLARITY:
        return None
    first = peaks[match[peaks] >= 0.95 * match[peaks].max()][0]
    period = _refine(match, first)
    # 何周期も離れた一致を使うと、周期の誤差が小さくなる
    for multiple in range(2, periods):
        center = round(period * multiple * _UPSAMPLING)
        reach = max(2, round(period * _UPSAMPLING / 8))
        near = match[center - reach : center + reach + 1]
        if len(near) < 2 * reach + 1 or near.max() < _CLARITY:
            break
        period = _refine(match, center - reach + int(near.argmax())) / multiple
    return period, float(match[first])


def _match(
    power: Samples, energy: Samples, count: int, upsampling: int, periods: int
) -> tuple[Samples, NDArray[np.int64]]:
    """ずらした量ごとの一致度（-1〜1）と、周期の候補になる山の位置を返す。"""
    size = 2 * (len(power) - 1)
    correlation = np.fft.irfft(power, size * upsampling) * upsampling
    lags = np.arange(count // 2 * upsampling) / upsampling
    positions = np.arange(count + 1)
    overlap = np.interp(count - lags, positions, energy) + (
        energy[-1] - np.interp(lags, positions, energy)
    )
    match = 2 * correlation[: len(lags)] / np.maximum(overlap, 1e-30)
    negative = np.flatnonzero(match < 0)
    if not len(negative):
        return match, negative
    middle = match[1:-1]
    peaks = np.flatnonzero((middle > match[:-2]) & (middle >= match[2:])) + 1
    return match, peaks[(peaks > negative[0]) & (lags[peaks] <= count / periods)]


def _refine(match: Samples, index: int) -> float:
    """放物線を当てはめて、山の頂上の位置を標本単位で返す。"""
    if not 0 < index < len(match) - 1:
        return index / _UPSAMPLING
    left, middle, right = match[index - 1 : index + 2]
    curvature = left - 2 * middle + right
    offset = (left - right) / (2 * curvature) if curvature else 0.0
    return (index + offset) / _UPSAMPLING
