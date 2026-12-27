"""トーン JSON の定義を、正しい例と誤った例で確かめる。"""

import json
import re
from copy import deepcopy
from importlib.resources import files
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads(
    files("retro_synth").joinpath("schema/retro_tone.schema.json").read_text("utf-8")
)
VALIDATOR = Draft202012Validator(SCHEMA)

ENVELOPE = {"attack": 0, "decay": 0, "sustain": 1, "release": 0.05}
OPN_ENVELOPE = {**ENVELOPE, "sustain_decay": None}
DX7_ENVELOPE = {"times": [0, 0, 0, 0], "levels": [1, 1, 1, 0]}
MODULATION = {"rate": 6, "depth": 0, "delay": 0, "shape": "sine"}
HARMONIC = {"ratio": 1, "level": 1, "decay": None}


def document(source, pitch_mode="pitched", **settings):
    return deepcopy(
        {
            "format": "retro_tone",
            "version": 1,
            "name": "トーン1",
            "reference": {"note": "A4", "frequency": 440},
            "pitch_mode": pitch_mode,
            "tone": {
                "source": source,
                "volume": 1,
                "vibrato": MODULATION,
                "tremolo": MODULATION,
                **settings,
            },
        }
    )


def fm(source, count, algorithm, envelope, pitch_mode="pitched", pitch=None, **extra):
    operator = {**(pitch or {"ratio": 1, "detune": 0}), "level": 1, "envelope": envelope}
    return document(
        source,
        pitch_mode,
        algorithm=algorithm,
        feedback=0,
        modulation=1,
        operators=[{**operator, **extra} for _ in range(count)],
    )


PSG = document(
    "psg",
    envelope=ENVELOPE,
    duty=25,
    square_volume=1,
    noise_type="normal",
    noise_rate=8000,
    noise_volume=0,
    noise_seed=1,
)
PCM = document(
    "pcm",
    "unknown",
    envelope=ENVELOPE,
    sample={"rate": 8000, "bits": 16, "data": "AAAAQAAAAMAAAABAAAAAwA=="},
    start=0,
    end=0.001,
    reverse=False,
    loop=None,
    a4_speed=1,
)
VALID = {
    "psg": PSG,
    "opl2": fm("opl2", 2, 0, ENVELOPE, wave=3),
    "opl3_2": fm("opl3", 2, 1, ENVELOPE, wave=7),
    "opl3_4": fm("opl3", 4, 3, ENVELOPE, wave=0),
    "opn": fm("opn", 4, 7, OPN_ENVELOPE),
    "opn_fixed": fm("opn", 4, 7, OPN_ENVELOPE, "unpitched", {"frequency": 200}),
    "dx7": fm("dx7", 6, 32, DX7_ENVELOPE),
    "wavetable": document("wavetable", envelope=ENVELOPE, wave=[0] * 32),
    "additive": document(
        "additive",
        envelope=ENVELOPE,
        brightness=1,
        harmonics=[HARMONIC, {"ratio": 2.7, "level": 0.5, "decay": 0.3}],
    ),
    "pcm": PCM,
}
VALID["版2"] = {**VALID["psg"], "version": 2, "name": "ver.2 の音", "memo": "1行目\n2行目"}

# 名前: (元の例, 変更する場所, 値)。値が ... の場合は項目を削除する
INVALID = {
    "未知の項目": ("psg", ["tone", "dutty"], 1),
    "省略": ("psg", ["tone", "duty"], ...),
    "範囲外": ("psg", ["tone", "duty"], 120),
    "版1のメモ": ("psg", ["memo"], "説明"),
    "版2でメモがない": ("psg", ["version"], 2),
    "新しい版": ("psg", ["version"], 3),
    "基準の違い": ("psg", ["reference", "frequency"], 442),
    "使えない名前": ("psg", ["name"], "a\nb"),
    "PSG の音高が不明": ("psg", ["pitch_mode"], "unknown"),
    "PCM に音階がない": ("pcm", ["pitch_mode"], "unpitched"),
    "PCM の root_pitch": ("pcm", ["tone", "root_pitch"], "A3"),
    "2個の OPL3 に接続3": ("opl3_2", ["tone", "algorithm"], 3),
    "OPL3 が3個": ("opl3_4", ["tone", "operators", 3], ...),
    "OPL2 に波形4": ("opl2", ["tone", "operators", 0, "wave"], 4),
    "OPN に波形": ("opn", ["tone", "operators", 0, "wave"], 0),
    "DX7 に接続0": ("dx7", ["tone", "algorithm"], 0),
    "周波数比と固定の周波数": ("opn", ["tone", "operators", 0, "frequency"], 100),
    "FM に音量エンベロープ": ("opn", ["tone", "envelope"], ENVELOPE),
    "波形が33点": ("wavetable", ["tone", "wave"], [0] * 33),
    "倍音が33個": ("additive", ["tone", "harmonics"], [HARMONIC] * 33),
}


def test_schema_is_valid():
    Draft202012Validator.check_schema(SCHEMA)


@pytest.mark.parametrize("name", VALID)
def test_valid_document(name):
    VALIDATOR.validate(VALID[name])


@pytest.mark.parametrize("name", INVALID)
def test_invalid_document(name):
    base, path, value = INVALID[name]
    changed = deepcopy(VALID[base])
    target = changed
    for key in path[:-1]:
        target = target[key]
    if value is ...:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    assert not VALIDATOR.is_valid(changed)


def test_examples_in_document():
    text = (ROOT / "documents/08-ToneFormat.md").read_text("utf-8")
    examples = re.findall(r"```json\n(.*?)```", text, re.S)
    assert examples
    for example in examples:
        VALIDATOR.validate(json.loads(example))
