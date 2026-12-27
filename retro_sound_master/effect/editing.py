"""設定の一部だけを変える操作。一覧は documents/05-Commands.md に示す。

操作はすべて複製に対して行い、適用し終えた状態を検証する。
"""

import difflib
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from retro_synth.fields import OVERRIDES, SOURCES, Items

from retro_sound_master.effect.document import TICKS, Settings, validate
from retro_sound_master.effect.templates import TEMPLATES, template_values
from retro_sound_master.effect.view import find
from retro_sound_master.issues import Issue, SettingsError

_REQUIRED = object()


@dataclass(frozen=True)
class Operation:
    """操作の説明と、指定できる項目（項目名と説明、種類、省略時の値）。"""

    label: str
    parameters: dict[str, "Parameter"]
    apply: Callable[..., None]


@dataclass(frozen=True)
class Parameter:
    label: str
    types: type | tuple[type, ...] = str
    default: Any = field(default=_REQUIRED)

    @property
    def required(self) -> bool:
        return self.default is _REQUIRED


def apply_operations(settings: Settings, document: Any) -> Settings:
    """操作ファイルの内容を順に適用し、検証した設定を返す。"""
    operations = _read_document(document)
    editor = _Editor(settings)
    for number, operation in enumerate(operations, 1):
        arguments = _read_operation(operation, f"operations.{number}")
        try:
            OPERATIONS[operation["op"]].apply(editor, **arguments)
        except SettingsError as error:
            # どの操作で失敗したかを示す
            for issue in error.issues:
                issue.details.setdefault("operation", number)
            raise
    return editor.finish()


def apply_values(settings: Settings, values: list[tuple[str, Any]]) -> Settings:
    """場所と値の組を順に設定し、検証した設定を返す。"""
    editor = _Editor(settings)
    for path, value in values:
        editor.set_value(path, value)
    return editor.finish()


def import_sample(
    settings: Settings, tone: str, sample: dict[str, Any], replace: bool
) -> Settings:
    """取り込んだサンプルをトーンに設定し、検証した設定を返す。"""
    editor = _Editor(settings)
    editor.import_sample(tone, sample, replace)
    return editor.finish()


def _error(code: str, message: str, **details: Any) -> SettingsError:
    return SettingsError([Issue(code, message, details)])


def _unknown_name(name: str, known: list[str], path: str) -> SettingsError:
    similar = difflib.get_close_matches(name, known, n=1)
    details = {"suggestion": similar[0]} if similar else {}
    message = f"「{name}」という項目はありません。"
    return _error("unknown_field", message, path=path, allowed=known, **details)


def _read_document(document: Any) -> list[Any]:
    if not isinstance(document, dict):
        message = "操作は {\"operations\": [ ... ]} の形で指定してください。"
        raise _error("invalid_type", message)
    for name in document:
        if name != "operations":
            raise _unknown_name(name, ["operations"], name)
    if "operations" not in document:
        message = "必須項目「operations」がありません。"
        raise _error("missing_field", message, path="operations")
    operations = document["operations"]
    if not isinstance(operations, list) or not operations:
        message = "operations には、1つ以上の操作を配列で指定してください。"
        raise _error("invalid_type", message, path="operations")
    return operations


