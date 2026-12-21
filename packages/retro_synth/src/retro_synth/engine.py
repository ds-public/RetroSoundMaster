"""1つの音色から波形を作る入口。"""

from collections.abc import Mapping
from typing import Any

import numpy as np
from numpy.typing import ArrayLike

from retro_synth.additive import render_additive
from retro_synth.algorithms import find_algorithm
from retro_synth.fields import (
    FM_SOURCES,
    MAXIMUM_PITCH,
    MINIMUM_PITCH,
    OVERRIDES,
    SOURCES,
    Number,
    check_tone,
)
from retro_synth.fm import operator_release, render_fm
from retro_synth.modulation import envelope, tremolo, vibrato
from retro_synth.pcm import render_pcm
from retro_synth.psg import render_psg
from retro_synth.steps import Samples
from retro_synth.wavetable import render_wavetable


def release_time(tone: Mapping[str, Any]) -> float:
    """発音区間の終了後に鳴る余韻の秒数を返す。"""
    source = tone["source"]
    if source not in FM_SOURCES:
        return tone["envelope"]["release"]
    operators = tone["operators"]
    carriers = find_algorithm(source, len(operators), tone["algorithm"]).carriers
    return max(operator_release(source, operators[number - 1]) for number in carriers)


def render(
    tone: Mapping[str, Any],
    pitch: ArrayLike,
    volume: ArrayLike,
    length: int,
    sample_rate: int,
    overrides: Mapping[str, ArrayLike] | None = None,
) -> Samples:
    """余韻を含むモノラルの波形を返す。

    length は発音の開始から終了までの標本数で、余韻は含まない。pitch（Hz）、volume、
    overrides の値には、一定の値か、標本ごとの値の並びを指定する。並びが足りない
    部分と余韻の間は、最後の値を保つ。
    """
    check_tone(tone)
    if length < 1 or sample_rate < 1:
        raise ValueError("長さとサンプルレートは1以上で指定してください。")
    overrides = dict(overrides or {})
    source = tone["source"]
    unknown = set(overrides) - set(OVERRIDES[source])
    if unknown:
        raise ValueError(f"置き換えられない項目です: {sorted(unknown)}")

    count = length + round(release_time(tone) * sample_rate)
    frequency = _control(pitch, count, MINIMUM_PITCH, MAXIMUM_PITCH, "pitch")
    level = _control(volume, count, 0, 1, "volume")
    controls = {}
    for name in OVERRIDES[source]:
        field = SOURCES[source][name]
        assert isinstance(field, Number)
        value = overrides.get(name, tone[name])
        controls[name] = _control(value, count, field.minimum, field.maximum, name)

    frequency = np.clip(
        frequency * vibrato(tone["vibrato"], count, sample_rate),
        MINIMUM_PITCH,
        MAXIMUM_PITCH,
    )
    level = level * tone["volume"] * tremolo(tone["tremolo"], count, sample_rate)
    if source in FM_SOURCES:
        samples = render_fm(tone, frequency, controls, length, sample_rate)
    else:
        level *= envelope(tone["envelope"], length, count, sample_rate)
        if source == "psg":
            samples = render_psg(tone, frequency, controls, sample_rate)
        elif source == "wavetable":
            samples = render_wavetable(tone, frequency, sample_rate)
        elif source == "additive":
            samples = render_additive(tone, frequency, controls, sample_rate)
        else:
            samples = render_pcm(tone, frequency, sample_rate)
    # 音量の値の2乗を振幅とする
    return samples * level**2


def _control(
    value: ArrayLike, count: int, minimum: float, maximum: float, name: str
) -> Samples:
    values = np.atleast_1d(np.asarray(value, dtype=np.float64))[:count]
    if values.ndim != 1 or not len(values):
        raise ValueError(f"{name} は1つの値か1次元の並びで指定してください。")
    if not np.all((values >= minimum) & (values <= maximum)):
        raise ValueError(f"{name} が範囲外です。")
    return np.pad(values, (0, count - len(values)), mode="edge")
