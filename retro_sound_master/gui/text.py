"""設定の値を、画面に表示する言葉にする。時間はミリ秒、音量はデシベルも示す。"""

import math
import re
from typing import Any

from retro_synth.fields import Choice, Field, Flag, Number

from retro_sound_master.effect.pitch import frequency_to_note, to_frequency

# 幅の狭い画面で一目で区別できるよう、正式名より短くする
SOURCE_NAMES = {
    "psg": "PSG・SSG",
    "opl2": "FM（OPL2 風）",
    "opl3": "FM（OPL3 風）",
    "opn": "FM（OPN 風）",
    "dx7": "FM（DX7 風）",
    "wavetable": "波形メモリ",
    "additive": "加算合成",
    "pcm": "PCM",
}
OVERRIDE_NAMES = {
    "duty": "矩形波の幅",
    "noise_rate": "ノイズの細かさ",
    "modulation": "変調の深さ",
    "feedback": "フィードバック",
    "brightness": "明るさ",
}
ITEM_NAMES = {"volume": "音量", "pitch": "音程", **OVERRIDE_NAMES}
_CHOICES = {
    "sine": "正弦波",
    "triangle": "三角波",
    "square": "矩形波",
    "normal": "通常",
    "short": "短周期",
}
# 実際の振幅が値の2乗になる項目
_SQUARED = {"volume", "square_volume", "noise_volume", "sustain"}
_LABEL = re.compile(r"(?P<name>[^（。]+)(?:（(?P<note>[^）]*)）)?")


def short_label(field: Field) -> str:
    """項目の説明から、単位や補足を除いた名前を返す。"""
    match = _LABEL.match(field.label)
    return match["name"] if match else field.label


def item_name(name: str) -> str:
    """区間の項目の名前を返す。"""
    return ITEM_NAMES[name]


def choice(value: str) -> str:
    return _CHOICES.get(value, value)


def is_squared(name: str) -> bool:
    return name in _SQUARED


def unit_of(field: Field) -> tuple[str, float]:
    """入力欄に添える単位と、設定の値に対する表示の倍率を返す。"""
    match = _LABEL.match(field.label)
    note = (match["note"] if match else None) or ""
    if note == "秒":
        return " ms", 1000
    units = {"Hz": " Hz", "%": " %", "半音": " 半音", "100分の1半音": " /100 半音"}
    return units.get(note, ""), 1


def milliseconds(seconds: float) -> str:
    return f"{seconds * 1000:.1f}".removesuffix(".0") + " ms"


def decibels(amplitude: float) -> str:
    return f"{20 * math.log10(amplitude):.1f} dB" if amplitude > 0 else "無音"


def volume(value: float) -> str:
    return f"{value:g}（{decibels(value**2)}）"


def pitch(value: float | str) -> str:
    frequency = to_frequency(value)
    note = value if isinstance(value, str) else frequency_to_note(frequency)
    return f"{note}（{frequency:.5g} Hz）"


def short_pitch(value: Any) -> str:
    """狭い場所に出すため、指定された音名か周波数だけを返す。曲線は始めと終わりを示す。"""
    ends = [value]
    if isinstance(value, dict):
        ends = [value["points"][0][1], value["points"][-1][1]]
    notes = [item if isinstance(item, str) else f"{item:g} Hz" for item in ends]
    return "→".join(dict.fromkeys(notes))


def field_value(name: str, field: Field, value: Any) -> str:
    """トーンの項目の値を、単位を付けて返す。"""
    if value is None:
        return "なし"
    if isinstance(field, Flag):
        return "あり" if value else "なし"
    if isinstance(field, Choice):
        return _CHOICES.get(value, value)
    if not isinstance(field, Number):
        return str(value)
    if name in _SQUARED:
        return volume(value)
    match = _LABEL.match(field.label)
    note = (match["note"] if match else None) or ""
    if note == "秒":
        return milliseconds(value)
    units = {"Hz": " Hz", "%": " %", "半音": " 半音", "100分の1半音": " /100 半音"}
    return f"{value:g}{units.get(note, '')}"


def segment_value(name: str, value: Any) -> str:
    """発音区間の音程、音量、音源固有の項目を返す。曲線は範囲で示す。"""
    if isinstance(value, dict):
        levels = [point[1] for point in value["points"]]
        key = to_frequency if name == "pitch" else float
        low, high = min(levels, key=key), max(levels, key=key)
        both = "〜".join(_plain(name, item) for item in (low, high))
        return f"曲線 {both}"
    if name == "pitch":
        return pitch(value)
    return volume(value) if name == "volume" else _plain(name, value)


def _plain(name: str, value: Any) -> str:
    if isinstance(value, str):
        return value
    units = {"pitch": " Hz", "noise_rate": " Hz", "duty": " %"}
    return f"{value:g}{units.get(name, '')}"
