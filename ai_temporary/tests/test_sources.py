"""PSG・SSG 以外の音源の音を、数値の基準で確かめる。"""

import base64
import json
import math
import re
from importlib.resources import files

import numpy as np
import pytest
from jsonschema import Draft202012Validator
from retro_synth import release_time, render
from retro_synth.algorithms import algorithm_numbers, find_algorithm
from retro_synth.fields import FM_SOURCES, SOURCES, check_tone, with_defaults
from retro_synth.fm import _Renderer
from retro_synth.sample import decode_integers, encode_sample, sample_duration

from retro_sound_master.effect.analysis import estimate_pitch

RATES = [22050, 44100, 48000]
SAW_WAVE = [127 - 8 * index for index in range(32)]
SAW_HARMONICS = [{"level": 1 / number} for number in range(1, 33)]


def sample(values, rate=44100, bits=16):
    limit = 2 ** (bits - 1) - 1
    return encode_sample(np.rint(np.asarray(values) * limit).astype(np.int32), rate, bits)


def tone(source, **settings):
    if source == "pcm" and "sample" not in settings:
        time = np.arange(44100) / 44100
        settings["sample"] = sample(0.9 * np.sin(2 * np.pi * 440 * time))
    return with_defaults({"source": source, **settings})


def spectrum(samples):
    """1秒ぶんの波形から、1 Hz ごとの振幅を返す。"""
    return np.abs(np.fft.rfft(samples)) * 2 / len(samples)


