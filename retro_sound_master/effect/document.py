"""音色の設定の検証。

検証に合格した設定は、書かれた項目だけを残し、数値の桁を揃えて識別子を補った
形で返す。省略した項目の初期値は、値を使う時点で補う。
"""

import difflib
import math
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Any

from retro_synth import release_time
from retro_synth.algorithms import algorithm_numbers
from retro_synth.fields import (
    FM_SOURCES,
    MAXIMUM_PITCH,
    MINIMUM_PITCH,
    OVERRIDES,
    SOURCES,
    Choice,
    Field,
    Flag,
    Group,
    Items,
    Number,
    Numbers,
    check_sample_range,
    with_defaults,
)
from retro_synth.sample import (
    MAXIMUM_SAMPLE_RATE,
    MAXIMUM_SAMPLE_TIME,
    MINIMUM_SAMPLE_RATE,
    SAMPLE_BITS,
    decode_sample,
    sample_duration,
)

from retro_sound_master.effect.pitch import note_to_frequency, to_frequency
from retro_sound_master.issues import Issue, SettingsError

FORMAT = "retro_sound_master"
VERSION = 2
MAXIMUM_DURATION = 30
MAXIMUM_CHANNELS = 8
MAXIMUM_SEGMENTS = 256
MAXIMUM_POINTS = 256
# 1秒を表す最小単位の数。時刻と値はすべて小数4桁で扱う
TICKS = 10000

_SMALLEST = 1 / TICKS
EFFECT_VOLUME = Number(0, 1, 0.7, "音色全体の音量")
VOLUME = Number(0, 1, 1, "音量")
PITCH = Number(MINIMUM_PITCH, MAXIMUM_PITCH, 440, "音程")
TIME = Number(0, MAXIMUM_DURATION, 0, "時刻")
LENGTH = Number(_SMALLEST, MAXIMUM_DURATION, 1, "長さ")
_EFFECT_FIELDS = ("format", "version", "name", "memo", "duration", "volume", "tones", "channels")
_CHANNEL_FIELDS = ("id", "memo", "volume", "segments")
_SEGMENT_FIELDS = ("id", "memo", "start", "length", "tone", "pitch", "volume")
# 表示用の名前の長さの上限
MAXIMUM_NAME = 200
_IDENTIFIER = re.compile(r"[a-z0-9_]+")

# 合成エンジンは RetroMusicMaster と共通で、トーンを「音色」と呼ぶ。項目名だけを、こちらの呼び名に揃える
_TONE_VOLUME = Number(0, 1, 1, "トーンの音量")
# 編集ファイルでは、再生速度の倍率の代わりに元の音高（root_pitch）を書く
TONE_FIELDS: dict[str, dict[str, Field]] = {
    source: {name: field for name, field in fields.items() if name != "a4_speed"}
    | {"volume": _TONE_VOLUME}
    for source, fields in SOURCES.items()
}

type Settings = dict[str, Any]
type Check = Callable[[Any, str], Any]


def new_settings() -> Settings:
    """何も鳴らない、新しい音色の設定を返す。"""
    return {
        "format": FORMAT,
        "version": VERSION,
        "tones": {"tone1": {"source": "psg"}},
        "channels": [{"id": "c1", "segments": []}],
    }


def validate(value: Any) -> Settings:
    """設定を検証する。誤りがあれば、見つかったものをまとめて SettingsError にする。"""
    checker = _Checker()
    settings = checker.effect(value)
    if checker.issues:
        raise SettingsError(checker.issues)
    return settings


def effect_volume(settings: Settings) -> float:
    return settings.get("volume", EFFECT_VOLUME.default)


def resolve_tones(settings: Settings) -> dict[str, dict[str, Any]]:
    """合成エンジンに渡す、すべての値が揃ったトーンを返す。"""
    return {name: resolve_tone(tone) for name, tone in settings["tones"].items()}


def resolve_tone(tone: Mapping[str, Any]) -> dict[str, Any]:
    if tone["source"] != "pcm":
        return with_defaults(tone)
    root = tone.get("root_pitch")
    speed = 1 if root is None else round(440 / to_frequency(root), 8)
    return with_defaults({**tone, "a4_speed": speed})


def tone_label(settings: Settings, identifier: str) -> str:
    """トーンの表示用の名前を返す。付けていなければ ID を返す。"""
    return settings["tones"][identifier].get("name") or identifier


def to_ticks(seconds: float) -> int:
    return round(seconds * TICKS)


