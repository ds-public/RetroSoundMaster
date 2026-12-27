"""変化曲線の計算と、チャンネルの合成。"""

import math
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray
from retro_synth import release_time, render
from retro_synth.fields import MAXIMUM_PITCH, MINIMUM_PITCH, OVERRIDES

from retro_sound_master.effect.document import (
    TICKS,
    Settings,
    effect_duration,
    effect_volume,
    resolve_tones,
    segment_end,
    to_ticks,
)
from retro_sound_master.effect.pitch import to_frequency
from retro_sound_master.issues import Issue

type Samples = NDArray[np.float64]

SAMPLE_RATES = (22050, 44100, 48000)
_FADE_TIME = 0.002


@dataclass(frozen=True)
class Sound:
    """合成したサウンド。samples は音割れの処理をする前の値を持つ。"""

    samples: Samples
    sample_rate: int
    volume: float

    @property
    def peak(self) -> float:
        return float(np.abs(self.samples).max(initial=0.0))

    @property
    def clipping(self) -> bool:
        return self.peak > 1

    @property
    def safe_volume(self) -> float | None:
        """音割れしない全体音量を返す。音割れがない場合は None とする。"""
        return safe_volume(self.volume, self.peak) if self.clipping else None

    def warnings(self) -> list[Issue]:
        if not self.clipping:
            return []
        return [
            Issue(
                "clipping",
                f"音割れしています。全体の音量を{self.safe_volume:g}以下にすると収まります。",
                {"path": "volume", "value": self.volume, "allowed": {"max": self.safe_volume}},
            )
        ]

    def to_pcm16(self) -> NDArray[np.int16]:
        return np.rint(np.clip(self.samples, -1, 1) * 32767).astype("<i2")


def safe_volume(volume: float, peak: float) -> float:
    """最大振幅を1に収める音量を返す。"""
    # 振幅は音量の2乗に比例する。桁を揃えるときは切り捨てて、確実に収める
    return math.floor(volume / math.sqrt(peak) * TICKS) / TICKS


def synthesize(settings: Settings, sample_rate: int) -> Sound:
    """検証済みの設定からサウンドを合成する。"""
    channels = (samples for _, samples in _channels(settings, sample_rate))
    return mix(channels, settings, sample_rate)


def synthesize_channels(settings: Settings, sample_rate: int) -> dict[str, Samples]:
    """チャンネルごとの波形を返す。mix で足すと、synthesize と同じ音になる。"""
    return dict(_channels(settings, sample_rate))


def mix(channels: Iterable[Samples], settings: Settings, sample_rate: int) -> Sound:
    """同じ設定から作ったチャンネルの波形を足し合わせる。"""
    output = np.zeros(_count(settings, sample_rate))
    for samples in channels:
        output += samples
    return Sound(output, sample_rate, effect_volume(settings))


def _channels(settings: Settings, sample_rate: int) -> Iterator[tuple[str, Samples]]:
    count = _count(settings, sample_rate)
    tones = resolve_tones(settings)
    volume = effect_volume(settings)
    # サウンドの終わりで音が残っている場合も、雑音が出ないように止める
    fade = _fade_out(sample_rate)
    start = max(0, count - len(fade))
    for channel in settings["channels"]:
        samples = _render_channel(channel, tones, count, sample_rate)
        samples *= (volume * channel.get("volume", 1)) ** 2
        samples[start:] *= fade[len(fade) - (count - start) :]
        yield channel["id"], samples


def _count(settings: Settings, sample_rate: int) -> int:
    return _position(to_ticks(effect_duration(settings)), sample_rate)


def _render_channel(
    channel: dict[str, Any], tones: dict[str, Any], count: int, sample_rate: int
) -> Samples:
    output = np.zeros(count)
    segments = sorted(channel["segments"], key=lambda item: item["start"])
    starts = [_position(to_ticks(item["start"]), sample_rate) for item in segments]
    fade = _fade_out(sample_rate)
    previous_end = 0
    for index, (segment, start) in enumerate(zip(segments, starts)):
        if start >= count:
            break
        length = max(1, _position(segment_end(segment), sample_rate) - start)
        samples = _render_segment(segment, tones[segment["tone"]], length, sample_rate)
        if index + 1 < len(starts):
            samples = _stop(samples, starts[index + 1] - start, sample_rate)
        if previous_end > start:
            # 前の音を止める間は、重なって大きくならないように入れ替える
            head = samples[: len(fade)]
            head *= 1 - fade[: len(head)]
        previous_end = start + len(samples)
        samples = samples[: count - start]
        output[start : start + len(samples)] += samples
    return output


def _render_segment(
    segment: dict[str, Any], tone: dict[str, Any], length: int, sample_rate: int
) -> Samples:
    frequency = 2 ** _control(segment["pitch"], length, sample_rate, _to_octave)
    frequency = np.clip(frequency, MINIMUM_PITCH, MAXIMUM_PITCH)
    volume = _control(segment.get("volume", 1), length, sample_rate, float)
    overrides = {
        name: _control(segment[name], length, sample_rate, float)
        for name in OVERRIDES[tone["source"]]
        if name in segment
    }
    fade = _fade_out(sample_rate)
    if release_time(tone):
        samples = render(tone, frequency, volume, length, sample_rate, overrides)
        # DX7 風 FM では、余韻の終わりに音が残る場合がある
        tail = samples[-len(fade) :]
        tail *= fade[-len(tail) :]
        return samples
    # 余韻がない音は、区間の終了後に短く減衰させて止める
    extended = length + len(fade)
    samples = render(tone, frequency, volume, extended, sample_rate, overrides)
    return _stop(samples, length, sample_rate)


def _to_octave(pitch: float | str) -> float:
    """音階の上で直線に変化するよう、音程を対数で表す。"""
    return math.log2(to_frequency(pitch))


def _control(
    value: Any, count: int, sample_rate: int, convert: Callable[[Any], float]
) -> Samples:
    """一定の値または変化曲線を、標本ごとの値にする。"""
    if not isinstance(value, dict):
        return np.array([convert(value)])
    points = value["points"]
    times = np.array([point[0] for point in points], dtype=np.float64)
    values = np.array([convert(point[1]) for point in points])
    steps = np.array([point[2:] == ["step"] for point in points])
    time = np.arange(count) / sample_rate
    # 計算の誤差で、切り替わりが1標本遅れることを防ぐ
    time += 1e-9
    if "repeat" in value:
        time %= value["repeat"]
    index = np.searchsorted(times, time, side="right") - 1
    held = values[np.maximum(index, 0)]
    return np.where((index < 0) | steps[index], held, np.interp(time, times, values))


def _position(ticks: int, sample_rate: int) -> int:
    return round(ticks * sample_rate / TICKS)


def _fade_out(sample_rate: int) -> Samples:
    count = round(_FADE_TIME * sample_rate)
    return 1 - np.arange(1, count + 1) / count


def _stop(samples: Samples, position: int, sample_rate: int) -> Samples:
    """position から短く減衰させて止めた波形を返す。"""
    fade = _fade_out(sample_rate)
    stopped = samples[: position + len(fade)].copy()
    tail = stopped[position:]
    tail *= fade[: len(tail)]
    return stopped
