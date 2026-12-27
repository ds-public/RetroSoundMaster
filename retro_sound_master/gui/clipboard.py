"""発音区間、トーン、変化曲線のコピー。画面のライブラリには依存しない。

コピーした内容はメモリーだけに置き、ほかの音色へも貼り付けられる。
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import count
from typing import Any

from retro_sound_master.effect.document import (
    MAXIMUM_CHANNELS,
    MAXIMUM_DURATION,
    Settings,
    resolve_tone,
)
from retro_sound_master.effect.editing import stretch_curve


@dataclass(frozen=True)
class Row:
    """コピーした区間のうち、同じチャンネルにあったもの。"""

    index: int
    # 新しいチャンネルに貼り付けるときに引き継ぐ、チャンネルの設定
    channel: dict[str, Any]
    segments: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class SegmentClip:
    """コピーした区間と、それが使うトーン。"""

    rows: tuple[Row, ...]
    tones: dict[str, dict[str, Any]]

    @property
    def start(self) -> float:
        return min(item["start"] for row in self.rows for item in row.segments)


@dataclass(frozen=True)
class ToneClip:
    name: str
    tone: dict[str, Any]


@dataclass(frozen=True)
class CurveClip:
    """コピーした変化曲線。name は、音量や音程などの項目名。"""

    name: str
    value: dict[str, Any]
    length: float

    def fitted(self, length: float) -> dict[str, Any]:
        """区間の長さに合わせて伸縮する。繰り返す曲線は、周期を保つ。"""
        if "repeat" in self.value:
            return self.value
        return stretch_curve(self.value, length / self.length)


class Clipboard:
    """種類ごとに、最後にコピーしたものを持つ。設定は書き換えられないため、写さずに持つ。"""

    def __init__(self) -> None:
        self.segments: SegmentClip | None = None
        self.tone: ToneClip | None = None
        self.curve: CurveClip | None = None


def clip_segments(settings: Settings, selection: Sequence[str]) -> SegmentClip:
    rows = []
    for index, channel in enumerate(settings["channels"]):
        chosen = tuple(item for item in channel["segments"] if item["id"] in selection)
        if chosen:
            kept = {name: channel[name] for name in ("memo", "volume") if name in channel}
            rows.append(Row(index, kept, chosen))
    names = {item["tone"] for row in rows for item in row.segments}
    tones = {name: tone for name, tone in settings["tones"].items() if name in names}
    return SegmentClip(tuple(rows), tones)


def find_tone(settings: Settings, name: str, tone: dict[str, Any]) -> str | None:
    """同じ音のトーンがあれば、その ID を返す。同じ ID のものを優先し、表示名の違いは問わない。"""
    sound = resolve_tone(tone)
    names = [
        other
        for other, item in settings["tones"].items()
        if item["source"] == tone["source"] and resolve_tone(item) == sound
    ]
    return name if name in names else next(iter(names), None)


def paste_tone(settings: Settings, clip: ToneClip) -> tuple[str, list[dict[str, Any]]]:
    """貼り付けたトーンの ID と、足りない場合に加える操作を返す。"""
    names, steps = _place_tones(settings, {clip.name: clip.tone})
    return names[clip.name], steps


def paste_segments(
    settings: Settings, clip: SegmentClip, place: tuple[int, float] | None = None
) -> list[dict[str, Any]] | None:
    """区間を貼り付ける操作を返す。置ける場所がなければ None とする。

    place は、最初のチャンネルの位置と、最も早い区間の開始時刻。なければ元の時刻とし、
    同じ内容がすでにそこにあれば後ろに置く。
    """
    names, steps = _place_tones(settings, clip.tones)
    rows = [
        [
            {**{key: value for key, value in item.items() if key != "id"}, "tone": names[item["tone"]]}
            for item in row.segments
        ]
        for row in clip.rows
    ]
    channels = settings["channels"]
    wanted = [row.index for row in clip.rows]
    seconds = 0.0
    if place:
        seconds = place[1] - clip.start
        wanted = [index - wanted[0] + place[0] for index in wanted]
    if place or not _contains(settings, rows):
        targets = _free_channels(channels, _moved(rows, seconds), wanted)
    else:
        targets = None
    if targets is None:
        # チャンネルを増やしても重なる場合は、元のチャンネルの後ろの空きに置く
        targets = _own_channels(len(channels), wanted)
        seconds = _free_shift(channels, rows, targets, seconds)
    moved = _moved(rows, seconds)
    if max(_end(item) for row in moved for item in row) > MAXIMUM_DURATION:
        return None
    for row, content, target in zip(clip.rows, moved, targets):
        if target is None:
            steps.append({"op": "add_channel", "channel": {**row.channel, "segments": content}})
        else:
            name = channels[target]["id"]
            steps += [{"op": "add_segment", "channel": name, "segment": item} for item in content]
    return steps


def _place_tones(
    settings: Settings, tones: dict[str, dict[str, Any]]
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """貼り付け先でのトーン ID と、足りないトーンを加える操作を返す。"""
    used = set(settings["tones"])
    names, steps = {}, []
    for name, tone in tones.items():
        found = find_tone(settings, name, tone)
        if found is None:
            found = name
            if found in used:
                base = re.sub(r"_[0-9]+$", "", name) or name
                found = next(f"{base}_{n}" for n in count(2) if f"{base}_{n}" not in used)
            used.add(found)
            steps.append({"op": "add_tone", "name": found, "tone": tone})
        names[name] = found
    return names, steps


def _contains(settings: Settings, rows: list[list[dict[str, Any]]]) -> bool:
    """同じ内容の区間が、すべて同じ時刻にあるかを返す。"""
    existing = [
        {key: value for key, value in item.items() if key != "id"}
        for channel in settings["channels"]
        for item in channel["segments"]
    ]
    return all(item in existing for row in rows for item in row)


def _free_channels(
    channels: list[dict[str, Any]], rows: list[list[dict[str, Any]]], wanted: list[int]
) -> list[int | None] | None:
    """重ならずに置けるチャンネルの位置を返す。None の要素は、新しいチャンネルを表す。"""
    result: list[int | None] = []
    for row, first in zip(rows, wanted):
        # 元の位置に近いチャンネルから順に探す
        near = sorted(range(len(channels)), key=lambda index: (abs(index - first), index))
        free = (
            index
            for index in near
            if index not in result and not _overlap(channels[index]["segments"], row)
        )
        result.append(next(free, None))
    return result if len(channels) + result.count(None) <= MAXIMUM_CHANNELS else None


def _own_channels(number: int, wanted: list[int]) -> list[int | None]:
    """元と同じ位置のチャンネルを返す。足りない分は、空いた位置か新しいチャンネルにする。"""
    result: list[int | None] = [index if index < number else None for index in wanted]
    spare = [index for index in range(number) if index not in result]
    room = MAXIMUM_CHANNELS - number
    for position, target in enumerate(result):
        if target is None and room > 0:
            room -= 1
        elif target is None:
            result[position] = spare.pop(0)
    return result


def _free_shift(
    channels: list[dict[str, Any]],
    rows: list[list[dict[str, Any]]],
    targets: list[int | None],
    seconds: float,
) -> float:
    """どの区間とも重ならなくなるまで、まとめて後ろへずらす時間を返す。"""
    while True:
        late = [
            _end(other) - item["start"]
            for row, target in zip(_moved(rows, seconds), targets)
            if target is not None
            for item in row
            for other in channels[target]["segments"]
            if _overlap([other], [item])
        ]
        if not late:
            return seconds
        seconds = round(seconds + max(late), 4)


def _moved(rows: list[list[dict[str, Any]]], seconds: float) -> list[list[dict[str, Any]]]:
    return [[{**item, "start": round(item["start"] + seconds, 4)} for item in row] for row in rows]


def _overlap(first: Sequence[dict[str, Any]], second: Sequence[dict[str, Any]]) -> bool:
    return any(a["start"] < _end(b) and b["start"] < _end(a) for a in first for b in second)


def _end(segment: dict[str, Any]) -> float:
    return round(segment["start"] + segment["length"], 4)
