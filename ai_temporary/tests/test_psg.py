"""PSG・SSG の音を数値の基準で確かめる。基準は documents/10-Quality.md に示す。"""

import numpy as np
import pytest

from retro_synth import render
from retro_synth.fields import with_defaults

RATES = [22050, 44100, 48000]


def tone(**settings):
    return with_defaults({"source": "psg", **settings})


NOISE = {"square_volume": 0, "noise_volume": 1}


def spectrum(samples):
    """1秒ぶんの波形から、1 Hz ごとの振幅を返す。"""
    return np.abs(np.fft.rfft(samples)) * 2 / len(samples)


@pytest.mark.parametrize("rate", RATES)
@pytest.mark.parametrize("pitch", [110, 987, 2093, 4000])
@pytest.mark.parametrize("duty", [10, 50])
def test_aliasing(rate, pitch, duty):
    levels = spectrum(render(tone(duty=duty), pitch, 1, 2 * rate, rate)[rate // 2 :][:rate])
    harmonics = np.arange(pitch, rate // 2 + 1, pitch)
    unwanted = levels.copy()
    # 1 Hz 刻みなので、倍音は1点だけに現れる
    unwanted[harmonics] = 0
    assert 20 * np.log10(unwanted.max() / levels.max()) < -40


@pytest.mark.parametrize("pitch", [55.0, 440.0, 1318.51, 3951.07])
def test_pitch(pitch):
    rate = 44100
    samples = render(tone(), pitch, 1, 2 * rate, rate)[rate // 2 :]
    window = np.hanning(rate)
    # 0.5秒離れた2か所の位相の差から、周波数を細かく求める
    step = rate // 2
    basis = np.exp(-2j * np.pi * pitch * np.arange(rate) / rate) * window
    first, second = np.vdot(samples[:rate], basis), np.vdot(samples[step:][:rate], basis)
    expected = 2 * np.pi * pitch * step / rate
    error = np.angle(np.conj(second) * first * np.exp(-1j * expected))
    measured = pitch + error / (2 * np.pi * step / rate)
    assert abs(1200 * np.log2(measured / pitch)) < 3


@pytest.mark.parametrize("volume", [1, 0.5, 0.1])
def test_volume_is_squared(volume):
    rate = 44100
    fundamental = spectrum(render(tone(), 441, volume, rate, rate))[441]
    expected = 4 / np.pi * volume**2
    assert abs(20 * np.log10(fundamental / expected)) < 0.5


@pytest.mark.parametrize("duty", [1, 25, 50, 90])
def test_square_has_no_offset(duty):
    samples = render(tone(duty=duty), 441, 1, 44100, 44100)
    assert abs(samples.mean()) < 0.005


def test_envelope():
    rate = 10000
    settings = {"attack": 0.1, "decay": 0.1, "sustain": 0.5, "release": 0.2}
    samples = render(tone(envelope=settings), 1000, 1, 5000, rate)
    assert len(samples) == 7000

    def level(time):
        # 1周期ぶんの実効値から、エンベロープの値に戻す
        part = samples[int(time * rate) - 5 :][:10]
        reference = render(tone(), 1000, 1, 5000, rate)[int(time * rate) - 5 :][:10]
        return np.sqrt(np.sqrt(np.mean(part**2) / np.mean(reference**2)))

    for time, expected in [(0.05, 0.5), (0.15, 0.75), (0.4, 0.5)]:
        assert level(time) == pytest.approx(expected, abs=0.02)


def test_release_starts_from_current_value():
    rate = 10000
    settings = {"attack": 1, "decay": 0, "sustain": 1, "release": 0.1}
    samples = render(tone(envelope=settings), 1000, 1, 5000, rate)
    # 立ち上がりの途中（0.5）で終わるので、振幅は0.25付近から下がる
    assert np.abs(samples[4950:5000]).max() == pytest.approx(0.25, abs=0.05)
    assert np.abs(samples[5000:5050]).max() < 0.3
    assert np.abs(samples[-20:]).max() < 0.001


def test_noise_is_reproducible():
    first = render(tone(**NOISE), 440, 1, 4410, 44100)
    assert np.array_equal(first, render(tone(**NOISE), 440, 1, 4410, 44100))
    assert not np.array_equal(
        first, render(tone(**NOISE, noise_seed=2), 440, 1, 4410, 44100)
    )


def test_short_noise_repeats():
    # 1秒に100回ちょうど繰り返す速さにする
    samples = render(tone(**NOISE, noise_type="short", noise_rate=9300), 440, 1, 44100, 44100)
    assert np.allclose(samples[4410:8820], samples[8820:13230], atol=1e-9)
    normal = render(tone(**NOISE, noise_rate=9300), 440, 1, 44100, 44100)
    assert not np.allclose(normal[4410:8820], normal[8820:13230], atol=0.1)


def test_noise_ignores_pitch():
    low = render(tone(**NOISE), 100, 1, 4410, 44100)
    assert np.array_equal(low, render(tone(**NOISE), 5000, 1, 4410, 44100))


def test_mixture_stays_within_one():
    # 帯域の制限で段差の前後に生じるわずかな行き過ぎは、音割れの判定で扱う
    samples = render(tone(noise_volume=1), 440, 1, 44100, 44100)
    assert np.abs(samples).max() < 1.25


def test_vibrato_and_tremolo():
    shake = {"rate": 5, "depth": 12, "delay": 0.5, "shape": "square"}
    samples = render(tone(vibrato=shake), 1000, 1, 44100, 44100)
    # 開始前は元の音程、開始後は1オクターブ上から始まる
    assert spectrum(samples[:4410]).argmax() * 10 == 1000
    assert spectrum(samples[22050:26460]).argmax() * 10 == 2000
    shake = {"rate": 5, "depth": 1, "delay": 0, "shape": "sine"}
    samples = render(tone(tremolo=shake), 1000, 1, 44100, 44100)
    assert np.abs(samples[4380:4440]).max() < 0.001


@pytest.mark.parametrize(
    "arguments",
    [
        {"pitch": 10},
        {"volume": 1.5},
        {"length": 0},
        {"overrides": {"duty": 0}},
        {"overrides": {"brightness": 1}},
        {"pitch": float("nan")},
    ],
)
def test_invalid_input(arguments):
    valid = {"pitch": 440, "volume": 1, "length": 100, "sample_rate": 44100}
    with pytest.raises(ValueError):
        render(tone(), **{**valid, **arguments})


def test_controls_can_change_over_time():
    pitch = np.geomspace(500, 2000, 22050)
    samples = render(tone(), pitch, 1, 22050, 44100, {"duty": np.linspace(10, 50, 22050)})
    crossings = np.flatnonzero((samples[:-1] < 0) & (samples[1:] >= 0))
    assert 44100 / np.diff(crossings)[-5:].mean() == pytest.approx(2000, rel=0.02)
