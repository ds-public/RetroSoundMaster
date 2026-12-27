"""AI に示す使い方の情報。

範囲と初期値は検証に使う定義から作り、実際の規則と食い違わないようにする。
"""

from collections.abc import Callable
from typing import Any

from retro_synth.algorithms import algorithm_numbers, find_algorithm
from retro_synth.fields import (
    FM_SOURCES,
    OVERRIDES,
    SOURCE_LABELS,
    Choice,
    Field,
    Flag,
    Group,
    Items,
    Number,
    Numbers,
    SampleData,
)

from retro_sound_master.effect.document import (
    EFFECT_VOLUME,
    FORMAT,
    LENGTH,
    MAXIMUM_CHANNELS,
    MAXIMUM_DURATION,
    MAXIMUM_POINTS,
    MAXIMUM_SEGMENTS,
    PITCH,
    TIME,
    TONE_FIELDS,
    VERSION,
    VOLUME,
)
from retro_sound_master.effect.editing import OPERATIONS
from retro_sound_master.effect.templates import TEMPLATES

EXAMPLE: dict[str, Any] = {
    "format": FORMAT,
    "version": VERSION,
    "memo": "落ちていく矩形波に、短いノイズを重ねた例",
    "tones": {
        "lead": {"source": "psg", "duty": 25, "envelope": {"release": 0.05}},
        "noise": {"source": "psg", "square_volume": 0, "noise_volume": 1},
    },
    "channels": [
        {
            "segments": [
                {
                    "start": 0,
                    "length": 0.3,
                    "tone": "lead",
                    "pitch": {"points": [[0, "C6"], [0.3, "C4"]]},
                    "volume": {"points": [[0, 1], [0.3, 0.3]]},
                }
            ]
        },
        {
            "volume": 0.5,
            "segments": [
                {
                    "start": 0,
                    "length": 0.1,
                    "tone": "noise",
                    "pitch": "A4",
                    "noise_rate": {"points": [[0, 12000], [0.1, 3000]]},
                    "volume": {"points": [[0, 1], [0.1, 0]]},
                }
            ],
        },
    ],
}


def overview() -> dict[str, Any]:
    return {
        "purpose": "レトロ風ゲームのサウンドを、JSON の設定から合成する。",
        "workflow": [
            "rsm info effect、rsm info example、使う音源の rsm info <音源> で書き方を調べる",
            "rsm work begin 作業の内容 で、作業が終わるまで画面の操作を止める。終えたときと中断するときは、"
            "rsm work end で必ず戻す。5分間コマンドを実行しないと自動で戻る",
            "設定の JSON をファイルに書き、rsm create 名前.rsm.json --input 設定.json で作る",
            "rsm analyze 名前.rsm.json で、音量、音高、明るさの時間変化を確かめる"
            "（値の読み方は rsm info analysis）",
            "rsm edit 名前.rsm.json --set s1.volume=0.5 などで直し、もう一度分析する",
            "rsm render 名前.rsm.json --output 名前.wav で効果音を書き出す（.ogg も選べる）",
        ],
        "topics": {name: label for name, (label, _) in TOPICS.items()},
        "options": "各コマンドの指定は rsm <コマンド> --help で確かめられる。",
        "errors": "失敗すると errors に場所（path）、値、許容範囲（allowed）を返す。",
    }


def describe(topic: str) -> dict[str, Any]:
    label, create = TOPICS[topic]
    return {"topic": topic, "label": label, **create()}


def _describe_field(field: Field) -> dict[str, Any]:
    if isinstance(field, Number):
        return {
            "label": field.label,
            "type": "integer" if field.integer else "number",
            "min": field.minimum,
            "max": field.maximum,
            "default": field.note or field.default,
        }
    if isinstance(field, Flag):
        return {"label": field.label, "type": "boolean", "default": field.default}
    if isinstance(field, Numbers):
        return {
            "label": field.label,
            "type": "integer list" if field.integer else "number list",
            "counts": list(field.counts),
            "item_min": field.minimum,
            "item_max": field.maximum,
            "default": list(field.default),
        }
    if isinstance(field, Items):
        many = len(field.counts) > 8
        return {
            "label": f"{field.label}。1から数え、初期値のままの要素は {{}} と書ける",
            "type": "object list",
            "counts": [field.counts[0], "〜", field.counts[-1]] if many else list(field.counts),
            "default_count": field.default_count,
            "item": _describe_field(field.item)["fields"],
        }
    if isinstance(field, SampleData):
        return {
            "label": f"{field.label}。rsm import-sample で WAV から取り込む",
            "required": True,
        }
    if isinstance(field, Choice):
        return {"label": field.label, "values": list(field.values), "default": field.default}
    assert isinstance(field, Group)
    children = {name: _describe_field(child) for name, child in field.fields.items()}
    result = {"label": field.label, "type": "object", "fields": children}
    return {**result, "default": None} if field.optional else result


def _number(field: Number, label: str, **details: Any) -> dict[str, Any]:
    result = {**_describe_field(field), "label": label, **details}
    if details.get("required"):
        del result["default"]
    return result


