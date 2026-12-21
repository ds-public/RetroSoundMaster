"""波形メモリと加算合成のひな型。"""

import math
from typing import Any


def _wave(shape: str, count: int) -> list[int]:
    def value(position: float) -> float:
        if shape == "sine":
            return math.sin(2 * math.pi * position)
        if shape == "triangle":
            return 1 - 4 * abs((position + 0.25) % 1 - 0.5)
        if shape == "saw":
            return 1 - 2 * position
        return 1 if position < 0.5 else -1

    return [round(127 * value((index + 0.5) / count)) for index in range(count)]


def _harmonics(levels: dict[int, float]) -> list[dict[str, Any]]:
    """倍音の番号と強さから並びを作る。間の倍音は、初期値（強さ0）のままとする。"""
    return [
        {"level": round(levels[number], 4)} if number in levels else {}
        for number in range(1, max(levels) + 1)
    ]


# 鐘らしい、整数でない周波数比。高い成分ほど早く消える
_BELL = (
    (0.5, 0.5, 2.5),
    (1, 1, 2),
    (1.19, 0.6, 1.6),
    (1.5, 0.35, 1.3),
    (2, 0.7, 1.1),
    (2.74, 0.4, 0.7),
    (3.01, 0.3, 0.55),
    (4.07, 0.25, 0.35),
    (5.43, 0.15, 0.2),
)

_ADDITIVE: dict[str, list[dict[str, Any]]] = {
    "saw": _harmonics({number: 1 / number for number in range(1, 33)}),
    "square": _harmonics({number: 1 / number for number in range(1, 32, 2)}),
    "triangle": _harmonics({number: 1 / number**2 for number in range(1, 16, 2)}),
    "organ": _harmonics({1: 1, 2: 0.8, 3: 0.6, 4: 0.5, 6: 0.3, 8: 0.25}),
    "bell": [{"ratio": ratio, "level": level, "decay": decay} for ratio, level, decay in _BELL],
}

TEMPLATES: dict[str, tuple[str, ...]] = {
    "wavetable": ("sine", "triangle", "saw", "square"),
    "additive": tuple(_ADDITIVE),
}


def template_values(tone: dict[str, Any], template: str) -> dict[str, Any]:
    """ひな型が置き換える項目と値を返す。波形の点数は変えない。"""
    if tone["source"] == "wavetable":
        wave = tone.get("wave")
        count = len(wave) if isinstance(wave, list) and wave else 32
        return {"wave": _wave(template, count)}
    return {"harmonics": [dict(item) for item in _ADDITIVE[template]]}