def _read_operation(operation: Any, path: str) -> dict[str, Any]:
    """操作1つの項目を確かめ、関数に渡す引数にする。"""
    if not isinstance(operation, dict):
        raise _error("invalid_type", "操作はオブジェクトで指定してください。", path=path)
    if "op" not in operation:
        raise _error("missing_field", "必須項目「op」がありません。", path=f"{path}.op")
    kind = operation["op"]
    if not isinstance(kind, str) or kind not in OPERATIONS:
        raise _error(
            "out_of_range",
            "op は操作の一覧から選んでください。",
            path=f"{path}.op",
            value=kind,
            allowed=list(OPERATIONS),
        )
    parameters = OPERATIONS[kind].parameters
    for name in operation:
        if name != "op" and name not in parameters:
            raise _unknown_name(name, list(parameters), f"{path}.{name}")
    arguments = {}
    for name, parameter in parameters.items():
        place = f"{path}.{name}"
        if name not in operation:
            if parameter.required:
                raise _error("missing_field", f"必須項目「{name}」がありません。", path=place)
            arguments[name] = parameter.default
            continue
        value = operation[name]
        wrong_bool = isinstance(value, bool) and parameter.types not in (bool, object)
        if wrong_bool or not isinstance(value, parameter.types):
            message = f"{parameter.label}の値の種類が違います。"
            raise _error("invalid_type", message, path=place, value=value)
        arguments[name] = deepcopy(value)
    # Python の予約語と重なる項目名を避ける
    return {"source_name" if name == "from" else name: item for name, item in arguments.items()}