def _effect() -> dict[str, Any]:
    identifier = "英語の小文字、数字、_。省略すると自動で付く"
    return {
        "effect": {
            "format": {"required": True, "value": FORMAT},
            "version": {"required": True, "value": VERSION},
            "name": {"label": "表示用の名前。日本語も使える。音には影響しない"},
            "memo": {"label": "表示用の説明。日本語も使える。音には影響しない"},
            "duration": {
                "label": "サウンドの長さ（秒）。省略すると最後の音の余韻が終わるまで",
                "type": "number",
                "min": LENGTH.minimum,
                "max": MAXIMUM_DURATION,
            },
            "volume": _number(EFFECT_VOLUME, "サウンド全体の音量"),
            "tones": {"required": True, "label": "音色 ID をキーとする音色。rsm info <音源> に示す"},
            "channels": {
                "required": True,
                "label": "同時に鳴らせるチャンネルの並び",
                "max_items": MAXIMUM_CHANNELS,
            },
        },
        "channel": {
            "id": {"label": identifier},
            "memo": {"label": "自由な書き込み"},
            "volume": _number(VOLUME, "チャンネルの音量"),
            "segments": {
                "required": True,
                "label": "発音区間の並び。同じチャンネルの中では重ねられない",
                "max_items": MAXIMUM_SEGMENTS,
            },
        },
        "segment": {
            "id": {"label": identifier},
            "memo": {"label": "自由な書き込み"},
            "start": _number(TIME, "開始時刻（秒）", required=True),
            "length": _number(LENGTH, "長さ（秒）。余韻は含まない", required=True),
            "tone": {"required": True, "label": "使う音色の ID"},
            "pitch": {
                "required": True,
                "label": "音程。音名（C5、F#4、C5+25）または周波数（Hz）。A4 は440 Hz。"
                "ノイズだけの音色でも必要",
                "min": PITCH.minimum,
                "max": PITCH.maximum,
                "curve": True,
            },
            "volume": _number(VOLUME, "区間の音量", curve=True),
            "音源固有の項目": {
                "label": "音色の値を、この区間だけ置き換える",
                "by_source": {name: list(names) for name, names in OVERRIDES.items()},
                "curve": True,
            },
        },
        "curve": {
            "label": "curve が true の項目には、値の代わりに変化曲線を指定できる",
            "points": "[ 区間の開始からの秒数, 値, つなぎ方 ] の並び。時刻の順に並べる。"
            "つなぎ方は linear（直線、既定）または step（次の点まで値を保つ）",
            "interpolation": "linear では、音程は半音の間隔で均等に、その他は書いた値のまま均等に変わる",
            "repeat": "繰り返しの周期（秒）。最後の点の時刻より大きい値。省略すると繰り返さない",
            "max_points": MAXIMUM_POINTS,
            "example": {
                "points": [[0, "C5", "step"], [0.0167, "E5", "step"], [0.0333, "G5", "step"]],
                "repeat": 0.05,
            },
        },
        "volume_rule": "音量はすべて0〜1で、掛け合わせた値の2乗が振幅になる。"
        "0.5で約 -12 dB。複数のチャンネルを重ねて音割れした場合は警告が返る",
    }


def _source(name: str) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "name": {"label": "表示用の名前。日本語も使える。省略すると音色 ID で示す"},
        "memo": {"label": "表示用の説明。日本語も使える"},
    }
    for key, field in TONE_FIELDS[name].items():
        fields[key] = _describe_field(field)
        if key in OVERRIDES[name]:
            fields[key]["segment_override"] = True
    extra: dict[str, Any] = {}
    if name == "pcm":
        fields["root_pitch"] = {
            "label": "サンプルの元の音高（音名か Hz）。区間の音程との比で再生速度が決まる。"
            "null は不明とし、A4 とみなす",
            "default": None,
        }
    if name in TEMPLATES:
        extra["templates"] = {
            "usage": "edit の操作 apply_template で適用する",
            "names": list(TEMPLATES[name]),
        }
    if name in FM_SOURCES:
        extra["algorithms"] = _algorithms(name)
        extra["volume_guide"] = (
            "音量の時間変化は、音色全体ではなくオペレーターごとの envelope で付ける。"
            "音として出るオペレーターの合計が1を超える場合は、1に収まるように自動で下げる"
        )
        extra["modulation_guide"] = (
            "変調側の level が0なら正弦波になる。0.2〜0.5で倍音が増え、0.7以上では激しく歪む。"
            "整数の ratio は音階のある音、整数でない ratio は金属的な音になる"
        )
    if name in ("opl2", "opl3"):
        extra["waves"] = list(_WAVES)[: 4 if name == "opl2" else 8]
    return {
        "source": name,
        "fields": fields,
        **extra,
        "note": "すべて省略できる。segment_override が true の項目は、発音区間で置き換えられ、"
        "変化曲線も使える。時間は秒、rate は Hz、vibrato の depth は半音で指定する",
    }


_WAVES = (
    "0: 正弦波",
    "1: 正弦波の正の半分だけ",
    "2: 正弦波の絶対値",
    "3: 正弦波の絶対値の、各山の前半だけ",
    "4: 前半に正弦波を1周期分、後半は無音",
    "5: 前半に番号2の波形を1周期分、後半は無音",
    "6: 矩形波",
    "7: のこぎり波に近い鋭い波形",
)


