"""設定の検証と、音色の合成を確かめる。"""

import json
import re
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from retro_sound_master.effect.document import effect_duration, new_settings, validate
from retro_sound_master.effect.pitch import note_to_frequency
from retro_sound_master.effect.synthesis import SAMPLE_RATES, synthesize
from retro_sound_master.issues import SettingsError

ROOT = Path(__file__).resolve().parents[2]


def effect(*channels, tone=None, **settings):
    """区間の並びから設定を作る。区間は (開始, 長さ, その他の項目) で指定する。"""
    return {
        "format": "retro_sound_master",
        "version": 1,
        **settings,
        "tones": {"a": {"source": "psg", **(tone or {})}},
        "channels": [
            {
                "segments": [
                    {"start": start, "length": length, "tone": "a", "pitch": 1000, **rest}
                    for start, length, rest in channel
                ]
            }
            for channel in channels
        ],
    }


def issues(settings):
    with pytest.raises(SettingsError) as caught:
        validate(settings)
    return [(issue.code, issue.details.get("path")) for issue in caught.value.issues]


def sound(settings, rate=44100):
    return synthesize(validate(settings), rate)


def part(samples, start, end, rate=44100):
    return samples[round(start * rate) : round(end * rate)]


# 音程


@pytest.mark.parametrize(
    ("note", "frequency"),
    [("A4", 440), ("C4", 261.6256), ("F#4", 369.9944), ("A4+100", 466.1638), ("A4-50", 427.4741)],
)
def test_note(note, frequency):
    assert note_to_frequency(note) == pytest.approx(frequency, abs=1e-3)


@pytest.mark.parametrize("note", ["H5", "c5", "C", "Bb4", "A4+", "A4 ", "", "A４"])
def test_invalid_note(note):
    assert note_to_frequency(note) is None


# 検証


def test_example_in_document():
    text = (ROOT / "documents/04-EditFormat.md").read_text("utf-8")
    examples = [json.loads(item) for item in re.findall(r"```json\n(\{.*?)```", text, re.S)]
    settings = next(item for item in examples if item.get("name") == "取得音")
    assert validate(settings) == settings
    assert effect_duration(settings) == 0.48


def test_new_settings_are_valid():
    assert validate(new_settings()) == new_settings()


def test_identifiers_are_filled():
    source = effect([(0, 0.1, {}), (0.1, 0.1, {"id": "s1"}), (0.2, 0.1, {})], [])
    channels = validate(source)["channels"]
    assert [channel["id"] for channel in channels] == ["c1", "c2"]
    assert [segment["id"] for segment in channels[0]["segments"]] == ["s2", "s1", "s3"]


def test_values_are_rounded():
    source = effect([(0.00004, 0.12345, {"pitch": 440.0})])
    segment = validate(source)["channels"][0]["segments"][0]
    assert (segment["start"], segment["length"]) == (0, 0.1235)
    assert isinstance(segment["pitch"], int)


def test_adjacent_segments_are_allowed():
    validate(effect([(0, 0.1, {}), (0.1, 0.2, {}), (0.3, 0.1, {})]))
    # 並び順は問わない
    validate(effect([(0.1, 0.1, {}), (0, 0.1, {})]))


