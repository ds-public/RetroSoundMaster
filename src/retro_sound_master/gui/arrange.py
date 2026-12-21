"""時間軸での区間の移動、伸縮、複製を、編集の操作に変える。

画面のライブラリには依存しない。
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from retro_sound_master.effect.document import MAXIMUM_DURATION, Settings

_SMALLEST = 0.0001


@dataclass(frozen=True)
class Placement:
    """区間の新しい位置。"""

    segment: str
    channel: str
    start: float
    length: float

    @property
    def end(self) -> float:
        return round(self.start + self.length, 4)


def placements(settings: Settings, selection: Iterable[str]) -> list[Placement]:
    """選んだ区間の、現在の位置を返す。"""
    names = set(selection)
    return [
        Placement(segment["id"], channel["id"], segment["start"], segment["length"])
        for channel in settings["channels"]
        for segment in channel["segments"]
        if segment["id"] in names
    ]


def move(
    settings: Settings, items: Sequence[Placement], seconds: float, rows: int
) -> list[Placement]:
    """まとめて動かす。先頭より前と、チャンネルの範囲外には出さない。"""
    names = [channel["id"] for channel in settings["channels"]]
    places = [names.index(item.channel) for item in items]
    rows = max(-min(places), min(rows, len(names) - 1 - max(places)))
    seconds = max(seconds, -min(item.start for item in items))
    return [
        Placement(item.segment, names[place + rows], round(item.start + seconds, 4), item.length)
        for item, place in zip(items, places)
    ]


def stretch_end(item: Placement, end: float) -> Placement:
    length = max(_SMALLEST, round(end - item.start, 4))
    return Placement(item.segment, item.channel, item.start, length)


def stretch_start(item: Placement, start: float) -> Placement:
    """終了の時刻を保ったまま、開始を動かす。"""
    start = round(min(max(0.0, start), item.end - _SMALLEST), 4)
    return Placement(item.segment, item.channel, start, round(item.end - start, 4))


def overlapping(settings: Settings, items: Sequence[Placement]) -> bool:
    """動かした後に、ほかの区間と重なるかを返す。"""
    moved = {item.segment for item in items}
    everything = [segment["id"] for channel in settings["channels"] for segment in channel["segments"]]
    others = placements(settings, [name for name in everything if name not in moved])
    return _overlaps(items, others)


def _overlaps(items: Sequence[Placement], others: Sequence[Placement]) -> bool:
    return any(
        item.channel == other.channel and item.start < other.end and other.start < item.end
        for item in items
        for other in others
    )


def snap(time: float, targets: Iterable[float], distance: float) -> float:
    """近くに区切りのよい時刻があれば、その時刻を返す。"""
    nearest = min(targets, key=lambda target: abs(target - time), default=time)
    return nearest if abs(nearest - time) <= distance else time


def edges(settings: Settings, excluded: Iterable[str]) -> list[float]:
    """ほかの区間の開始と終了の時刻を返す。"""
    names = set(excluded)
    result = {0.0}
    for channel in settings["channels"]:
        for segment in channel["segments"]:
            if segment["id"] not in names:
                result |= {segment["start"], round(segment["start"] + segment["length"], 4)}
    return sorted(result)


def operations(
    before: Sequence[Placement], after: Sequence[Placement], stretch: bool
) -> list[dict[str, Any]]:
    """位置の変更を、編集の操作にする。変わらない項目は含めない。"""
    result: list[dict[str, Any]] = []
    for old, new in zip(before, after):
        if old.channel != new.channel:
            result.append({"op": "move_segment", "id": new.segment, "channel": new.channel})
        if old.start != new.start:
            path = f"{new.segment}.start"
            result.append({"op": "set", "path": path, "value": _plain(new.start)})
        if old.length != new.length:
            length = _plain(new.length)
            result.append(
                {"op": "resize", "id": new.segment, "length": length, "stretch": stretch}
            )
    return result


def duplicate(settings: Settings, selection: Sequence[str]) -> list[dict[str, Any]] | None:
    """選んだ区間を、その後ろの空いた場所に複製する操作を返す。場所がなければ None とする。"""
    items = placements(settings, selection)
    everything = [segment["id"] for channel in settings["channels"] for segment in channel["segments"]]
    others = placements(settings, everything)
    seconds = round(max(item.end for item in items) - min(item.start for item in items), 4)
    while True:
        copies = move(settings, items, seconds, 0)
        if max(item.end for item in copies) > MAXIMUM_DURATION:
            return None
        if not _overlaps(copies, others):
            break
        # 重なる相手の終わりまで、まとめてずらす
        seconds = round(
            seconds
            + max(
                other.end - item.start
                for item in copies
                for other in others
                if item.channel == other.channel
                and item.start < other.end
                and other.start < item.end
            ),
            4,
        )
    segments = {
        segment["id"]: segment
        for channel in settings["channels"]
        for segment in channel["segments"]
    }
    result = []
    for item in copies:
        content = {name: value for name, value in segments[item.segment].items() if name != "id"}
        content["start"] = _plain(item.start)
        result.append({"op": "add_segment", "channel": item.channel, "segment": content})
    return result


def free_space(settings: Settings, channel: str, start: float | None, length: float) -> tuple[float, float]:
    """新しい区間を置ける開始時刻と長さを返す。start がなければ、最後の区間の後ろとする。"""
    items = next(item for item in settings["channels"] if item["id"] == channel)["segments"]
    if start is None:
        start = max((round(item["start"] + item["length"], 4) for item in items), default=0)
    following = [item["start"] for item in items if item["start"] >= start]
    room = min(following, default=MAXIMUM_DURATION) - start
    return _plain(start), _plain(round(min(length, room), 4))


def _plain(value: float) -> float:
    return int(value) if value == int(value) else value