class _Editor:
    def __init__(self, settings: Settings) -> None:
        self._settings = deepcopy(settings)
        # 削除した識別子を別のものに使い回さないよう、使ったものを覚えておく
        self._used = {item["id"] for item in self._all()}

    def finish(self) -> Settings:
        return validate(self._settings)

    # 場所の検索

    def _all(self) -> list[dict[str, Any]]:
        channels = self._channels()
        return [*channels, *(segment for _, segment in self._segments())]

    def _channels(self) -> list[dict[str, Any]]:
        return _objects(self._settings["channels"])

    def _segments(self) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        """チャンネルと発音区間の組を返す。"""
        return [
            (channel, segment)
            for channel in self._channels()
            for segment in _objects(channel.get("segments"))
        ]

    def _channel(self, identifier: str) -> dict[str, Any]:
        for channel in self._channels():
            if channel.get("id") == identifier:
                return channel
        known = [channel.get("id") for channel in self._channels()]
        message = f"チャンネル「{identifier}」がありません。"
        raise _error("unknown_reference", message, value=identifier, allowed=known)

    def _segment(self, identifier: str) -> tuple[dict[str, Any], dict[str, Any]]:
        for channel, segment in self._segments():
            if segment.get("id") == identifier:
                return channel, segment
        known = [segment.get("id") for _, segment in self._segments()]
        message = f"発音区間「{identifier}」がありません。"
        raise _error("unknown_reference", message, value=identifier, allowed=known)

    def _tone(self, name: str) -> dict[str, Any]:
        tones = self._settings["tones"]
        if name not in tones:
            message = f"トーン「{name}」がありません。"
            raise _error("unknown_reference", message, value=name, allowed=list(tones))
        return tones[name]

    def _check_new_tone(self, name: str) -> None:
        if name in self._settings["tones"]:
            message = f"トーン「{name}」はすでにあります。"
            raise _error("duplicate_id", message, value=name)

    def _locate(self, path: str) -> tuple[Any, Any]:
        """場所が指す項目を持つオブジェクトと項目名（並びの場合は位置）を返す。"""
        names = path.split(".")
        target: Any = self._settings
        if names[0] == "tones" and len(names) >= 3:
            target = self._tone(names[1])
            names = names[2:]
        elif len(names) >= 2 and names[0] != "tones":
            for item in self._all():
                if item.get("id") == names[0]:
                    target = item
                    break
            else:
                message = f"識別子「{names[0]}」がありません。"
                known = ["tones", *(item.get("id") for item in self._all())]
                raise _error("unknown_reference", message, path=path, allowed=known)
            names = names[1:]
            if len(names) > 1:
                message = "変化曲線は、曲線全体を1つの値として指定してください。"
                raise _error("unknown_reference", message, path=path)
        elif names[0] == "tones":
            message = "トーンの追加や置き換えには、add_tone などの操作を使ってください。"
            raise _error("unknown_reference", message, path=path)
        source = target.get("source")
        for index, name in enumerate(names):
            field = SOURCES.get(source, {}).get(names[0]) if index == 1 else None
            if isinstance(target, list):
                name = self._position(target, name, field, path)
            elif not isinstance(target, dict):
                break
            if index == len(names) - 1:
                return target, name
            if isinstance(target, dict) and target.get(name) is None:
                # 書かれていない項目を、初期値と同じ内容で作る
                items = SOURCES.get(source, {}).get(name)
                listed = isinstance(items, Items)
                target[name] = [{} for _ in range(items.default_count)] if listed else {}
            target = target[name]
        message = f"指定した場所に項目がありません: {path}"
        raise _error("unknown_reference", message, path=path)

    @staticmethod
    def _position(items: list[Any], name: str, field: Any, path: str) -> int:
        """1から数えた番号を位置にする。倍音は、足りない分を初期値で補う。"""
        number = int(name) if name.isdecimal() and len(name) < 4 else 0
        maximum = len(items)
        if isinstance(field, Items) and len(field.counts) > 8:
            maximum = field.counts[-1]
        if not 1 <= number <= maximum:
            message = f"番号は1〜{maximum}で指定してください: {path}"
            allowed = {"min": 1, "max": maximum}
            raise _error("unknown_reference", message, path=path, allowed=allowed)
        items.extend({} for _ in range(number - len(items)))
        return number - 1

    # 操作

    def set_value(self, path: str, value: Any) -> None:
        target, name = self._locate(path)
        if target is self._settings and name not in ("name", "memo", "duration", "volume"):
            known = ["name", "memo", "duration", "volume"]
            raise _unknown_name(name, known, path)
        if path.startswith("tones.") and path.count(".") == 2 and name == "source":
            self.change_source(path.split(".")[1], value)
        elif name == "length" and target in [segment for _, segment in self._segments()]:
            self.resize(target["id"], value, True)
        else:
            target[name] = value

    def unset(self, path: str) -> None:
        target, name = self._locate(path)
        if isinstance(target, list):
            target[name] = {}
            return
        if name not in target and name not in ("name", "memo"):
            # 書かれていない項目は何もしなくてよいが、誤った項目名は伝える
            find(self.finish(), path)
        target.pop(name, None)

    def resize(self, id: str, length: Any, stretch: bool) -> None:
        _, segment = self._segment(id)
        before = segment["length"]
        segment["length"] = length
        valid = isinstance(length, int | float) and not isinstance(length, bool)
        if not valid or not 0 < length <= 30 or not isinstance(before, int | float):
            # 誤った長さは、最後の検証で伝える
            return
        for name, value in segment.items():
            if isinstance(value, dict) and "points" in value and "repeat" not in value:
                segment[name] = (
                    stretch_curve(value, length / before) if stretch else _trim(value, length)
                )

    def add_channel(self, channel: dict[str, Any]) -> None:
        self._identify(channel, "c")
        for segment in _objects(channel.get("segments")):
            self._identify(segment, "s")
        self._settings["channels"].append(channel)

    def add_segment(self, channel: str, segment: dict[str, Any]) -> None:
        target = self._channel(channel)
        self._identify(segment, "s")
        target["segments"].append(segment)

    def _identify(self, item: dict[str, Any], prefix: str) -> None:
        if "id" not in item:
            number = 1
            while f"{prefix}{number}" in self._used:
                number += 1
            rest = dict(item)
            item.clear()
            item.update({"id": f"{prefix}{number}", **rest})
        if isinstance(item["id"], str):
            self._used.add(item["id"])

    def move_segment(self, id: str, channel: str) -> None:
        source, segment = self._segment(id)
        target = self._channel(channel)
        source["segments"] = [item for item in source["segments"] if item is not segment]
        target["segments"].append(segment)

    def remove(self, id: str) -> None:
        channels = self._settings["channels"]
        if any(channel.get("id") == id for channel in self._channels()):
            self._settings["channels"] = [item for item in channels if item.get("id") != id]
            return
        for channel, segment in self._segments():
            if segment.get("id") == id:
                channel["segments"] = [
                    item for item in channel["segments"] if item is not segment
                ]
                return
        message = f"識別子「{id}」がありません。"
        known = [item.get("id") for item in self._all()]
        raise _error("unknown_reference", message, value=id, allowed=known)

    def add_tone(self, name: str, tone: dict[str, Any]) -> None:
        self._check_new_tone(name)
        self._settings["tones"][name] = tone

    def copy_tone(self, source_name: str, to: str, segments: list[Any]) -> None:
        tone = deepcopy(self._tone(source_name))
        self._check_new_tone(to)
        self._settings["tones"][to] = tone
        for identifier in segments:
            self._segment(identifier)[1]["tone"] = to

    def rename_tone(self, source_name: str, to: str) -> None:
        self._tone(source_name)
        if to == source_name:
            return
        self._check_new_tone(to)
        tones = self._settings["tones"]
        self._settings["tones"] = {
            to if name == source_name else name: tone for name, tone in tones.items()
        }
        for segment in self._users(source_name):
            segment["tone"] = to

    def remove_tone(self, name: str) -> None:
        self._tone(name)
        users = [segment["id"] for segment in self._users(name)]
        if users:
            message = f"トーン「{name}」は使用中のため削除できません（{'、'.join(users)}）。"
            raise _error("tone_in_use", message, value=name, segments=users)
        del self._settings["tones"][name]

    def _users(self, tone: str) -> list[dict[str, Any]]:
        return [segment for _, segment in self._segments() if segment.get("tone") == tone]

    def change_source(self, tone: str, source: Any) -> None:
        current = self._tone(tone)
        if source == current["source"]:
            return
        if not isinstance(source, str) or source not in SOURCES:
            raise _error(
                "out_of_range",
                f"音源の種類は次から選んでください: {'、'.join(SOURCES)}",
                path=f"tones.{tone}.source",
                value=source,
                allowed=list(SOURCES),
            )
        if source == "pcm":
            raise _error(
                "missing_field",
                "PCM への切り替えにはサンプルが必要です。rsm import-sample に"
                " --replace-source を付けて、WAV の取り込みと同時に切り替えてください。",
                path=f"tones.{tone}.sample",
            )
        self._replace_source(tone, source, {})

    def _replace_source(self, tone: str, source: str, values: dict[str, Any]) -> None:
        current = self._tone(tone)
        # 両方の音源にある共通の項目だけを引き継ぐ。エンベロープなどの音源固有の
        # 設定は、新しい音源の初期値にする
        kept = {name: current[name] for name in _SHARED_FIELDS if name in current}
        self._settings["tones"][tone] = {"source": source, **kept, **values}
        unusable = {name for names in OVERRIDES.values() for name in names} - set(
            OVERRIDES[source]
        )
        for segment in self._users(tone):
            for name in unusable & set(segment):
                del segment[name]

    def apply_template(self, tone: str, template: str) -> None:
        current = self._tone(tone)
        source = current["source"]
        if source not in TEMPLATES:
            message = f"音源 {source} にはひな型がありません。"
            raise _error("not_available_for_source", message, value=template)
        names = TEMPLATES[source]
        if template not in names:
            message = f"ひな型は次から選んでください: {'、'.join(names)}"
            raise _error("out_of_range", message, value=template, allowed=list(names))
        current.update(template_values(current, template))

    def import_sample(self, tone: str, sample: dict[str, Any], replace: bool) -> None:
        tones = self._settings["tones"]
        if tone not in tones:
            tones[tone] = {"source": "pcm", "sample": sample}
        elif tones[tone]["source"] == "pcm":
            # 前のサンプルに合わせた範囲と音高は、新しいサンプルには使えない
            for name in ("start", "end", "loop", "root_pitch"):
                tones[tone].pop(name, None)
            tones[tone]["sample"] = sample
        elif replace:
            self._replace_source(tone, "pcm", {"sample": sample})
        else:
            source = tones[tone]["source"]
            message = (
                f"トーン「{tone}」の音源は {source} です。PCM に切り替える場合は"
                " --replace-source を指定してください。"
            )
            raise _error("not_available_for_source", message, value=tone)