def segment_end(segment: Mapping[str, Any]) -> int:
    """区間の終了時刻を最小単位で返す。"""
    return to_ticks(segment["start"]) + to_ticks(segment["length"])


def effect_duration(settings: Settings) -> float:
    """音色の長さを秒で返す。"""
    if "duration" in settings:
        return settings["duration"]
    tones = resolve_tones(settings)
    ends = [0]
    for channel in settings["channels"]:
        if channel["segments"]:
            # 途中の区間の余韻は次の区間の開始で止まるため、最後の区間だけを調べる
            last = max(channel["segments"], key=lambda item: item["start"])
            release = release_time(tones[last["tone"]])
            ends.append(segment_end(last) + to_ticks(release))
    return max(ends) / TICKS


def _normalize(value: float) -> int | float:
    rounded = round(value, 4)
    return int(rounded) if rounded == int(rounded) else rounded


def _join(path: str, name: object) -> str:
    return f"{path}.{name}" if path else str(name)


def _has_control_character(text: str) -> bool:
    return any(ord(c) < 32 or 127 <= ord(c) < 160 for c in text)


class _Checker:
    """誤りを集めながら設定を調べる。値に誤りがある場合、各メソッドは None を返す。"""

    def __init__(self) -> None:
        self.issues: list[Issue] = []

    def _add(self, code: str, path: str, message: str, **details: Any) -> None:
        self.issues.append(Issue(code, message, {"path": path, **details}))

    # 基本の値

    def _number(self, value: Any, field: Number, path: str) -> int | float | None:
        kind = "整数" if field.integer else "数値"
        wrong_type = f"{field.label}は{kind}で指定してください。"
        if isinstance(value, bool) or not isinstance(value, int | float):
            self._add("invalid_type", path, wrong_type, value=value)
            return None
        if not field.minimum <= value <= field.maximum:
            self._add(
                "out_of_range",
                path,
                f"{field.label}は{field.minimum:g}〜{field.maximum:g}で指定してください。",
                # 無限大は JSON で表せないため、文字列にして返す
                value=str(value) if value in (math.inf, -math.inf) else value,
                allowed={"min": field.minimum, "max": field.maximum},
            )
            return None
        if field.integer and value != int(value):
            self._add("invalid_type", path, wrong_type, value=value)
            return None
        return _normalize(value)

    def _choice(self, value: Any, values: Collection[str], label: str, path: str) -> Any:
        if not isinstance(value, str):
            self._add("invalid_type", path, f"{label}は文字列で指定してください。", value=value)
            return None
        if value not in values:
            self._add(
                "out_of_range",
                path,
                f"{label}は次から選んでください: {'、'.join(values)}",
                value=value,
                allowed=list(values),
            )
            return None
        return value

    def _object(self, value: Any, label: str, path: str) -> dict[str, Any] | None:
        if not isinstance(value, dict):
            self._add("invalid_type", path, f"{label}はオブジェクトで指定してください。")
            return None
        return value

    def _list(
        self, value: Any, minimum: int, maximum: int, label: str, path: str
    ) -> list[Any] | None:
        if not isinstance(value, list):
            self._add("invalid_type", path, f"{label}は配列で指定してください。")
            return None
        if not minimum <= len(value) <= maximum:
            self._add(
                "out_of_range",
                path,
                f"{label}は{minimum}〜{maximum}個で指定してください。",
                value=len(value),
                allowed={"min": minimum, "max": maximum},
            )
            return None
        return value

    def _memo(self, value: Any, path: str) -> str | None:
        if not isinstance(value, str):
            self._add("invalid_type", path, "メモは文字列で指定してください。", value=value)
            return None
        return value

    def _display_name(self, value: Any, path: str) -> str | None:
        if not isinstance(value, str):
            self._add("invalid_type", path, "名前は文字列で指定してください。", value=value)
            return None
        if not value.strip() or len(value) > MAXIMUM_NAME or _has_control_character(value):
            self._add(
                "out_of_range",
                path,
                f"名前は、改行などを含まない1〜{MAXIMUM_NAME}文字にしてください。",
                value=value[:100],
            )
            return None
        return value

    def _required(self, value: Mapping[str, Any], names: Iterable[str], path: str) -> None:
        for name in names:
            if name not in value:
                self._add("missing_field", _join(path, name), f"必須項目「{name}」がありません。")

    def _unknown(
        self,
        value: Mapping[str, Any],
        known: Collection[str],
        path: str,
        unavailable: Collection[str] = (),
        source: str | None = None,
    ) -> None:
        """知らない項目を報告する。unavailable は、別の音源でだけ使える項目とする。"""
        for name in value:
            if name in known:
                continue
            if name in unavailable:
                # 参照するトーンに誤りがあって音源が分からない場合は、そちらだけを報告する
                if source:
                    self._add(
                        "not_available_for_source",
                        _join(path, name),
                        f"「{name}」は音源 {source} では使えません。",
                    )
                continue
            message = f"「{name}」という項目はありません。"
            details = {}
            similar = difflib.get_close_matches(name, known, n=1)
            if similar:
                message += f"「{similar[0]}」の誤りではありませんか。"
                details["suggestion"] = similar[0]
            self._add("unknown_field", _join(path, name), message, **details)

    def _fields(
        self, value: Mapping[str, Any], checks: Mapping[str, Check], path: str
    ) -> dict[str, Any]:
        """書かれた項目を、書かれた順に調べる。"""
        return {
            name: checks[name](item, _join(path, name))
            for name, item in value.items()
            if name in checks
        }

    @staticmethod
    def _keep(value: Any, path: str) -> Any:
        """別の場所で調べる項目を、そのまま残す。"""
        return value

    # 音色全体

    def effect(self, value: Any) -> Settings:
        source = self._object(value, "音色の設定", "")
        if source is None or not self._header(source):
            return {}
        self._required(source, ("tones", "channels"), "")
        self._unknown(source, _EFFECT_FIELDS, "")
        tones = source.get("tones")
        tones = tones if isinstance(tones, dict) else {}
        result = self._fields(
            source,
            {
                "format": self._keep,
                # 以前の版は、項目が少ないだけなので、今の版として扱う
                "version": lambda item, path: VERSION,
                "name": self._display_name,
                "memo": self._memo,
                "duration": lambda item, path: self._number(item, LENGTH, path),
                "volume": self._volume,
                "tones": self._tones,
                "channels": lambda item, path: self._channels(item, path, tones),
            },
            "",
        )
        if not self.issues and effect_duration(result) > MAXIMUM_DURATION:
            self._add(
                "out_of_range",
                "duration",
                f"余韻を含む長さが{MAXIMUM_DURATION}秒を超えています。音を短くするか、"
                "duration で長さを指定してください。",
                value=effect_duration(result),
                allowed={"max": MAXIMUM_DURATION},
            )
        return result

    def _header(self, source: Mapping[str, Any]) -> bool:
        """この版で読める形式かを調べる。読めない場合、残りの項目は調べない。"""
        self._required(source, ("format", "version"), "")
        if "format" in source:
            self._choice(source["format"], (FORMAT,), "形式の名前", "format")
        version = source.get("version")
        if isinstance(version, int) and version > VERSION:
            self._add(
                "unsupported_version",
                "version",
                f"新しい版のファイルです。このツールは版{VERSION}まで対応しています。",
                value=version,
                allowed={"max": VERSION},
            )
        elif "version" in source:
            field = Number(1, VERSION, 1, "形式の版", integer=True)
            self._number(version, field, "version")
        return not self.issues

    # トーン

    def _tones(self, value: Any, path: str) -> dict[str, Any]:
        tones = self._object(value, "トーンの一覧", path) or {}
        for name in tones:
            if not name or "." in name or _has_control_character(name):
                self._add(
                    "out_of_range",
                    path,
                    "トーン ID は1文字以上とし、「.」と制御文字は使えません。",
                    value=name,
                )
        return {name: self._tone(tone, _join(path, name)) for name, tone in tones.items()}

    def _tone(self, value: Any, path: str) -> dict[str, Any] | None:
        tone = self._object(value, "トーン", path)
        if tone is None:
            return None
        self._required(tone, ("source",), path)
        if "source" not in tone:
            return None
        source = self._choice(
            tone["source"], tuple(SOURCES), "音源の種類", _join(path, "source")
        )
        if source is None:
            return None
        fields = TONE_FIELDS[source]
        checks: dict[str, Check] = {
            "source": self._keep,
            "name": self._display_name,
            "memo": self._memo,
        }
        for name, field in fields.items():
            checks[name] = self._field_check(field)
        if source == "pcm":
            self._required(tone, ("sample",), path)
            checks["root_pitch"] = lambda value, path: (
                None if value is None else self._pitch(value, path)
            )
        every = {"root_pitch", *(name for item in TONE_FIELDS.values() for name in item)}
        self._unknown(tone, checks, path, every, source)
        count = len(self.issues)
        result = self._fields(tone, checks, path)
        if len(self.issues) == count:
            self._combination(source, result, path)
        return result

    def _combination(self, source: str, tone: dict[str, Any], path: str) -> None:
        """項目を1つずつ調べても分からない、組み合わせの誤りを調べる。"""
        if source in FM_SOURCES:
            complete = with_defaults({**tone, "algorithm": 1})
            numbers = algorithm_numbers(source, len(complete["operators"]))
            number = tone.get("algorithm", numbers[0])
            if number not in numbers:
                self._add(
                    "out_of_range",
                    _join(path, "algorithm"),
                    f"このオペレーター数で使える接続方法は{numbers[0]}〜{numbers[-1]}です。",
                    value=number,
                    allowed={"min": numbers[0], "max": numbers[-1]},
                )
        elif source == "pcm" and "sample" in tone:
            problem = check_sample_range(resolve_tone(tone))
            if problem:
                self._add("out_of_range", _join(path, problem[0]), problem[1])

    def _field_check(self, field: Field) -> Check:
        if isinstance(field, Number):
            return lambda value, path: (
                None if field.optional and value is None else self._number(value, field, path)
            )
        if isinstance(field, Choice):
            return lambda value, path: self._choice(value, field.values, field.label, path)
        if isinstance(field, Flag):
            return lambda value, path: self._flag(value, field, path)
        if isinstance(field, Numbers):
            return lambda value, path: self._numbers(value, field, path)
        if isinstance(field, Items):
            return lambda value, path: self._items(value, field, path)
        if isinstance(field, Group):
            return lambda value, path: (
                None if field.optional and value is None else self._group(value, field, path)
            )
        return self._sample

    def _flag(self, value: Any, field: Flag, path: str) -> bool | None:
        if not isinstance(value, bool):
            message = f"{field.label}は true または false で指定してください。"
            self._add("invalid_type", path, message, value=value)
            return None
        return value

    def _counted(
        self, value: Any, counts: tuple[int, ...], label: str, path: str
    ) -> list[Any]:
        """個数が決まっている配列を調べる。誤りがある場合は空の配列を返す。"""
        if len(counts) > 8:
            return self._list(value, counts[0], counts[-1], label, path) or []
        if isinstance(value, list) and len(value) not in counts:
            names = "、".join(str(count) for count in counts)
            self._add(
                "out_of_range",
                path,
                f"{label}の個数は{names}のいずれかにしてください。",
                value=len(value),
                allowed=list(counts),
            )
            return []
        return self._list(value, 0, counts[-1], label, path) or []

    def _numbers(self, value: Any, field: Numbers, path: str) -> list[Any]:
        number = Number(field.minimum, field.maximum, 0, field.label, field.integer)
        return [
            self._number(item, number, _join(path, index))
            for index, item in enumerate(self._counted(value, field.counts, field.label, path), 1)
        ]

    def _items(self, value: Any, field: Items, path: str) -> list[Any]:
        result = []
        for index, item in enumerate(self._counted(value, field.counts, field.label, path), 1):
            place = _join(path, index)
            result.append(self._group(item, field.item, place))
            if isinstance(item, dict) and "frequency" in item and {"ratio", "detune"} & set(item):
                self._add(
                    "out_of_range",
                    _join(place, "frequency"),
                    "固定の周波数は、ratio、detune と同時に指定できません。"
                    "unset でどちらかを消してください。",
                )
        return result

    def _sample(self, value: Any, path: str) -> dict[str, Any] | None:
        """サンプルは大きいため、誤りがあっても内容は返さない。"""
        sample = self._object(value, "サンプル", path)
        if sample is None:
            return None
        names = ("rate", "bits", "data")
        self._required(sample, names, path)
        self._unknown(sample, names, path)
        if set(sample) != set(names):
            return None
        rate = Number(
            MINIMUM_SAMPLE_RATE, MAXIMUM_SAMPLE_RATE, 0, "サンプルレート", integer=True
        )
        valid = self._number(sample["rate"], rate, _join(path, "rate")) is not None
        bits, data = sample["bits"], sample["data"]
        if isinstance(bits, bool) or bits not in SAMPLE_BITS:
            message = "ビット深度は8、16、24のいずれかにしてください。"
            allowed = list(SAMPLE_BITS)
            self._add("out_of_range", _join(path, "bits"), message, value=bits, allowed=allowed)
            valid = False
        place = _join(path, "data")
        if not isinstance(data, str):
            self._add("invalid_type", place, "波形データは文字列で指定してください。")
            valid = False
        if not valid:
            return None
        try:
            duration = sample_duration(sample)
            decode_sample(data, bits)
        except ValueError:
            message = "波形データが壊れています。import-sample で取り込み直してください。"
            self._add("out_of_range", place, message)
            return None
        if duration > MAXIMUM_SAMPLE_TIME:
            message = f"サンプルの長さは{MAXIMUM_SAMPLE_TIME}秒までです。"
            allowed = {"max": MAXIMUM_SAMPLE_TIME}
            self._add("out_of_range", place, message, value=duration, allowed=allowed)
            return None
        return {name: sample[name] for name in names}

    def _group(self, value: Any, field: Group, path: str) -> dict[str, Any] | None:
        group = self._object(value, field.label, path)
        if group is None:
            return None
        self._unknown(group, field.fields, path)
        checks = {name: self._field_check(child) for name, child in field.fields.items()}
        return self._fields(group, checks, path)

    # チャンネルと発音区間

    def _channels(self, value: Any, base: str, tones: Mapping[str, Any]) -> list[Any]:
        used: set[str] = set()
        result = []
        channels = self._list(value, 0, MAXIMUM_CHANNELS, "チャンネル", base) or []
        for number, item in enumerate(channels, 1):
            position = _join(base, number)
            channel = self._object(item, "チャンネル", position)
            if channel is None:
                continue
            path = self._identify(channel, position, used)
            self._required(channel, ("segments",), path)
            self._unknown(channel, _CHANNEL_FIELDS, path)
            checks: dict[str, Check] = {
                "id": self._keep,
                "memo": self._memo,
                "volume": self._volume,
                "segments": lambda item, path: self._segments(item, path, used, tones),
            }
            result.append(self._fields(channel, checks, path))
        if not self.issues:
            segments = [segment for channel in result for segment in channel["segments"]]
            _fill_identifiers(result, "c", used)
            _fill_identifiers(segments, "s", used)
        return result

    def _identify(self, value: Mapping[str, Any], position: str, used: set[str]) -> str:
        """識別子を調べ、エラーの場所を示す文字列を返す。識別子がなければ順番で示す。"""
        if "id" not in value:
            return position
        identifier = value["id"]
        path = _join(position, "id")
        if not isinstance(identifier, str):
            message = "識別子は文字列で指定してください。"
            self._add("invalid_type", path, message, value=identifier)
        elif not _IDENTIFIER.fullmatch(identifier) or identifier in _EFFECT_FIELDS:
            self._add(
                "out_of_range",
                path,
                "識別子は英語の小文字、数字、「_」で書き、音色全体の項目名とは"
                "異なるものにしてください。",
                value=identifier,
            )
        elif identifier in used:
            message = f"識別子「{identifier}」が重複しています。"
            self._add("duplicate_id", path, message, value=identifier)
        else:
            used.add(identifier)
            return identifier
        return position

    def _segments(
        self, value: Any, base: str, used: set[str], tones: Mapping[str, Any]
    ) -> list[Any]:
        result = []
        timed = []
        segments = self._list(value, 0, MAXIMUM_SEGMENTS, "発音区間", base) or []
        for number, item in enumerate(segments, 1):
            position = _join(base, number)
            segment = self._object(item, "発音区間", position)
            if segment is None:
                continue
            path = self._identify(segment, position, used)
            checked = self._segment(segment, path, tones)
            result.append(checked)
            if checked.get("start") is not None and checked.get("length") is not None:
                timed.append((to_ticks(checked["start"]), segment_end(checked), path))
        timed.sort()
        for (_, end, previous), (start, _, path) in zip(timed, timed[1:]):
            if start < end:
                self._add(
                    "segment_overlap",
                    path,
                    f"発音区間「{previous}」の終了（{end / TICKS:g}秒）より前に始まっています。"
                    "重ねる音は別のチャンネルに置いてください。",
                    value=start / TICKS,
                    allowed={"min": end / TICKS},
                )
        return result

    def _segment(
        self, segment: dict[str, Any], path: str, tones: Mapping[str, Any]
    ) -> dict[str, Any]:
        self._required(segment, ("start", "length", "tone", "pitch"), path)
        source = self._reference(segment, path, tones)
        overrides = OVERRIDES[source] if source else ()
        every = {name for names in OVERRIDES.values() for name in names}
        self._unknown(segment, (*_SEGMENT_FIELDS, *overrides), path, every, source)
        checks: dict[str, Check] = {
            "id": self._keep,
            "memo": self._memo,
            "start": lambda item, path: self._number(item, TIME, path),
            "length": lambda item, path: self._number(item, LENGTH, path),
            "tone": self._keep,
            "pitch": self._curve_check(self._pitch),
            "volume": self._curve_check(self._volume),
        }
        for name in overrides:
            checks[name] = self._curve_check(self._field_check(SOURCES[source][name]))
        return self._fields(segment, checks, path)

    def _reference(
        self, segment: Mapping[str, Any], path: str, tones: Mapping[str, Any]
    ) -> str | None:
        """参照するトーンを調べ、その音源の種類を返す。"""
        if "tone" not in segment:
            return None
        name = segment["tone"]
        path = _join(path, "tone")
        if not isinstance(name, str):
            self._add("invalid_type", path, "トーンは名前で指定してください。", value=name)
            return None
        if name not in tones:
            message = f"トーン「{name}」がありません。"
            self._add("unknown_reference", path, message, value=name, allowed=list(tones))
            return None
        tone = tones[name]
        source = tone.get("source") if isinstance(tone, dict) else None
        return source if isinstance(source, str) and source in SOURCES else None

    def _volume(self, value: Any, path: str) -> int | float | None:
        return self._number(value, VOLUME, path)

    def _pitch(self, value: Any, path: str) -> int | float | str | None:
        if not isinstance(value, str):
            return self._number(value, PITCH, path)
        frequency = note_to_frequency(value)
        if frequency is None:
            self._add(
                "invalid_type",
                path,
                "音程は、C5、F#4、C5+25 のような音名か、周波数（Hz）の数値で指定してください。",
                value=value,
            )
            return None
        if not MINIMUM_PITCH <= frequency <= MAXIMUM_PITCH:
            self._add(
                "out_of_range",
                path,
                f"音程は{MINIMUM_PITCH:g}〜{MAXIMUM_PITCH:g} Hz で指定してください"
                f"（{value} は約{frequency:.1f} Hz）。",
                value=value,
                allowed={"min": MINIMUM_PITCH, "max": MAXIMUM_PITCH},
            )
            return None
        return value

    # 変化曲線

    def _curve_check(self, check: Check) -> Check:
        """一定の値と変化曲線のどちらも調べられるようにする。"""
        return lambda value, path: (
            self._curve(value, check, path) if isinstance(value, dict) else check(value, path)
        )

    def _curve(self, value: dict[str, Any], check: Check, path: str) -> Any:
        self._required(value, ("points",), path)
        self._unknown(value, ("points", "repeat"), path)
        last_time = None

        def check_points(item: Any, path: str) -> Any:
            nonlocal last_time
            points = []
            for number, point in enumerate(
                self._list(item, 1, MAXIMUM_POINTS, "変化曲線の点", path) or [], 1
            ):
                checked = self._point(point, check, _join(path, number))
                points.append(checked)
                time = checked[0] if checked else None
                if time is not None and last_time is not None and time <= last_time:
                    self._add(
                        "out_of_range",
                        _join(path, number),
                        "変化曲線の点は、時刻が増える順に、重ならないように並べてください。",
                        value=time,
                    )
                last_time = time
            return points

        def check_repeat(item: Any, path: str) -> Any:
            return self._number(item, LENGTH, path)

        result = self._fields(value, {"points": check_points, "repeat": check_repeat}, path)
        repeat = result.get("repeat")
        if repeat is not None and last_time is not None and repeat <= last_time:
            self._add(
                "out_of_range",
                _join(path, "repeat"),
                "繰り返しの周期は、最後の点の時刻より大きい値にしてください。",
                value=repeat,
            )
        return result

    def _point(self, value: Any, check: Check, path: str) -> list[Any] | None:
        point = self._list(value, 2, 3, "点の要素（時刻、値、つなぎ方）", path)
        if point is None:
            return None
        result = [self._number(point[0], TIME, path), check(point[1], path)]
        if len(point) == 3:
            result.append(self._choice(point[2], ("linear", "step"), "つなぎ方", path))
        return result


def _fill_identifiers(items: list[dict[str, Any]], prefix: str, used: set[str]) -> None:
    """省略された識別子を、既存のものと重ならない名前で補う。"""
    number = 1
    for item in items:
        if "id" in item:
            continue
        while f"{prefix}{number}" in used:
            number += 1
        identifier = f"{prefix}{number}"
        used.add(identifier)
        # 読みやすいように、識別子を先頭に置く
        rest = dict(item)
        item.clear()
        item.update({"id": identifier, **rest})