def steady(settings, pitch, rate=44100, **overrides):
    """安定した部分の1秒間を返す。"""
    return render(settings, pitch, 1, 2 * rate, rate, overrides)[rate // 2 :][:rate]


# 定義


@pytest.mark.parametrize("source", SOURCES)
def test_default_tone_matches_schema(source):
    text = files("retro_synth").joinpath("schema/retro_tone.schema.json").read_text("utf-8")
    settings = tone(source)
    check_tone(settings)
    Draft202012Validator(json.loads(text)).validate(
        {
            "format": "retro_tone",
            "version": 1,
            "name": "a",
            "reference": {"note": "A4", "frequency": 440},
            "pitch_mode": "pitched",
            "tone": settings,
        }
    )


def test_algorithms_match_document(project_root):
    text = (project_root / "documents/04-EditFormat.md").read_text("utf-8")
    section = text[text.index("## FM の接続方法") : text.index("## OPL 系の波形")]
    tables = [
        re.findall(r"^\| (\d+) \| (.+?) \| (.+?) \| (.+?) \|$", part, re.M)
        for part in section.split("\n### ")[1:]
    ]
    keys = [("opl2", 2), ("opl3", 4), ("opn", 4), ("dx7", 6)]
    assert [len(table) for table in tables] == [2, 4, 8, 32]
    for (source, count), table in zip(keys, tables):
        assert [int(row[0]) for row in table] == list(algorithm_numbers(source, count))
        for number, links, carriers, feedback in table:
            algorithm = find_algorithm(source, count, int(number))
            expected = {
                (int(start), int(end))
                for sources, end in re.findall(r"([\d＋]+)→(\d)", links)
                for start in sources.split("＋")
            }
            actual = {
                (start, end)
                for end, sources in algorithm.modulators.items()
                for start in sources
            }
            assert actual == expected
            assert list(algorithm.carriers) == [int(n) for n in carriers.split("、")]
            target = int(feedback[0])
            origin = re.search(r"（(\d)の出力", feedback)
            assert algorithm.feedback == (int(origin[1]) if origin else target, target)


@pytest.mark.parametrize("source", SOURCES)
def test_incomplete_tone_is_rejected(source):
    settings = tone(source)
    del settings["volume"]
    with pytest.raises(ValueError):
        render(settings, 440, 1, 100, 44100)


# すべての音源に共通


@pytest.mark.parametrize("rate", RATES)
@pytest.mark.parametrize("pitch", [55, 440, 2000, 4000])
@pytest.mark.parametrize("source", SOURCES)
def test_pitch_and_peak(source, pitch, rate):
    samples = steady(tone(source), pitch, rate)
    if source == "pcm":
        # 速く再生すると素材が終わるため、先頭を調べる
        samples = render(tone(source), pitch, 1, rate, rate)[: rate // 10]
    # 初期値の音は、矩形波でなければどれも正弦波に近い
    if source != "psg":
        assert 0.85 < np.abs(samples).max() < 1.02
    measured = estimate_pitch(samples, len(samples) // 2, rate)
    assert abs(1200 * math.log2(measured / pitch)) < 3


@pytest.mark.parametrize("rate", RATES)
@pytest.mark.parametrize("pitch", [110, 987, 2093, 4000])
@pytest.mark.parametrize(
    "settings",
    [tone("wavetable", wave=SAW_WAVE), tone("additive", harmonics=SAW_HARMONICS)],
    ids=["wavetable", "additive"],
)
def test_aliasing(settings, pitch, rate):
    levels = spectrum(steady(settings, pitch, rate))
    unwanted = levels.copy()
    unwanted[np.arange(0, rate // 2 + 1, pitch)] = 0
    assert 20 * math.log10(unwanted.max() / levels.max()) < -40


@pytest.mark.parametrize("source", [*FM_SOURCES, "additive", "pcm"])
def test_sweep_has_no_click(source):
    """正弦波で確かめる。PSG と波形メモリには、もともと段差がある。"""
    samples = render(tone(source), np.geomspace(300, 900, 8820), 1, 8820, 44100)
    # 900 Hz の正弦波で、隣り合う標本の差がとりうる最大値
    assert np.abs(np.diff(samples)).max() < 2 * math.pi * 900 / 44100 * 1.02


@pytest.mark.parametrize("source", SOURCES)
def test_vibrato(source):
    shake = {"rate": 5, "depth": 12, "shape": "square"}
    samples = render(tone(source, vibrato=shake), 500, 1, 4410, 44100)
    assert estimate_pitch(samples, 2205, 44100) == pytest.approx(1000, rel=0.01)


# FM


def fm(source="opn", algorithm=None, operators=None, **settings):
    if algorithm is not None:
        settings["algorithm"] = algorithm
    if operators is not None:
        settings["operators"] = operators
    return tone(source, **settings)


def bessel(order, index):
    angles = (np.arange(4096) + 0.5) * math.pi / 4096
    return np.cos(order * angles - index * np.sin(angles)).mean()


def test_modulation_index():
    # 変調指数が1になる強さで、理論どおりの成分が現れること
    level = math.sqrt(1 / (4 * math.pi))
    settings = fm("opl2", 0, [{"level": level}, {"ratio": 4}])
    levels = spectrum(steady(settings, 500))
    for order in (0, 1, 2):
        assert levels[2000 + 500 * order] == pytest.approx(abs(bessel(order, 1)), abs=0.005)


def test_modulation_override_is_linear():
    level = math.sqrt(1 / (4 * math.pi))
    settings = fm("opl2", 0, [{"level": level}, {"ratio": 4}])
    levels = spectrum(steady(settings, 500, modulation=2))
    assert levels[2000] == pytest.approx(abs(bessel(0, 2)), abs=0.005)


def test_feedback_creates_harmonics():
    plain = spectrum(steady(fm("opl2", 1), 500))
    bright = spectrum(steady(fm("opl2", 1, feedback=0.4), 500))
    assert plain[1000] < 0.001 < 0.05 < bright[1000]


@pytest.mark.parametrize("rate", RATES)
def test_feedback_is_similar_at_every_rate(rate):
    def harmonics(rate):
        levels = spectrum(steady(fm("opn", 7, feedback=0.4), 500, rate))
        return levels[[500, 1000, 1500, 2000]]

    assert np.allclose(harmonics(rate), harmonics(48000), atol=0.02)


@pytest.mark.parametrize("algorithm", [1, 4, 6])
def test_feedback_loop_is_consistent(algorithm):
    """1標本ずつ求めた出力が、接続どおりに計算し直した値と一致すること。"""
    settings = fm("dx7", algorithm, [{"level": 0.5, "ratio": n} for n in range(1, 7)])
    count = 2000
    controls = {"modulation": np.full(count, 0.8), "feedback": np.full(count, 0.5)}
    connections = find_algorithm("dx7", 6, algorithm)
    renderer = _Renderer(settings, connections, np.full(count, 300.0), controls, count, 44100)
    outputs = {number: renderer.output(number) for number in range(1, 7)}
    origin, target = connections.feedback
    for number in range(1, 7):
        phase = number * 300 * np.arange(count) / 44100
        for modulator in connections.modulators.get(number, ()):
            phase = phase + 0.8 * 2 * outputs[modulator]
        if number == target:
            delayed = np.concatenate([[0, 0], outputs[origin]])
            phase = phase + 0.25 * 2 * (delayed[1:-1] + delayed[:-2]) / 2
        expected = 0.25 * np.sin(2 * np.pi * phase)
        assert np.allclose(outputs[number], expected, atol=1e-5)


@pytest.mark.parametrize("source", FM_SOURCES)
def test_every_algorithm(source):
    count = len(tone(source)["operators"])
    for number in algorithm_numbers(source, count):
        operators = [{"level": 0.4} for _ in range(count)]
        settings = fm(source, number, operators, feedback=0.5)
        samples = render(settings, 440, 1, 2000, 44100)
        assert 0.1 < np.abs(samples).max() <= 1.02


@pytest.mark.parametrize("wave", range(8))
@pytest.mark.parametrize("feedback", [0, 0.3])
def test_waves(wave, feedback):
    settings = fm("opl3", 1, [{"wave": wave}, {"level": 0}], feedback=feedback)
    samples = steady(settings, 443)
    assert 0.5 < np.abs(samples).max() <= 1.02
    if not feedback:
        assert abs(samples.mean()) < 0.01


def test_fixed_frequency_ignores_pitch():
    settings = fm("opn", 7, [{"frequency": 700}, {"level": 0}, {"level": 0}, {"level": 0}])
    for pitch in (200, 900):
        assert spectrum(steady(settings, pitch)).argmax() == 700


def test_detune():
    settings = fm("opl2", 1, [{"detune": 100}, {"level": 0}])
    measured = estimate_pitch(steady(settings, 440), 22050, 44100)
    assert 1200 * math.log2(measured / 440) == pytest.approx(100, abs=1)


def level_at(samples, time, rate=44100):
    """振幅を、0〜1のエンベロープの値に戻す。"""
    part = samples[round(time * rate) - 110 :][:220]
    return math.sqrt(np.sqrt(np.mean(part**2) * 2))


def test_opn_sustain_decay():
    shape = {"decay": 0.1, "sustain": 0.8, "sustain_decay": 0.4, "release": 0.1}
    operators = [{"level": 0}, {"level": 0}, {"level": 0}, {"envelope": shape}]
    samples = render(fm("opn", 0, operators), 4000, 1, 13230, 44100)
    for time, expected in [(0.05, 0.9), (0.2, 0.6), (0.29, 0.42), (0.35, 0.2)]:
        assert level_at(samples, time) == pytest.approx(expected, abs=0.02)


def test_dx7_envelope():
    shape = {"times": [0.1, 0.1, 0.1, 0.1], "levels": [1, 0.5, 0.8, 0.2]}
    operators = [{"envelope": shape}, *[{"level": 0}] * 5]
    settings = fm("dx7", 1, operators)
    assert release_time(settings) == pytest.approx(0.1)
    samples = render(settings, 4000, 1, 22050, 44100)
    for time, expected in [(0.05, 0.6), (0.15, 0.75), (0.25, 0.65), (0.4, 0.8), (0.55, 0.5)]:
        assert level_at(samples, time) == pytest.approx(expected, abs=0.02)


def test_release_time_uses_carriers_only():
    long = {"envelope": {"release": 5}}
    short = {"envelope": {"release": 0.1}}
    assert release_time(fm("opl2", 0, [long, short])) == 0.1
    assert release_time(fm("opl2", 1, [long, short])) == 5


# 加算合成


def test_harmonic_levels():
    harmonics = [{"level": 0.5}, {"level": 0.25}, {"ratio": 5.5, "level": 0.1}]
    levels = spectrum(steady(tone("additive", harmonics=harmonics), 400))
    assert levels[[400, 800, 2200]] == pytest.approx([0.5, 0.25, 0.1], abs=0.001)


@pytest.mark.parametrize("brightness", [0, 0.5, 2])
def test_brightness(brightness):
    settings = tone("additive", harmonics=[{"level": 0.1}] * 4)
    levels = spectrum(steady(settings, 400, brightness=brightness))[[400, 800, 1600]]
    assert levels == pytest.approx([0.1, 0.1 * brightness, 0.1 * brightness**2], abs=0.001)


def test_harmonic_decay():
    settings = tone("additive", harmonics=[{"level": 0}, {"level": 1, "decay": 0.5}])
    samples = render(settings, 2000, 1, 44100, 44100)
    assert level_at(samples, 0.25) == pytest.approx(0.5, abs=0.01)
    assert not samples[22100:].any()


# 波形メモリ


@pytest.mark.parametrize("count", [16, 32, 64, 128])
def test_wave_offset_is_removed(count):
    samples = steady(tone("wavetable", wave=[127] * (count - 2) + [-128] * 2), 441)
    assert abs(samples.mean()) < 0.001
    assert np.abs(samples).max() < 1.25


def test_wave_shape():
    # 低い音では、指定した階段状の波形がほぼそのまま現れる
    samples = render(tone("wavetable", wave=[100] * 8 + [-100] * 8), 50, 1, 882, 44100)
    assert samples[220] == pytest.approx(100 / 128, abs=0.02)
    assert samples[660] == pytest.approx(-100 / 128, abs=0.02)


# PCM


NOISE = np.random.RandomState(1).uniform(-0.5, 0.5, 4410)


@pytest.mark.parametrize("bits", [8, 16, 24])
def test_sample_data(bits):
    limit = 2 ** (bits - 1)
    values = np.array([0, 1, -1, limit - 1, -limit, 5], dtype=np.int32)
    encoded = encode_sample(values, 8000, bits)
    assert np.array_equal(decode_integers(base64.b64decode(encoded["data"]), bits), values)
    assert sample_duration(encoded) == 0.0008


def test_original_speed_keeps_sample():
    samples = render(tone("pcm", sample=sample(NOISE)), 440, 1, 8820, 44100)
    assert np.allclose(samples[:4300], NOISE[:4300], atol=1e-3)
    assert not samples[4410:].any()


def test_a4_speed():
    time = np.arange(44100) / 44100
    source = sample(np.sin(2 * np.pi * 220 * time))
    settings = tone("pcm", sample=source, a4_speed=2)
    assert estimate_pitch(render(settings, 440, 1, 8820, 44100), 4410, 44100) == pytest.approx(
        440, rel=0.001
    )


def test_fast_playback_does_not_alias():
    time = np.arange(44100) / 44100
    # 4倍の速さでは40000 Hz になり、本来は聞こえない成分
    source = sample(0.5 * np.sin(2 * np.pi * 10000 * time))
    samples = render(tone("pcm", sample=source), 1760, 1, 8820, 44100)
    assert np.abs(samples[100:8000]).max() < 0.005


def test_range_and_reverse():
    ramp = np.linspace(-0.5, 0.5, 4410)
    settings = tone("pcm", sample=sample(ramp), start=0.02, end=0.08)
    samples = render(settings, 440, 1, 4410, 44100)
    assert samples[10] == pytest.approx(ramp[892], abs=1e-3)
    assert not samples[2646:].any()
    settings["reverse"] = True
    samples = render(settings, 440, 1, 4410, 44100)
    assert samples[10] == pytest.approx(ramp[3517], abs=1e-3)


@pytest.mark.parametrize("reverse", [False, True])
def test_loop(reverse):
    # 1周期がちょうど100標本の正弦波を、3周期ぶん繰り返す
    wave = 0.5 * np.sin(2 * np.pi * np.arange(4410) / 100)
    loop = {"start": 1000 / 44100, "end": 1300 / 44100}
    settings = tone("pcm", sample=sample(wave), loop=loop, reverse=reverse)
    samples = render(settings, 440, 1, 44100, 44100)
    expected = 0.5 * 2 * math.pi / 100 * 1.02
    assert np.abs(np.diff(samples)).max() < expected
    assert np.abs(samples[-200:]).max() == pytest.approx(0.5, abs=0.01)


def test_very_short_sample_and_loop():
    short = sample([0.5, -0.5], 4000)
    settings = tone("pcm", sample=short, loop={"start": 0, "end": 0.0001})
    assert np.isfinite(render(settings, 20000, 1, 1000, 22050)).all()


@pytest.mark.parametrize(
    "settings",
    [
        {"start": 0.5, "end": 0.5},
        {"end": 2},
        {"start": 0.5, "loop": {"start": 0.4, "end": 0.6}},
        {"loop": {"start": 0.6, "end": 0.6}},
        {"a4_speed": 0},
    ],
)
def test_invalid_range(settings):
    with pytest.raises(ValueError):
        render(tone("pcm", **settings), 440, 1, 100, 44100)