_SHARED_FIELDS = ("volume", "vibrato", "tremolo", "name", "memo")


def _objects(value: Any) -> list[dict[str, Any]]:
    """追加されたばかりで検証していない値から、オブジェクトだけを取り出す。"""
    items = value if isinstance(value, list) else []
    return [item for item in items if isinstance(item, dict)]


def stretch_curve(curve: dict[str, Any], ratio: float) -> dict[str, Any]:
    """曲線の点の時刻を ratio 倍にする。"""
    points: list[Any] = []
    for time, *rest in curve["points"]:
        moved = round(time * ratio * TICKS) / TICKS
        if points and points[-1][0] >= moved:
            # 縮めて同じ時刻になった点は、後の点だけを残す
            points.pop()
        points.append([moved, *rest])
    return {**curve, "points": points}


def _trim(curve: dict[str, Any], length: float) -> Any:
    points = [point for point in curve["points"] if point[0] <= length]
    return {**curve, "points": points} if points else curve["points"][0][1]


def _operation(
    label: str, apply: Callable[..., None], **parameters: Parameter
) -> Operation:
    # 「from」は Python の予約語なので、呼び出し側では from_ と書く
    named = {name.rstrip("_"): item for name, item in parameters.items()}
    return Operation(label, named, apply)


_SEGMENT_ID = Parameter("発音区間の識別子")
_CHANNEL_ID = Parameter("チャンネルの識別子")
_TONE_NAME = Parameter("トーン ID")