def _algorithms(source: str) -> dict[str, Any]:
    """接続方法の一覧を返す。「2→1」は、オペレーター2が1を変調することを示す。"""
    result: dict[str, Any] = {
        "notation": "2→1 はオペレーター2が1を変調することを示す。out は音として出る"
        "オペレーター、fb はフィードバックのかかるオペレーター"
    }
    field = TONE_FIELDS[source]["operators"]
    assert isinstance(field, Items)
    for count in field.counts:
        table = {}
        for number in algorithm_numbers(source, count):
            algorithm = find_algorithm(source, count, number)
            links = [
                f"{'+'.join(map(str, sources))}→{target}"
                for target, sources in sorted(algorithm.modulators.items())
            ]
            outputs = "+".join(map(str, algorithm.carriers))
            feedback = algorithm.feedback[1]
            table[str(number)] = f"{' '.join(links) or 'なし'} / out {outputs} / fb {feedback}"
        result[f"{count}_operators"] = table
    return result


def _analysis() -> dict[str, Any]:
    return {
        "whole": {
            "duration": "余韻を含む長さ（秒）",
            "peak_db": "最大振幅。0が出力の上限で、超えると音割れする",
            "safe_volume": "音割れした場合に、収まる全体音量（volume）の値。音割れがなければ null",
            "silences": "-60 dB 未満が0.01秒以上続く部分",
        },
        "sections": {
            "time": "区分の開始時刻（秒）。全体を等分するため、--interval の指定とは少しずれる",
            "level_db": "区分の平均の音量（実効値）。0が出力の上限。無音は null",
            "pitch_hz": "推定した音高。音高があるとみなせない場合は null",
            "brightness_hz": "明るさの目安。周波数成分の重心で、高い成分が多いほど大きい",
        },
        "pitch_null": "故障ではなく、次の場合に null になる。ノイズ、音の重なり、濁った FM、"
        "音程の急な変化、80 Hz 未満で音程が変わる音や短い音。"
        "--channel で1つに絞ると、重なりの影響を除ける",
        "brightness_guide": {
            "usage": "絶対の良し悪しはなく、時間変化や、直す前後の比較に使う",
            "noise_rate と明るさの目安": _NOISE_BRIGHTNESS,
            "note": "ノイズは細かさを下げても、値が切り替わる角の高い成分が残るため、"
            "明るさは noise_rate より大きく出る",
        },
        "starting_points": {
            "note": "決まりではなく、作り始めるときの目安",
            "length_seconds": {
                "取得音": "0.2〜0.4",
                "ジャンプ音": "0.1〜0.3",
                "着地音": "0.1〜0.2",
                "爆発音": "0.8〜1.5",
                "警報音": "0.5〜2",
            },
            "peak_db": "-6〜-1。複数のサウンドでは、level_db の大きさも揃えると音量差が目立たない",
        },
    }


# 一定の細かさのノイズを分析した値（Hz）
_NOISE_BRIGHTNESS = {"150": 2600, "1000": 3600, "4000": 4600, "8000": 5500, "16000": 6300}


def _operations() -> dict[str, Any]:
    operations = {}
    for name, operation in OPERATIONS.items():
        parameters = {}
        for key, parameter in operation.parameters.items():
            parameters[key] = {"label": parameter.label, "required": parameter.required}
            if not parameter.required and parameter.default != ():
                parameters[key]["default"] = parameter.default
        operations[name] = {"label": operation.label, "parameters": parameters}
    return {
        "usage": "rsm edit 名前.rsm.json --operations 操作.json。順に適用し、"
        "1つでも失敗した場合は何も変更しない",
        "paths": {
            "volume": "サウンド全体の音量",
            "c1.volume": "チャンネル c1 の音量",
            "s2.pitch": "発音区間 s2 の音程",
            "tones.lead.duty": "音色 lead の矩形波の幅",
            "tones.lead.envelope.release": "音色 lead の余韻時間",
            "tones.bell.operators.1.ratio": "FM の音色 bell のオペレーター1の周波数比",
            "tones.organ.harmonics.3.level": "加算合成の音色 organ の3番目の倍音の強さ",
        },
        "operations": operations,
        "example": {
            "operations": [
                {"op": "set", "path": "s1.volume", "value": 0.5},
                {"op": "resize", "id": "s1", "length": 0.5, "stretch": False},
            ]
        },
    }


TOPICS: dict[str, tuple[str, Callable[[], dict[str, Any]]]] = {
    "effect": ("サウンド、チャンネル、発音区間、変化曲線の項目", _effect),
    "example": ("そのまま使える設定の例", lambda: {"settings": EXAMPLE}),
    "analysis": ("analyze の値の読み方と、音作りの目安", _analysis),
    "operations": ("edit で使う場所の書き方と操作の一覧", _operations),
    **{
        name: (f"音源 {label} の音色の項目", lambda name=name: _source(name))
        for name, label in SOURCE_LABELS.items()
    },
}
