"""エンベロープと周期的な揺れ。"""

from collections.abc import Mapping
from typing import Any

import numpy as np

from retro_synth.steps import Samples


def envelope(
    settings: Mapping[str, float], held: int, count: int, sample_rate: int
) -> Samples:
    """held 標本で発音区間が終わる、count 標本ぶんのエンベロープを返す。"""
    attack, decay = settings["attack"], settings["decay"]
    sustain, release = settings["sustain"], settings["release"]
    # OPN 風 FM だけが持つ、持続中の減衰
    sustain_decay = settings.get("sustain_decay")

    def before_release(time: Samples) -> Samples:
        rising = time / attack if attack else np.ones_like(time)
        progress = (time - attack) / decay if decay else np.ones_like(time)
        falling = 1 - (1 - sustain) * np.clip(progress, 0, 1)
        if sustain_decay is not None:
            elapsed = np.maximum(time - attack - decay, 0)
            fade = elapsed / sustain_decay if sustain_decay else elapsed > 0
            falling = falling * np.clip(1 - fade, 0, 1)
        return np.where(time < attack, rising, falling)

    time = np.arange(count) / sample_rate
    result = before_release(time)
    if count > held:
        # 途中で区間が終わった場合も、その時点の値から下げ始める
        end = held / sample_rate
        last = before_release(np.array([end]))[0]
        progress = (time[held:] - end) / release if release else 1.0
        result[held:] = last * np.clip(1 - progress, 0, 1)
    return result


def stage_envelope(
    settings: Mapping[str, Any], held: int, count: int, sample_rate: int
) -> Samples:
    """DX7 風の4段階のエンベロープを返す。"""
    times, levels = settings["times"], settings["levels"]
    time = np.arange(count) / sample_rate

    def before_release(time: Samples) -> Samples:
        result = np.full(len(time), float(levels[2]))
        start, value = 0.0, levels[3]
        for length, target in zip(times[:3], levels[:3]):
            current = (time >= start) & (time < start + length)
            if length:
                result[current] = value + (target - value) * (time[current] - start) / length
            start, value = start + length, target
        return result

    result = before_release(time)
    if count > held:
        end = held / sample_rate
        last = before_release(np.array([end]))[0]
        progress = np.clip((time[held:] - end) / times[3], 0, 1) if times[3] else 1.0
        result[held:] = last + (levels[3] - last) * progress
    return result


def _phase(settings: Mapping[str, Any], count: int, sample_rate: int) -> Samples:
    elapsed = np.arange(count) / sample_rate - settings["delay"]
    return np.where(elapsed >= 0, elapsed * settings["rate"], np.nan)


def vibrato(settings: Mapping[str, Any], count: int, sample_rate: int) -> Samples:
    """周波数に掛ける倍率を返す。揺れは中心から上へ向かって始まる。"""
    if not settings["depth"]:
        return np.ones(count)
    phase = _phase(settings, count, sample_rate) % 1
    if settings["shape"] == "sine":
        wave = np.sin(2 * np.pi * phase)
    elif settings["shape"] == "triangle":
        wave = 1 - 4 * np.abs((phase + 0.25) % 1 - 0.5)
    else:
        wave = np.where(phase < 0.5, 1.0, -1.0)
    wave = np.where(np.isnan(phase), 0.0, wave)
    return 2 ** (settings["depth"] * wave / 12)


def tremolo(settings: Mapping[str, Any], count: int, sample_rate: int) -> Samples:
    """音量に掛ける倍率を返す。揺れは元の音量から下へ向かって始まる。"""
    if not settings["depth"]:
        return np.ones(count)
    phase = _phase(settings, count, sample_rate) % 1
    if settings["shape"] == "sine":
        drop = (1 - np.cos(2 * np.pi * phase)) / 2
    elif settings["shape"] == "triangle":
        drop = 1 - np.abs(2 * phase - 1)
    else:
        drop = np.where(phase < 0.5, 0.0, 1.0)
    return 1 - settings["depth"] * np.where(np.isnan(phase), 0.0, drop)
