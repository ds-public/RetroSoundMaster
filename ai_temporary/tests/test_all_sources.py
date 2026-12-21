"""すべての音源を、検証・編集・取り込み・書き出しまで通して確かめる。"""

import base64
import io
import json
import wave

import numpy as np
import pytest
from retro_synth.fields import SOURCES
from retro_synth.sample import encode_sample

from retro_sound_master.effect.document import validate
from retro_sound_master.effect.editing import apply_operations, apply_values
from retro_sound_master.effect.synthesis import synthesize
from retro_sound_master.effect.templates import TEMPLATES
from retro_sound_master.effect.view import compare
from retro_sound_master.files.effect_file import format_json
from retro_sound_master.issues import SettingsError

SAMPLE = encode_sample(np.arange(-4000, 4000, dtype=np.int32) * 6, 8000, 16)


def effect(source="psg", tone=None, **segment):
    if source == "pcm":
        tone = {"sample": SAMPLE, **(tone or {})}
    item = {"start": 0, "length": 0.2, "tone": "a", "pitch": 440, **segment}
    return {
        "format": "retro_sound_master",
        "version": 1,
        "tones": {"a": {"source": source, **(tone or {})}},
        "channels": [{"id": "c1", "segments": [{"id": "s1", **item}]}],
    }


def codes(call):
    with pytest.raises(SettingsError) as caught:
        call()
    return [(issue.code, issue.details.get("path")) for issue in caught.value.issues]


# 検証


@pytest.mark.parametrize(
    ("source", "tone", "expected"),
    [
        ("opl2", {"operators": [{}]}, ("out_of_range", "tones.a.operators")),
        ("opl2", {"operators": [{}, {"wave": 4}]}, ("out_of_range", "tones.a.operators.2.wave")),
        ("opn", {"operators": [{"wave": 0}, {}, {}, {}]},
         ("unknown_field", "tones.a.operators.1.wave")),
        ("opl3", {"algorithm": 3}, ("out_of_range", "tones.a.algorithm")),
        ("dx7", {"algorithm": 0}, ("out_of_range", "tones.a.algorithm")),
        ("opl2", {"operators": [{"frequency": 100, "ratio": 1}, {}]},
         ("out_of_range", "tones.a.operators.1.frequency")),
        ("opl2", {"operators": [{"level": None}, {}]},
         ("invalid_type", "tones.a.operators.1.level")),
        ("opn", {"envelope": {}}, ("not_available_for_source", "tones.a.envelope")),
        ("wavetable", {"wave": [0] * 33}, ("out_of_range", "tones.a.wave")),
        ("wavetable", {"wave": [0] * 31 + [128]}, ("out_of_range", "tones.a.wave.32")),
        ("wavetable", {"wave": [0.5] * 32}, None),
        ("additive", {"harmonics": [{}] * 33}, ("out_of_range", "tones.a.harmonics")),
        ("additive", {"harmonics": []}, ("out_of_range", "tones.a.harmonics")),
        ("pcm", {"end": 2}, ("out_of_range", "tones.a.end")),
        ("pcm", {"loop": {"start": 0.5, "end": 0.4}}, ("out_of_range", "tones.a.loop")),
        ("pcm", {"reverse": 1}, ("invalid_type", "tones.a.reverse")),
        ("pcm", {"root_pitch": "H4"}, ("invalid_type", "tones.a.root_pitch")),
        ("pcm", {"a4_speed": 1}, ("unknown_field", "tones.a.a4_speed")),
        ("pcm", {"sample": {"rate": 8000}}, ("missing_field", "tones.a.sample.bits")),
        ("pcm", {"sample": {**SAMPLE, "data": "AAA"}}, ("out_of_range", "tones.a.sample.data")),
        ("pcm", {"sample": {**SAMPLE, "data": "あAAA"}}, ("out_of_range", "tones.a.sample.data")),
        ("pcm", {"sample": {**SAMPLE, "bits": []}}, ("out_of_range", "tones.a.sample.bits")),
        ("psg", {"root_pitch": 440}, ("not_available_for_source", "tones.a.root_pitch")),
    ],
)
def test_invalid_tone(source, tone, expected):
    found = codes(lambda: validate(effect(source, tone)))
    assert expected is None or expected in found


def test_pcm_requires_sample():
    settings = effect()
    settings["tones"]["a"] = {"source": "pcm"}
    assert codes(lambda: validate(settings)) == [("missing_field", "tones.a.sample")]


def test_segment_fields_depend_on_source():
    validate(effect("dx7", modulation=2, feedback={"points": [[0, 0], [0.1, 1]]}))
    validate(effect("additive", brightness=0.5))
    for source, name in [("additive", "duty"), ("wavetable", "brightness"), ("psg", "feedback")]:
        found = codes(lambda: validate(effect(source, **{name: 1})))
        assert found == [("not_available_for_source", f"s1.{name}")]


# 合成


@pytest.mark.parametrize("source", SOURCES)
def test_synthesis(source):
    sound = synthesize(validate(effect(source)), 44100)
    assert len(sound.samples) == 8820
    assert 0.2 < sound.peak < 0.7
    assert sound.samples[-1] == 0