SEGMENT = ["channels", 0, "segments", 0]
PLACE = "channels.1.segments.1"
INVALID = {
    "必須項目の不足": ([*SEGMENT, "pitch"], ..., "missing_field", f"{PLACE}.pitch"),
    "未知の項目": (["memmo"], "", "unknown_field", "memmo"),
    "トーンの未知の項目": (["tones", "a", "envelope"], {"atack": 1}, "unknown_field",
                  "tones.a.envelope.atack"),
    "真偽値": (["volume"], True, "invalid_type", "volume"),
    "文字列の数値": (["volume"], "1", "invalid_type", "volume"),
    "範囲外": (["tones", "a", "duty"], 120, "out_of_range", "tones.a.duty"),
    "無限大": (["volume"], float("inf"), "out_of_range", "volume"),
    "巨大な整数": (["volume"], 10**400, "out_of_range", "volume"),
    "整数でない初期値": (["tones", "a", "noise_seed"], 1.5, "invalid_type",
                 "tones.a.noise_seed"),
    "選択肢にない値": (["tones", "a", "noise_type"], "long", "out_of_range",
                "tones.a.noise_type"),
    "未対応の音源": (["tones", "a", "source"], "sid", "out_of_range", "tones.a.source"),
    "配列の音源": (["tones", "a", "source"], [], "invalid_type", "tones.a.source"),
    "長さが0": ([*SEGMENT, "length"], 0, "out_of_range", f"{PLACE}.length"),
    "低すぎる音程": ([*SEGMENT, "pitch"], "C0", "out_of_range", f"{PLACE}.pitch"),
    "存在しないトーン": ([*SEGMENT, "tone"], "b", "unknown_reference", f"{PLACE}.tone"),
    "使えない識別子": ([*SEGMENT, "id"], "volume", "out_of_range", f"{PLACE}.id"),
    "識別子の重複": (["channels", 0, "id"], "x", "duplicate_id", "x.segments.1.id"),
    "点の順番": ([*SEGMENT, "volume"], {"points": [[0, 1], [0, 0]]}, "out_of_range",
             f"{PLACE}.volume.points.2"),
    "点がない": ([*SEGMENT, "volume"], {"points": []}, "out_of_range",
             f"{PLACE}.volume.points"),
    "短い周期": ([*SEGMENT, "volume"], {"points": [[0, 1], [0.1, 0]], "repeat": 0.1},
             "out_of_range", f"{PLACE}.volume.repeat"),
    "つなぎ方": ([*SEGMENT, "volume"], {"points": [[0, 1, "curve"]]}, "out_of_range",
             f"{PLACE}.volume.points.1"),
    "新しい版": (["version"], 3, "unsupported_version", "version"),
    "多すぎるチャンネル": (["channels"], [{"segments": []}] * 9, "out_of_range", "channels"),
    "トーン ID": (["tones", "b.c"], {"source": "psg"}, "out_of_range", "tones"),
    "空の名前": (["name"], " ", "out_of_range", "name"),
    "名前の改行": (["tones", "a", "name"], "a\nb", "out_of_range", "tones.a.name"),
    "数値の名前": (["tones", "a", "name"], 1, "invalid_type", "tones.a.name"),
}


def test_old_version_is_converted():
    settings = validate({"format": "retro_sound_master", "version": 1, "tones": {}, "channels": []})
    assert settings["version"] == 2 and "name" not in settings


@pytest.mark.parametrize("name", INVALID)
def test_invalid_settings(name):
    path, value, code, place = INVALID[name]
    source = effect([(0, 0.1, {})])
    if name == "識別子の重複":
        source["channels"][0]["segments"][0]["id"] = "x"
    target = source
    for key in path[:-1]:
        target = target[key]
    if value is ...:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    before = deepcopy(source)
    assert issues(source) == [(code, place)]
    assert source == before


def test_overlap():
    source = effect([(0, 0.2, {"id": "s1"}), (0.1, 0.2, {"id": "s2"})])
    assert issues(source) == [("segment_overlap", "s2")]


def test_too_long_with_release():
    tone = {"envelope": {"release": 1}}
    assert issues(effect([(0, 29.5, {})], tone=tone)) == [("out_of_range", "duration")]
    assert effect_duration(validate(effect([(0, 29.5, {})], tone=tone, duration=30))) == 30


@pytest.mark.parametrize("value", [None, [], 1, "x", {}, {"format": "x", "version": 1}])
def test_not_an_effect(value):
    assert issues(value)


# 合成


@pytest.mark.parametrize("rate", SAMPLE_RATES)
@pytest.mark.parametrize("length", [0.0001, 0.1, 0.3333])
def test_length(rate, length):
    tone = {"envelope": {"release": 0.05}}
    samples = sound(effect([(0.1, length, {})], tone=tone), rate).samples
    assert abs(len(samples) - (0.15 + length) * rate) <= 1


def test_explicit_duration():
    assert len(sound(effect([(0, 0.1, {})], duration=0.5)).samples) == 22050
    cut = sound(effect([(0, 1, {})], duration=0.5)).samples
    assert len(cut) == 22050
    assert np.abs(cut[-200:-100]).max() > 0.3
    assert cut[-1] == 0


