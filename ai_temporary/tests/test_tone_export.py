"""トーン JSON の書き出しを確かめる。"""

import json
from pathlib import Path

import numpy as np
import pytest
from retro_synth import render
from retro_synth.fields import SOURCES
from test_commands import codes
from test_tone_schema import VALIDATOR

from retro_sound_master.effect.document import resolve_tone, validate
from retro_sound_master.effect.synthesis import synthesize
from retro_sound_master.effect.tone_export import export_tone
from retro_sound_master.files.effect_file import format_json, load_effect

ROOT = Path(__file__).resolve().parents[2]
FILES = sorted([*ROOT.glob("ai_temporary/tests/references/*.rsm.json"), *ROOT.glob("Samples/*.rsm.json")])
SAMPLE = {"rate": 8000, "bits": 16, "data": "AAAAQAAAAMAAAABAAAAAwA=="}
FIXED = {"frequency": 200}


def effect(tone, **segment):
    base = {"start": 0, "length": 0.1, "tone": "音/色", "pitch": "A4"}
    return validate(
        {
            "format": "retro_sound_master",
            "version": 1,
            "tones": {"音/色": tone},
            "channels": [{"segments": [{**base, **segment}]}],
        }
    )


def exported(tone, **segment):
    document, warnings = export_tone(effect(tone, **segment), "音/色")
    VALIDATOR.validate(document)
    return document, [warning.code for warning in warnings]


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_every_tone_passes_schema(path):
    settings = load_effect(path)
    for name in settings["tones"]:
        VALIDATOR.validate(export_tone(settings, name)[0])


def test_files_cover_every_source():
    tones = [tone for path in FILES for tone in load_effect(path)["tones"].values()]
    assert {tone["source"] for tone in tones} == set(SOURCES)


@pytest.mark.parametrize("source", list(SOURCES))
def test_every_source_with_defaults(source):
    tone = {"source": source, "name": "鐘 Ver.2", "memo": "説明"}
    if source == "pcm":
        tone.update(sample=SAMPLE, root_pitch="A4")
    document, warnings = exported(tone)
    assert (document["pitch_mode"], warnings) == ("pitched", [])
    assert (document["name"], document["memo"]) == ("鐘 Ver.2", "説明")
    assert set(document["tone"]) == {"source", *SOURCES[source]}


@pytest.mark.parametrize(
    ("tone", "mode"),
    [
        ({"source": "psg", "square_volume": 0, "noise_volume": 1}, "unpitched"),
        ({"source": "psg", "square_volume": 0.1, "noise_volume": 1}, "pitched"),
        ({"source": "opl2", "operators": [FIXED, FIXED]}, "unpitched"),
        ({"source": "opl2", "operators": [FIXED, {}]}, "pitched"),
        ({"source": "opn", "operators": [FIXED] * 4}, "unpitched"),
        ({"source": "pcm", "sample": SAMPLE, "root_pitch": 220}, "pitched"),
    ],
)
def test_pitch_mode(tone, mode):
    assert exported(tone)[0]["pitch_mode"] == mode


@pytest.mark.parametrize(
    ("root", "speed"),
    [("A3", 2), (220, 2), ("A4", 1), ("C4", 1.68179283), (20, 22), (20000, 0.022)],
)
def test_sample_speed(root, speed):
    document, _ = exported({"source": "pcm", "sample": SAMPLE, "root_pitch": root})
    assert document["tone"]["a4_speed"] == speed
    assert document["tone"]["sample"] == SAMPLE
    assert document["tone"]["end"] == 0.001
    assert "root_pitch" not in document["tone"]


def test_name_falls_back_to_identifier():
    document, _ = exported({"source": "psg"})
    assert (document["version"], document["name"], document["memo"]) == (2, "音/色", "")


def test_unknown_pitch():
    document, warnings = exported({"source": "pcm", "sample": SAMPLE})
    assert (document["pitch_mode"], document["tone"]["a4_speed"]) == ("unknown", 1)
    assert warnings == ["unknown_pitch"]


def test_segment_override_is_excluded():
    document, warnings = exported({"source": "psg", "duty": 25}, duty=10)
    assert document["tone"]["duty"] == 25
    assert warnings == ["segment_override_excluded"]
    # 音程と音量の変化は、もともとトーンに含まれないため警告しない
    assert exported({"source": "psg"}, volume=0.5, pitch=300)[1] == []


@pytest.mark.parametrize("path", FILES[:24], ids=lambda path: path.name)
def test_exported_tone_makes_same_sound(path):
    settings = load_effect(path)
    for name, tone in settings["tones"].items():
        text = format_json(export_tone(settings, name)[0])
        sounds = [
            render(item, np.array([440.0]), np.array([1.0]), 2000, 44100, {})
            for item in (json.loads(text)["tone"], resolve_tone(tone))
        ]
        assert np.array_equal(*sounds)


def test_command(run, tmp_path):
    settings = effect({"source": "pcm", "sample": SAMPLE, "root_pitch": "A3"})
    path = tmp_path / "a.rsm.json"
    path.write_bytes(format_json(settings))
    before, sound = path.read_bytes(), synthesize(settings, 44100).samples
    arguments = ("export-tone", "a.rsm.json", "--tone", "音/色", "--output")
    assert run(*arguments, "voice", "--dry-run")[1]["result"]["saved"] is False
    assert list(tmp_path.iterdir()) == [path]
    code, document = run(*arguments, "voice")
    assert code == 0
    assert document["result"] == {
        "file": "voice.rtone.json",
        "tone": "音/色",
        "name": "音/色",
        "source": "pcm",
        "pitch_mode": "pitched",
        "saved": True,
    }
    content = (tmp_path / "voice.rtone.json").read_bytes()
    assert b"\r" not in content and not content.startswith(b"\xef\xbb\xbf")
    VALIDATOR.validate(json.loads(content))
    # 書き出しても、編集ファイルと音は変わらない
    assert path.read_bytes() == before
    assert np.array_equal(synthesize(load_effect(path), 44100).samples, sound)
    assert codes(run(*arguments, "voice")[1]) == ["file_exists"]
    assert run(*arguments, "voice", "--force")[0] == 0


def test_command_errors(run, tmp_path):
    (tmp_path / "a.rsm.json").write_bytes(format_json(effect({"source": "psg"})))
    command = ("export-tone", "a.rsm.json", "--output")
    code, document = run(*command, "x", "--tone", "none")
    assert (code, codes(document)) == (1, ["unknown_reference"])
    assert document["errors"][0]["allowed"] == ["音/色"]
    for output in ("x.json", ".rtone.json", "x.rsm.json"):
        assert run(*command, output, "--tone", "音/色")[0] == 2
    assert run(*command, "x")[0] == 2