def test_different_sources_in_one_channel():
    settings = effect()
    for number, source in enumerate(SOURCES):
        settings["tones"][source] = effect(source)["tones"]["a"]
        settings["channels"][0]["segments"].append(
            {"start": 0.2 + number * 0.1, "length": 0.1, "tone": source, "pitch": "A4"}
        )
    sound = synthesize(validate(settings), 44100)
    assert len(sound.samples) == 44100
    assert not sound.clipping


def test_root_pitch_changes_speed():
    def samples(**tone):
        return synthesize(validate(effect("pcm", tone)), 44100).samples

    assert np.array_equal(samples(), samples(root_pitch=440))
    assert not np.array_equal(samples(), samples(root_pitch="A3"))


def test_dx7_remaining_sound_is_faded():
    shape = {"times": [0, 0, 0, 0.05], "levels": [1, 1, 1, 1]}
    tone = {"operators": [{"envelope": shape}, *[{}] * 5]}
    settings = effect("dx7", tone)
    settings["duration"] = 0.5
    samples = synthesize(validate(settings), 44100).samples
    assert np.abs(np.diff(samples)).max() < 0.05


# 編集


def test_edit_operator():
    settings = validate(effect("opn"))
    edited = apply_values(settings, [("tones.a.operators.1.ratio", 3.5)])
    assert edited["tones"]["a"]["operators"] == [{"ratio": 3.5}, {}, {}, {}]
    assert compare(settings, edited)["changed"] == [
        {"path": "tones.a.operators.1.ratio", "before": 1, "after": 3.5}
    ]
    edited = apply_values(edited, [("tones.a.operators.2.envelope.decay", 0.3)])
    assert edited["tones"]["a"]["operators"][1] == {"envelope": {"decay": 0.3}}


def test_edit_harmonic():
    settings = validate(effect("additive"))
    edited = apply_values(settings, [("tones.a.harmonics.3.level", 0.5)])
    assert edited["tones"]["a"]["harmonics"] == [{}, {}, {"level": 0.5}]


@pytest.mark.parametrize(
    ("source", "path"),
    [
        ("opn", "tones.a.operators.5.ratio"),
        ("opn", "tones.a.operators.0.ratio"),
        ("opn", "tones.a.operators.x.ratio"),
        ("additive", "tones.a.harmonics.33.level"),
        ("pcm", "tones.a.reverse.x"),
    ],
)
def test_edit_invalid_position(source, path):
    settings = validate(effect(source))
    assert codes(lambda: apply_values(settings, [(path, 1)]))


def test_edit_loop():
    settings = validate(effect("pcm"))
    edited = apply_values(settings, [("tones.a.loop.start", 0.1)])
    assert edited["tones"]["a"]["loop"] == {"start": 0.1}


@pytest.mark.parametrize("source", [name for name in SOURCES if name != "pcm"])
def test_change_source(source):
    before = validate(effect("psg", {"duty": 25, "volume": 0.5, "memo": "m"}, duty=10, volume=0.8))
    edited = apply_values(before, [("tones.a.source", source)])
    if source == "psg":
        assert edited == before
        return
    assert edited["tones"]["a"] == {"source": source, "volume": 0.5, "memo": "m"}
    segment = edited["channels"][0]["segments"][0]
    assert "duty" not in segment and segment["volume"] == 0.8
    changes = compare(before, edited)
    assert changes["removed"] == ["tones.a.duty", "s1.duty"]
    assert changes["changed"] == [{"path": "tones.a.source", "before": "psg", "after": source}]


def test_change_source_to_pcm_is_rejected():
    settings = validate(effect())
    operation = {"op": "change_source", "tone": "a", "source": "pcm"}
    found = codes(lambda: apply_operations(settings, {"operations": [operation]}))
    assert found == [("missing_field", "tones.a.sample")]


@pytest.mark.parametrize(
    ("source", "template"),
    [(source, name) for source, names in TEMPLATES.items() for name in names],
)
def test_template(source, template):
    operation = {"op": "apply_template", "tone": "a", "template": template}
    edited = apply_operations(validate(effect(source)), {"operations": [operation]})
    assert synthesize(edited, 44100).peak > 0.1


def test_template_keeps_number_of_points():
    settings = validate(effect("wavetable", {"wave": [0] * 64}))
    operation = {"op": "apply_template", "tone": "a", "template": "saw"}
    edited = apply_operations(settings, {"operations": [operation]})
    assert len(edited["tones"]["a"]["wave"]) == 64


# 取り込み


def write_wav(path, values, rate=44100, width=2, channels=1):
    with wave.open(str(path), "wb") as file:
        file.setnchannels(channels)
        file.setsampwidth(width)
        file.setframerate(rate)
        file.writeframes(values)


@pytest.fixture
def effect_file(tmp_path):
    path = tmp_path / "a.rsm.json"
    path.write_bytes(format_json(validate(effect(duty=10))))
    return path


IMPORT = ("import-sample", "a.rsm.json", "--input", "in.wav", "--tone")