def test_stop_without_click():
    samples = sound(effect([(0, 0.1, {})], duration=0.2)).samples
    assert np.abs(part(samples, 0.1, 0.102)).max() > 0
    assert not part(samples, 0.1021, 0.2).any()


def test_release_stops_at_next_segment():
    tone = {"envelope": {"release": 1}}
    settings = effect([(0, 0.1, {}), (0.2, 0.1, {"volume": 0})], tone=tone, duration=0.4)
    samples = sound(settings).samples
    assert np.abs(part(samples, 0.19, 0.2)).max() > 0.3
    assert not part(samples, 0.2021, 0.4).any()


@pytest.mark.parametrize("release", [0, 0.1])
def test_joint_does_not_get_louder(release):
    tone = {"envelope": {"release": release}}
    joined = [(number / 100, 0.01, {"pitch": 900 + number}) for number in range(20)]
    single = sound(effect([(0, 0.2, {})], tone=tone)).peak
    assert sound(effect(joined, tone=tone)).peak <= single * 1.05


def test_volumes_are_multiplied():
    base = sound(effect([(0, 0.1, {})], volume=1)).samples
    settings = effect([(0, 0.1, {"volume": 0.5})], volume=0.8, tone={"volume": 0.5})
    settings["channels"][0]["volume"] = 0.5
    assert np.allclose(sound(settings).samples, base * (0.8 * 0.5**3) ** 2)


def test_channels_are_added():
    first, second = [(0, 0.1, {})], [(0.05, 0.1, {"pitch": 700})]
    both = sound(effect(first, second)).samples
    alone = sound(effect(first, duration=0.15)).samples + sound(effect([], second)).samples
    assert np.allclose(both, alone)


def frequency(samples, rate=44100):
    crossings = np.flatnonzero((samples[:-1] < 0) & (samples[1:] >= 0))
    return rate / np.diff(crossings).mean()


def test_pitch_curve_is_linear_on_scale():
    curve = {"points": [[0, 500], [1, 2000]]}
    samples = sound(effect([(0, 1, {"pitch": curve})])).samples
    assert frequency(part(samples, 0.49, 0.51)) == pytest.approx(1000, rel=0.02)


def test_step_and_repeat():
    curve = {"points": [[0, 1000, "step"], [0.05, 2000, "step"]], "repeat": 0.1}
    samples = sound(effect([(0, 0.4, {"pitch": curve})])).samples
    for start, expected in [(0, 1000), (0.05, 2000), (0.1, 1000), (0.35, 2000)]:
        measured = frequency(part(samples, start + 0.005, start + 0.045))
        assert measured == pytest.approx(expected, rel=0.02)


def test_curve_holds_before_first_and_after_last_point():
    curve = {"points": [[0.1, 0.5], [0.2, 1]]}
    samples = sound(effect([(0, 0.4, {"volume": curve})], volume=1)).samples
    ratio = np.abs(part(samples, 0.3, 0.39)).max() / np.abs(part(samples, 0.01, 0.09)).max()
    assert ratio == pytest.approx(4, rel=0.02)


def test_source_field_is_replaced_by_segment():
    changed = sound(effect([(0, 0.1, {"duty": 25})])).samples
    assert np.array_equal(changed, sound(effect([(0, 0.1, {})], tone={"duty": 25})).samples)


def test_clipping():
    settings = effect([(0, 0.1, {})], [(0, 0.1, {})], volume=1)
    result = sound(settings)
    assert result.clipping
    assert [issue.code for issue in result.warnings()] == ["clipping"]
    assert np.abs(result.to_pcm16().astype(int)).max() == 32767
    safe = sound({**settings, "volume": result.safe_volume})
    assert not safe.clipping
    assert safe.peak > 0.99
    assert not sound(effect([(0, 0.1, {})])).clipping


def test_result_is_reproducible():
    settings = effect([(0, 0.1, {})], tone={"noise_volume": 1})
    assert np.array_equal(sound(settings).samples, sound(settings).samples)
