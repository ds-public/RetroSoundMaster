"""音色の項目の定義。検証、初期値、一覧表示で共通に使う。"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any

from retro_synth.algorithms import algorithm_numbers, find_algorithm
from retro_synth.sample import (
    MAXIMUM_SAMPLE_RATE,
    MAXIMUM_SAMPLE_TIME,
    MINIMUM_SAMPLE_RATE,
    SAMPLE_BITS,
    sample_duration,
)

MINIMUM_PITCH = 20.0
MAXIMUM_PITCH = 20000.0


@dataclass(frozen=True)
class Number:
    """数値。optional の場合は null も認める。

    default が None で note がある場合、初期値は他の項目から決まる。
    """

    minimum: float
    maximum: float
    default: float | None
    label: str
    integer: bool = False
    optional: bool = False
    note: str = ""


@dataclass(frozen=True)
class Choice:
    values: tuple[str, ...]
    default: str
    label: str


@dataclass(frozen=True)
class Flag:
    default: bool
    label: str


@dataclass(frozen=True)
class Numbers:
    """決まった個数の数値の並び。"""

    minimum: float
    maximum: float
    counts: tuple[int, ...]
    default: tuple[float, ...]
    label: str
    integer: bool = False


@dataclass(frozen=True)
class Group:
    """決まった項目を持つオブジェクト。optional の場合は null を初期値とする。"""

    fields: Mapping[str, "Field"]
    label: str
    optional: bool = False


@dataclass(frozen=True)
class Items:
    """同じ項目を持つオブジェクトの並び。番号は1から数える。"""

    item: Group
    counts: tuple[int, ...]
    default_count: int
    label: str


@dataclass(frozen=True)
class SampleData:
    """取り込んだサンプル。初期値はない。"""

    label: str


type Field = Number | Choice | Flag | Numbers | Group | Items | SampleData


def _group(label: str, optional: bool = False, **fields: Field) -> Group:
    return Group(MappingProxyType(fields), label, optional)


_ADSR: dict[str, Field] = {
    "attack": Number(0, 10, 0, "立ち上がり時間（秒）"),
    "decay": Number(0, 10, 0, "減衰時間（秒）"),
    "sustain": Number(0, 1, 1, "持続音量"),
    "release": Number(0, 10, 0, "余韻時間（秒）"),
}
_ENVELOPE = _group("音量エンベロープ", **_ADSR)


def _oscillation(label: str, depth: Number) -> Group:
    return _group(
        label,
        rate=Number(0.1, 60, 6, "揺れの速さ（Hz）"),
        depth=depth,
        delay=Number(0, 10, 0, "揺れの開始までの時間（秒）"),
        shape=Choice(("sine", "triangle", "square"), "sine", "揺れの形"),
    )


_COMMON: dict[str, Field] = {
    "volume": Number(0, 1, 1, "音色の音量"),
    "vibrato": _oscillation("ビブラート", Number(0, 24, 0, "揺れの深さ（半音）")),
    "tremolo": _oscillation("トレモロ", Number(0, 1, 0, "揺れの深さ（1で無音まで下がる）")),
}

_PSG: dict[str, Field] = {
    "envelope": _ENVELOPE,
    "duty": Number(1, 99, 50, "矩形波の幅（%）"),
    "square_volume": Number(0, 1, 1, "矩形波の音量"),
    "noise_type": Choice(("normal", "short"), "normal", "ノイズの種類"),
    "noise_rate": Number(50, 22050, 8000, "ノイズの細かさ（Hz）"),
    "noise_volume": Number(0, 1, 0, "ノイズの音量"),
    "noise_seed": Number(0, 65535, 1, "ノイズの初期値", integer=True),
}


def _fm(source: str, counts: tuple[int, ...], waves: int, envelope: Group) -> dict[str, Field]:
    operator: dict[str, Field] = {
        "ratio": Number(0.25, 32, 1, "周波数比"),
        "detune": Number(-100, 100, 0, "音程の微調整（100分の1半音）"),
        "frequency": Number(
            1,
            20000,
            None,
            "固定の周波数（Hz）",
            note="未使用。ratio、detune とは同時に指定できない",
        ),
        "level": Number(
            0, 1, None, "出力の強さ", note="音として出るオペレーターは1、変調側は0"
        ),
    }
    if waves:
        operator["wave"] = Number(0, waves - 1, 0, "波形の番号", integer=True)
    operator["envelope"] = envelope
    numbers = algorithm_numbers(source, counts[-1])
    return {
        "algorithm": Number(
            numbers[0], numbers[-1], numbers[0], "接続方法の番号", integer=True
        ),
        "feedback": Number(0, 1, 0, "フィードバックの強さ"),
        "modulation": Number(0, 2, 1, "変調の深さ（変調側すべての出力に掛ける倍率）"),
        "operators": Items(
            _group("オペレーター", **operator), counts, counts[0], "オペレーターの並び"
        ),
    }


_OPN_ENVELOPE = _group(
    "エンベロープ",
    **_ADSR,
    sustain_decay=Number(
        0, 10, None, "持続音量から無音になるまでの時間（秒）。null は減衰なし", optional=True
    ),
)
_DX7_ENVELOPE = _group(
    "エンベロープ。4番目の値から始まり、1〜3番目へ順に変わり、終了後に4番目へ変わる",
    times=Numbers(0, 10, (4,), (0, 0, 0, 0), "4段階の時間（秒）"),
    levels=Numbers(0, 1, (4,), (1, 1, 1, 0), "4段階の値"),
)

_SINE = tuple(round(127 * math.sin(2 * math.pi * index / 32)) for index in range(32))
_WAVETABLE: dict[str, Field] = {
    "envelope": _ENVELOPE,
    "wave": Numbers(
        -128, 127, (16, 32, 64, 128), _SINE, "1周期分の波形", integer=True
    ),
}

_ADDITIVE: dict[str, Field] = {
    "envelope": _ENVELOPE,
    "brightness": Number(0, 2, 1, "明るさ（高い倍音ほど強く効く倍率）"),
    "harmonics": Items(
        _group(
            "倍音",
            ratio=Number(0.25, 64, None, "周波数比", note="倍音の番号"),
            level=Number(0, 1, None, "強さ（振幅の比）", note="1番目は1、その他は0"),
            decay=Number(
                0.01, 30, None, "無音になるまでの減衰時間（秒）。null は減衰なし", optional=True
            ),
        ),
        tuple(range(1, 33)),
        1,
        "倍音の並び",
    ),
}

_PCM: dict[str, Field] = {
    "envelope": _ENVELOPE,
    "sample": SampleData("取り込んだサンプル"),
    "start": Number(0, MAXIMUM_SAMPLE_TIME, 0, "再生範囲の開始（秒）"),
    "end": Number(
        0, MAXIMUM_SAMPLE_TIME, None, "再生範囲の終了（秒）", note="サンプルの末尾"
    ),
    "reverse": Flag(False, "逆再生"),
    "loop": _group(
        "ループの範囲",
        optional=True,
        start=Number(0, MAXIMUM_SAMPLE_TIME, 0, "ループの開始（秒）"),
        end=Number(
            0, MAXIMUM_SAMPLE_TIME, None, "ループの終了（秒）", note="再生範囲の終了"
        ),
    ),
    "a4_speed": Number(0.022, 22, 1, "A4 を鳴らすときの再生速度の倍率"),
}

# 音源の種類と、その音色の項目
SOURCES: Mapping[str, Mapping[str, Field]] = MappingProxyType(
    {
        name: MappingProxyType({**_COMMON, **fields})
        for name, fields in {
            "psg": _PSG,
            "opl2": _fm("opl2", (2,), 4, replace(_ENVELOPE, label="エンベロープ")),
            "opl3": _fm("opl3", (2, 4), 8, replace(_ENVELOPE, label="エンベロープ")),
            "opn": _fm("opn", (4,), 0, _OPN_ENVELOPE),
            "dx7": _fm("dx7", (6,), 0, _DX7_ENVELOPE),
            "wavetable": _WAVETABLE,
            "additive": _ADDITIVE,
            "pcm": _PCM,
        }.items()
    }
)

FM_SOURCES = ("opl2", "opl3", "opn", "dx7")

SOURCE_LABELS: Mapping[str, str] = MappingProxyType(
    {
        "psg": "PSG・SSG（矩形波とノイズ）",
        "opl2": "OPL・OPL2 風 FM（2オペレーター）",
        "opl3": "OPL3 風 FM（2または4オペレーター）",
        "opn": "OPN・OPM 風 FM（4オペレーター）",
        "dx7": "DX7 風 FM（6オペレーター）",
        "wavetable": "波形メモリ音源",
        "additive": "加算合成音源",
        "pcm": "PCM 音源",
    }
)

# 発音区間で置き換えられる（変化曲線の対象になる）音源固有の項目
OVERRIDES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "psg": ("duty", "noise_rate"),
        **{name: ("modulation", "feedback") for name in FM_SOURCES},
        "wavetable": (),
        "additive": ("brightness",),
        "pcm": (),
    }
)


def with_defaults(tone: Mapping[str, Any]) -> dict[str, Any]:
    """省略した項目を初期値で補い、すべての値が揃った音色を返す。"""
    source = tone["source"]
    result = {"source": source, **_complete_fields(SOURCES[source], tone)}
    if source in FM_SOURCES:
        operators = result["operators"]
        carriers = find_algorithm(source, len(operators), result["algorithm"]).carriers
        for number, operator in enumerate(operators, 1):
            if operator["level"] is None:
                operator["level"] = int(number in carriers)
            if operator["frequency"] is None:
                del operator["frequency"]
            else:
                del operator["ratio"], operator["detune"]
    elif source == "additive":
        for number, harmonic in enumerate(result["harmonics"], 1):
            if harmonic["ratio"] is None:
                harmonic["ratio"] = number
            if harmonic["level"] is None:
                harmonic["level"] = int(number == 1)
    elif source == "pcm":
        if result["end"] is None:
            result["end"] = sample_duration(result["sample"])
        if result["loop"] and result["loop"]["end"] is None:
            result["loop"]["end"] = result["end"]
    return result


def _complete_fields(
    fields: Mapping[str, Field], values: Mapping[str, Any]
) -> dict[str, Any]:
    return {name: _complete(field, values.get(name)) for name, field in fields.items()}


def _complete(field: Field, value: Any) -> Any:
    if isinstance(field, Group):
        if value is None and field.optional:
            return None
        return _complete_fields(field.fields, value or {})
    if isinstance(field, Items):
        items = [{}] * field.default_count if value is None else value
        return [_complete_fields(field.item.fields, item) for item in items]
    if isinstance(field, SampleData):
        return dict(value)
    if value is not None:
        return list(value) if isinstance(field, Numbers) else value
    return list(field.default) if isinstance(field, Numbers) else field.default


def check_tone(tone: Mapping[str, Any]) -> None:
    """すべての項目が揃い、範囲に収まっていることを確かめる。"""
    source = tone.get("source")
    if source not in SOURCES:
        raise ValueError(f"対応していない音源です: {source}")
    values = {name: value for name, value in tone.items() if name != "source"}
    _check_fields(SOURCES[source], values, "tone")
    if source in FM_SOURCES:
        find_algorithm(source, len(tone["operators"]), tone["algorithm"])
    elif source == "pcm":
        message = check_sample_range(tone)
        if message:
            raise ValueError(message[1])


def check_sample_range(tone: Mapping[str, Any]) -> tuple[str, str] | None:
    """PCM の再生範囲とループを調べ、誤りがあれば項目名と説明を返す。"""
    start, end, loop = tone["start"], tone["end"], tone["loop"]
    duration = sample_duration(tone["sample"])
    if end > duration:
        return "end", f"再生範囲の終了は、サンプルの長さ（{duration:g}秒）以下にしてください。"
    if start >= end:
        return "start", f"再生範囲の開始は、終了（{end:g}秒）より前にしてください。"
    if loop and not start <= loop["start"] < loop["end"] <= end:
        return "loop", f"ループは再生範囲（{start:g}〜{end:g}秒）の中に収めてください。"
    return None


def _check_fields(
    fields: Mapping[str, Field], values: Mapping[str, Any], path: str
) -> None:
    expected = set(fields)
    if "frequency" in fields:
        # 周波数比と固定の周波数は、どちらか一方だけを持つ
        expected -= {"ratio", "detune"} if "frequency" in values else {"frequency"}
    if set(values) != expected:
        names = sorted(set(values) ^ expected)
        raise ValueError(f"{path} の項目に過不足があります: {names}")
    for name, value in values.items():
        _check(fields[name], value, f"{path}.{name}")


def _check(field: Field, value: Any, path: str) -> None:
    if value is None and getattr(field, "optional", False):
        return
    if isinstance(field, Group):
        _check_fields(field.fields, value, path)
        return
    if isinstance(field, Items):
        valid = len(value) in field.counts
        for number, item in enumerate(value, 1):
            _check_fields(field.item.fields, item, f"{path}.{number}")
    elif isinstance(field, Numbers):
        valid = len(value) in field.counts and all(
            _is_number(item, field.integer) and field.minimum <= item <= field.maximum
            for item in value
        )
    elif isinstance(field, Number):
        valid = (
            _is_number(value, field.integer) and field.minimum <= value <= field.maximum
        )
    elif isinstance(field, Choice):
        valid = value in field.values
    elif isinstance(field, Flag):
        valid = isinstance(value, bool)
    else:
        valid = (
            set(value) == {"rate", "bits", "data"}
            and value["bits"] in SAMPLE_BITS
            and _is_number(value["rate"], True)
            and MINIMUM_SAMPLE_RATE <= value["rate"] <= MAXIMUM_SAMPLE_RATE
            and 0 < sample_duration(value) <= MAXIMUM_SAMPLE_TIME
        )
    if not valid:
        raise ValueError(f"{path} の値が正しくありません。")


def _is_number(value: Any, integer: bool) -> bool:
    kind = int if integer else (int, float)
    return isinstance(value, kind) and not isinstance(value, bool)
