"""分析の結果を、特徴が分かっている音で確かめる。基準は documents/10-Quality.md に示す。"""

import math

import numpy as np
import pytest

from retro_sound_master.effect.analysis import analyze
from retro_sound_master.effect.document import validate
from retro_sound_master.effect.synthesis import Sound, synthesize

RATE = 44100


def effect(tone=None, length=0.5, **segment):
    return validate(
        {
            "format": "retro_sound_master",
            "version": 1,
            "volume": 1,
            "tones": {"a": {"source": "psg", **(tone or {})}},
            "channels": [
                {
                    "segments": [
                        {"start": 0, "length": length, "tone": "a", "pitch": 440, **segment}
                    ]
                }
            ],
        }
    )


def result(settings, sections=20):
    return analyze(synthesize(settings, RATE), sections)


def values(analysis, name):
    return [section[name] for section in analysis["sections"]]


@pytest.mark.parametrize("pitch", [30, 55, 110, 440, 987.77, 1318.51, 3951.07])
@pytest.mark.parametrize("duty", [10, 50])
def test_pitch(pitch, duty):
    for measured in values(result(effect({"duty": duty}, pitch=pitch)), "pitch_hz"):
        assert abs(1200 * math.log2(measured / pitch)) < 10


def test_pitch_of_sweep():
    analysis = result(effect(length=0.3, pitch={"points": [[0, 220], [0.3, 880]]}), 15)
    for index, measured in enumerate(values(analysis, "pitch_hz")[1:-1], 1):
        expected = 220 * 4 ** ((index + 0.5) / 15)
        assert abs(12 * math.log2(measured / expected)) < 0.5


def test_pitch_of_arpeggio():
    curve = {"points": [[0, "C5", "step"], [0.05, "G5", "step"]], "repeat": 0.1}
    notes = values(result(effect(length=0.4, pitch=curve), 8), "pitch_note")
    assert notes == ["C5", "G5"] * 4


@pytest.mark.parametrize("rate", [200, 1000, 8000, 22050])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_noise_has_no_pitch(rate, seed):
    noise = {"square_volume": 0, "noise_volume": 1, "noise_rate": rate, "noise_seed": seed}
    assert values(result(effect(noise)), "pitch_hz") == [None] * 20


@pytest.mark.parametrize("volume", [1, 0.5, 0.1])
def test_level(volume):
    # 幅50%の矩形波の実効値は、振幅と等しい
    for level in values(result(effect(volume=volume), 10), "level_db")[1:-1]:
        assert abs(level - 40 * math.log10(volume)) < 0.5


def test_brightness_follows_noise_rate():
    def brightness(rate):
        noise = {"square_volume": 0, "noise_volume": 1, "noise_rate": rate}
        return np.mean(values(result(effect(noise)), "brightness_hz"))

    assert brightness(1000) < brightness(4000) < brightness(16000)


def test_silence():
    settings = effect(length=0.1)
    second = {**settings["channels"][0]["segments"][0], "id": "s2", "start": 0.2}
    settings["channels"][0]["segments"].append(second)
    analysis = result({**settings, "duration": 0.5}, 5)
    gaps = [(item["start"], item["end"]) for item in analysis["silences"]]
    assert gaps == [pytest.approx((0.102, 0.2), abs=0.002), pytest.approx((0.302, 0.5), abs=0.002)]
    assert analysis["sections"][4] == {
        "time": 0.4,
        "level_db": None,
        "pitch_hz": None,
        "pitch_note": None,
        "brightness_hz": None,
    }


def test_only_silence():
    analysis = result(effect(volume=0))
    assert analysis["peak_db"] is None
    assert analysis["silences"] == [{"start": 0, "end": 0.5}]


def test_peak_and_clipping():
    samples = np.full(1000, 2.0)
    analysis = analyze(Sound(samples, RATE, 0.8), 1)
    assert analysis["peak_db"] == 6.0
    assert analysis["clipping"] is True
    assert analysis["safe_volume"] == 0.5656


# コマンド


@pytest.fixture
def example(run):
    import json

    from retro_sound_master.effect.reference import EXAMPLE

    assert run("create", "a.rsm.json", "--input", "-", stdin=json.dumps(EXAMPLE).encode())[0] == 0


def test_command(run, example, tmp_path):
    before = (tmp_path / "a.rsm.json").read_bytes()
    code, document = run("analyze", "a.rsm.json")
    assert code == 0
    assert len(document["result"]["sections"]) == 50
    assert document["result"]["duration"] == 0.35
    assert (tmp_path / "a.rsm.json").read_bytes() == before


def test_command_sections(run, example):
    def count(*options):
        return len(run("analyze", "a.rsm.json", *options)[1]["result"]["sections"])

    assert count("--sections", "7") == 7
    assert count("--interval", "0.05") == 7


def test_command_channel(run, example):
    result = run("analyze", "a.rsm.json", "--channel", "c2")[1]["result"]
    assert result["duration"] == 0.35
    assert values(result, "pitch_hz") == [None] * 50
    code, document = run("analyze", "a.rsm.json", "--channel", "c9")
    assert (code, document["errors"][0]["code"]) == (1, "unknown_reference")


@pytest.mark.parametrize(
    "options",
    [
        ["--sections", "0"],
        ["--sections", "1001"],
        ["--interval", "0.001"],
        ["--interval", "nan"],
        ["--sections", "5", "--interval", "0.1"],
    ],
)
def test_command_invalid_options(run, example, options):
    assert run("analyze", "a.rsm.json", *options)[0] == 2


@pytest.mark.parametrize(("start", "end"), [(2000, 200), (220, 1760), (400, 1600)])
def test_pitch_of_fast_sweep(start, end):
    analysis = result(effect(length=0.2, pitch={"points": [[0, start], [0.2, end]]}), 10)
    for index, measured in enumerate(values(analysis, "pitch_hz")[1:-1], 1):
        expected = start * (end / start) ** ((index + 0.5) / 10)
        assert abs(12 * math.log2(measured / expected)) < 0.5
