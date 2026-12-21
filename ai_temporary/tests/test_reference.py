"""info で示す内容が、実際の検証の規則と一致することを確かめる。"""

import json
from copy import deepcopy

import pytest
from retro_synth.fields import SOURCE_LABELS, SOURCES

from retro_sound_master.effect.analysis import analyze
from retro_sound_master.effect.document import validate
from retro_sound_master.effect.editing import apply_operations
from retro_sound_master.effect.reference import EXAMPLE, TOPICS, describe
from retro_sound_master.effect.synthesis import synthesize
from retro_sound_master.issues import SettingsError

BASE = validate(
    {
        "format": "retro_sound_master",
        "version": 1,
        "tones": {"a": {"source": "psg"}},
        "channels": [{"segments": [{"start": 0, "length": 0.1, "tone": "a", "pitch": 440}]}],
    }
)


def accepts(path, value):
    settings = deepcopy(BASE)
    if path[0] == "segment":
        # 余韻を含む長さの上限に影響されないようにする
        settings["duration"] = 1
    target = {
        "effect": settings,
        "channel": settings["channels"][0],
        "segment": settings["channels"][0]["segments"][0],
        "tone": settings["tones"]["a"],
    }[path[0]]
    for name in path[1:-1]:
        target = target.setdefault(name, {})
    target[path[-1]] = value
    try:
        validate(settings)
    except SettingsError:
        return False
    return True


def numbers(fields, path):
    """範囲を持つ項目を、入れ子の中まで探す。"""
    for name, field in fields.items():
        if "min" in field:
            yield [*path, name], field
        elif "fields" in field:
            yield from numbers(field["fields"], [*path, name])


EFFECT = describe("effect")
NUMBERS = [
    *(item for part in ("effect", "channel", "segment") for item in numbers(EFFECT[part], [part])),
    *numbers(describe("psg")["fields"], ["tone"]),
]


@pytest.mark.parametrize(("path", "field"), NUMBERS, ids=lambda item: str(item)[:60])
def test_range(path, field):
    assert accepts(path, field["min"])
    assert accepts(path, field["max"])
    assert not accepts(path, field["min"] - 1)
    assert not accepts(path, field["max"] + 1)
    assert accepts(path, field.get("default", field["min"]))


def test_number_of_ranges():
    # 範囲の表示が漏れて、上の試験が空になることを防ぐ
    assert len(NUMBERS) > 20


def test_choices():
    for name, field in describe("psg")["fields"].items():
        for value in field.get("values", []):
            assert accepts(["tone", name], value)


def test_names_match():
    fields = describe("effect")
    for name in ("effect", "channel", "segment"):
        for field in fields[name]:
            if field.isascii():
                # 知らない項目名なら、値に関係なく unknown_field になる
                with pytest.raises(SettingsError) as caught:
                    settings = deepcopy(BASE)
                    target = {
                        "effect": settings,
                        "channel": settings["channels"][0],
                        "segment": settings["channels"][0]["segments"][0],
                    }[name]
                    target[field] = []
                    if field in ("segments", "channels"):
                        target[field] = 1
                    validate(settings)
                assert "unknown_field" not in [issue.code for issue in caught.value.issues]


def test_every_source_is_described():
    assert set(SOURCE_LABELS) == set(SOURCES) <= set(TOPICS)


def test_examples():
    settings = validate(EXAMPLE)
    assert not synthesize(settings, 44100).clipping
    apply_operations(settings, describe("operations")["example"])


def test_command(run):
    code, document = run("info")
    assert code == 0
    assert set(document["result"]["topics"]) == set(TOPICS)
    for topic in TOPICS:
        code, document = run("info", topic)
        assert code == 0
        assert len(json.dumps(document, ensure_ascii=False)) < 10000
    assert run("info", "sid")[0] == 2


def test_noise_guide_matches_analysis():
    guide = describe("analysis")["brightness_guide"]["noise_rate と明るさの目安"]
    for rate, brightness in guide.items():
        settings = deepcopy(BASE)
        settings["tones"]["a"].update(square_volume=0, noise_volume=1, noise_rate=int(rate))
        settings["channels"][0]["segments"][0]["length"] = 1
        section = analyze(synthesize(validate(settings), 44100), 5)["sections"][2]
        assert section["brightness_hz"] == pytest.approx(brightness, rel=0.15)


def test_analysis_fields_are_described():
    result = analyze(synthesize(BASE, 44100), 2)
    guide = describe("analysis")
    assert set(guide["whole"]) | {"clipping", "sections"} == set(result)
    assert set(guide["sections"]) | {"pitch_note"} == set(result["sections"][0])