def test_import_new_tone(run, effect_file, tmp_path):
    values = np.array([[100, 200], [-100, -300]], dtype="<i2").repeat(4410, axis=0)
    write_wav(tmp_path / "in.wav", values.tobytes(), channels=2)
    code, document = run(*IMPORT, "voice")
    assert code == 0
    assert document["result"]["added"] == ["tones.voice"]
    assert document["result"]["sample"] == {
        "rate": 44100,
        "bits": 16,
        "duration": 0.2,
        "data_omitted": True,
    }
    sample = json.loads(effect_file.read_bytes())["tones"]["voice"]["sample"]
    expected = encode_sample(np.array([150, -200], dtype=np.int32).repeat(4410), 44100, 16)
    assert sample == expected


@pytest.mark.parametrize("width", [1, 3])
def test_import_bit_depth(run, effect_file, tmp_path, width):
    data = bytes(range(240)) * 10
    write_wav(tmp_path / "in.wav", data, width=width)
    assert run(*IMPORT, "voice")[0] == 0
    sample = json.loads(effect_file.read_bytes())["tones"]["voice"]["sample"]
    assert base64.b64decode(sample["data"]) == data


def test_import_replaces_source(run, effect_file, tmp_path):
    write_wav(tmp_path / "in.wav", bytes(8820))
    code, document = run(*IMPORT, "a")
    assert (code, document["errors"][0]["code"]) == (1, "not_available_for_source")
    code, document = run(*IMPORT, "a", "--replace-source")
    assert code == 0
    assert document["result"]["removed"] == ["s1.duty"]


def test_import_replaces_sample(run, effect_file, tmp_path):
    write_wav(tmp_path / "in.wav", bytes(88200))
    run(*IMPORT, "voice")
    run("edit", "a.rsm.json", "--set", "tones.voice.start=0.9", "--set", "tones.voice.volume=0.5")
    write_wav(tmp_path / "in.wav", bytes(4410))
    code, document = run(*IMPORT, "voice")
    assert code == 0
    tone = json.loads(effect_file.read_bytes())["tones"]["voice"]
    assert "start" not in tone and tone["volume"] == 0.5
    assert len(json.dumps(document)) < 2000


def test_import_range_and_limit(run, effect_file, tmp_path):
    write_wav(tmp_path / "in.wav", bytes(2 * 8000 * 11), rate=8000)
    code, document = run(*IMPORT, "voice")
    assert (code, document["errors"][0]["code"]) == (1, "out_of_range")
    code, document = run(*IMPORT, "voice", "--from", "10.5", "--to", "12")
    assert document["result"]["sample"]["duration"] == 0.5
    assert run(*IMPORT, "voice", "--from", "11")[0] == 1
    assert run(*IMPORT, "voice", "--from", "nan")[0] == 2


@pytest.mark.parametrize("content", [b"", b"RIFF", b"x" * 100])
def test_import_invalid_file(run, effect_file, tmp_path, content):
    (tmp_path / "in.wav").write_bytes(content)
    before = effect_file.read_bytes()
    code, document = run(*IMPORT, "voice")
    assert (code, document["errors"][0]["code"]) == (1, "invalid_audio")
    assert effect_file.read_bytes() == before


def test_import_unsupported_wav(run, effect_file, tmp_path):
    write_wav(tmp_path / "in.wav", bytes(8000), width=4)
    assert run(*IMPORT, "voice")[1]["errors"][0]["value"] == 32
    write_wav(tmp_path / "in.wav", bytes(8000), rate=1000)
    assert run(*IMPORT, "voice")[1]["errors"][0]["value"] == 1000
    write_wav(tmp_path / "in.wav", b"")
    assert run(*IMPORT, "voice")[1]["errors"][0]["code"] == "out_of_range"


def test_show_omits_samples(run, tmp_path):
    (tmp_path / "a.rsm.json").write_bytes(format_json(validate(effect("pcm"))))
    shown = run("show", "a.rsm.json")[1]["result"]["settings"]["tones"]["a"]
    assert shown["sample"] == {"rate": 8000, "bits": 16, "duration": 1, "data_omitted": True}
    shown = run("show", "a.rsm.json", "--target", "tones.a")[1]["result"]["value"]
    assert "data" not in shown["sample"] and shown["root_pitch"] is None
    shown = run("show", "a.rsm.json", "--include-samples")[1]["result"]["settings"]
    assert shown["tones"]["a"]["sample"] == SAMPLE


def test_show_operator(run, tmp_path):
    (tmp_path / "a.rsm.json").write_bytes(format_json(validate(effect("opn"))))
    shown = run("show", "a.rsm.json", "--target", "tones.a.operators.4.level")
    assert shown[1]["result"]["value"] == 1


@pytest.mark.parametrize("source", SOURCES)
def test_render_every_source(run, tmp_path, source):
    (tmp_path / "a.rsm.json").write_bytes(format_json(validate(effect(source))))
    assert run("render", "a.rsm.json", "--output", "a.wav")[0] == 0
    with wave.open(io.BytesIO((tmp_path / "a.wav").read_bytes())) as file:
        assert file.getnframes() == 8820