OPERATIONS: dict[str, Operation] = {
    "set": _operation(
        "値を設定する",
        _Editor.set_value,
        path=Parameter("場所"),
        value=Parameter("値", object),
    ),
    "unset": _operation("指定を消して初期値に戻す", _Editor.unset, path=Parameter("場所")),
    "resize": _operation(
        "発音区間の長さを変える",
        _Editor.resize,
        id=_SEGMENT_ID,
        length=Parameter("長さ（秒）", (int, float)),
        stretch=Parameter("変化曲線も伸縮させるか", bool, True),
    ),
    "add_channel": _operation(
        "チャンネルを末尾に追加する",
        _Editor.add_channel,
        channel=Parameter("チャンネル", dict),
    ),
    "add_segment": _operation(
        "発音区間を追加する",
        _Editor.add_segment,
        channel=_CHANNEL_ID,
        segment=Parameter("発音区間", dict),
    ),
    "move_segment": _operation(
        "発音区間を別のチャンネルへ移す",
        _Editor.move_segment,
        id=_SEGMENT_ID,
        channel=_CHANNEL_ID,
    ),
    "remove": _operation(
        "チャンネルまたは発音区間を削除する",
        _Editor.remove,
        id=Parameter("チャンネルまたは発音区間の識別子"),
    ),
    "add_tone": _operation(
        "トーンを追加する", _Editor.add_tone, name=_TONE_NAME, tone=Parameter("トーン", dict)
    ),
    "copy_tone": _operation(
        "トーンを複製する",
        _Editor.copy_tone,
        from_=Parameter("元のトーン ID"),
        to=Parameter("新しいトーン ID"),
        segments=Parameter("複製したトーンに切り替える発音区間の識別子", list, ()),
    ),
    "rename_tone": _operation(
        "トーン ID を変え、参照も更新する。表示用の名前は、set で name を変える",
        _Editor.rename_tone,
        from_=Parameter("元のトーン ID"),
        to=Parameter("新しいトーン ID"),
    ),
    "remove_tone": _operation("使われていないトーンを削除する", _Editor.remove_tone, name=_TONE_NAME),
    "change_source": _operation(
        "トーンの音源を切り替える",
        _Editor.change_source,
        tone=_TONE_NAME,
        source=Parameter("音源の種類"),
    ),
    "apply_template": _operation(
        "ひな型を適用する",
        _Editor.apply_template,
        tone=_TONE_NAME,
        template=Parameter("ひな型の名前"),
    ),
}
