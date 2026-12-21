"""コマンドの動作と、ファイルの保護を確かめる。"""

import json
import os
import subprocess
import sys
import wave

import pytest

from retro_sound_master.files import storage
from retro_sound_master.files.effect_file import format_json, parse_json
from retro_sound_master.issues import SettingsError

SETTINGS = {
    "format": "retro_sound_master",
    "version": 1,
    "memo": "試験",
    "tones": {"lead": {"source": "psg", "duty": 25}},
    "channels": [
        {
            "id": "c1",
            "segments": [
                {"id": "s1", "start": 0, "length": 0.1, "tone": "lead", "pitch": "A4"},
                {
                    "id": "s2",
                    "start": 0.1,
                    "length": 0.2,
                    "tone": "lead",
                    "pitch": "A5",
                    "volume": {"points": [[0, 1], [0.2, 0]]},
                },
            ],
        }
    ],
}


@pytest.fixture
def effect_file(tmp_path):
    path = tmp_path / "a.rsm.json"
    path.write_bytes(format_json(SETTINGS))
    return path


def codes(document):
    return [error["code"] for error in document["errors"]]


def leftovers(folder):
    return [path.name for path in folder.iterdir() if path.suffix == ".tmp"]


# create


def test_create(run, tmp_path):
    # PowerShell が付けることのある BOM も受け付ける
    (tmp_path / "in.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(SETTINGS).encode())
    code, document = run("create", "a.rsm.json", "--input", "in.json")
    assert code == 0
    assert document["result"]["channels"] == {"c1": ["s1", "s2"]}
    assert document["result"]["duration"] == 0.3
    content = (tmp_path / "a.rsm.json").read_bytes()
    assert json.loads(content) == SETTINGS
    assert "試験".encode() in content
    assert b"\r" not in content and not content.startswith(b"\xef\xbb\xbf")
    assert b"[ 0.2, 0 ]" in content


def test_create_from_standard_input(run, tmp_path):
    code, _ = run("create", "a.rsm.json", "--input", "-", stdin=json.dumps(SETTINGS).encode())
    assert code == 0
    assert json.loads((tmp_path / "a.rsm.json").read_bytes()) == SETTINGS


def test_create_without_input(run):
    assert run("create", "a.rsm.json")[0] == 0
    assert run("check", "a.rsm.json")[1]["result"]["channels"] == {"c1": []}
    code, document = run("render", "a.rsm.json", "--output", "a.wav")
    assert (code, codes(document)) == (1, ["missing_field"])


def test_create_rejects_invalid_settings(run, tmp_path):
    source = json.dumps({**SETTINGS, "volume": 2}).encode()
    code, document = run("create", "a.rsm.json", "--input", "-", stdin=source)
    assert (code, codes(document)) == (1, ["out_of_range"])
    assert document["errors"][0]["allowed"] == {"min": 0, "max": 1}
    assert list(tmp_path.iterdir()) == []


def test_create_requires_extension(run):
    assert run("create", "a.json")[0] == 2


# check と show


def test_check_does_not_change_file(run, effect_file):
    before = effect_file.read_bytes()
    assert run("check", "a.rsm.json")[0] == 0
    assert effect_file.read_bytes() == before


def test_show(run, effect_file):
    assert run("show", "a.rsm.json")[1]["result"]["settings"] == SETTINGS


@pytest.mark.parametrize(
    ("target", "value"),
    [
        ("volume", 0.7),
        ("c1.volume", 1),
        ("s2.pitch", "A5"),
        ("s1.duty", 25),
        ("tones.lead.envelope.sustain", 1),
        ("duration", 0.3),
    ],
)
def test_show_target(run, effect_file, target, value):
    assert run("show", "a.rsm.json", "--target", target)[1]["result"]["value"] == value


def test_show_unknown_target(run, effect_file):
    code, document = run("show", "a.rsm.json", "--target", "s9.pitch")
    assert (code, codes(document)) == (1, ["unknown_reference"])


# edit


def test_edit(run, effect_file):
    code, document = run("edit", "a.rsm.json", "--set", "s2.volume=0.5", "--set", "s2.pitch=G6")
    assert code == 0
    assert document["result"]["changed"] == [
        {"path": "s2.pitch", "before": "A5", "after": "G6"},
        {"path": "s2.volume", "before": {"points": [[0, 1], [0.2, 0]]}, "after": 0.5},
    ]
    saved = json.loads(effect_file.read_bytes())
    expected = json.loads(json.dumps(SETTINGS))
    expected["channels"][0]["segments"][1].update(volume=0.5, pitch="G6")
    assert saved == expected


def test_edit_with_operations(run, effect_file, tmp_path):
    operations = {"operations": [{"op": "remove", "id": "s1"}]}
    (tmp_path / "op.json").write_text(json.dumps(operations), "utf-8")
    code, document = run("edit", "a.rsm.json", "--operations", "op.json")
    assert (code, document["result"]["removed"]) == (0, ["s1"])


def test_edit_to_another_file(run, effect_file, tmp_path):
    before = effect_file.read_bytes()
    arguments = ("edit", "a.rsm.json", "--set", "volume=0.5", "--output", "b.rsm.json")
    assert run(*arguments)[0] == 0
    assert effect_file.read_bytes() == before
    assert json.loads((tmp_path / "b.rsm.json").read_bytes())["volume"] == 0.5
    assert codes(run(*arguments)[1]) == ["file_exists"]
    assert run(*arguments, "--force")[0] == 0


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["--set", "volume"],
        ["--set", "=1"],
        ["--set", "s1.volume={points:[[0,1]]}"],
        ["--set", "volume=1", "--operations", "x.json"],
        ["--set", "volume=1", "--output", "b.json"],
    ],
)
def test_edit_invalid_arguments(run, effect_file, arguments):
    assert run("edit", "a.rsm.json", *arguments)[0] == 2


def test_failed_edit_keeps_file(run, effect_file):
    before = effect_file.read_bytes()
    code, document = run("edit", "a.rsm.json", "--set", "volume=0.5", "--set", "s1.length=0.2")
    assert (code, codes(document)) == (1, ["segment_overlap"])
    assert run("edit", "a.rsm.json", "--set", "volume=0.5", "--dry-run")[0] == 0
    assert effect_file.read_bytes() == before


# render


@pytest.mark.parametrize("rate", [22050, 44100, 48000])
def test_render(run, effect_file, tmp_path, rate):
    code, document = run("render", "a.rsm.json", "--output", "a", "--rate", str(rate))
    assert code == 0
    assert document["result"]["file"] == "a.wav"
    with wave.open(str(tmp_path / "a.wav")) as file:
        assert file.getparams()[:4] == (1, 2, rate, round(0.3 * rate))
    # 波形の形式とデータ以外の情報を含まないこと
    assert (tmp_path / "a.wav").stat().st_size == 44 + 2 * round(0.3 * rate)
    assert leftovers(tmp_path) == []


def test_render_reports_clipping(run, tmp_path):
    channel = SETTINGS["channels"][0]
    loud = {**SETTINGS, "volume": 1, "channels": [{"segments": [
        {**channel["segments"][0], "id": f"s{number}"}]} for number in range(3)]}
    (tmp_path / "a.rsm.json").write_bytes(format_json(loud))
    code, document = run("render", "a.rsm.json", "--output", "a.wav")
    assert code == 0
    assert document["result"]["clipping"] is True
    assert document["warnings"][0]["code"] == "clipping"


@pytest.mark.parametrize("name", ["a.mp3", "a.flac"])
def test_render_rejects_extension(run, effect_file, name):
    assert run("render", "a.rsm.json", "--output", name)[0] == 2


def test_dry_run(run, effect_file, tmp_path):
    assert run("render", "a.rsm.json", "--output", "a.wav", "--dry-run")[0] == 0
    assert run("create", "b.rsm.json", "--dry-run")[0] == 0
    assert list(tmp_path.iterdir()) == [effect_file]


# ファイルの保護


def test_existing_file_is_kept(run, effect_file, tmp_path):
    (tmp_path / "a.wav").write_bytes(b"old")
    before = effect_file.read_bytes()
    for arguments in [("render", "a.rsm.json", "--output", "a.wav"), ("create", "a.rsm.json")]:
        code, document = run(*arguments)
        assert (code, codes(document)) == (3, ["file_exists"])
    assert (tmp_path / "a.wav").read_bytes() == b"old"
    assert effect_file.read_bytes() == before
    assert run("render", "a.rsm.json", "--output", "a.wav", "--force")[0] == 0
    assert (tmp_path / "a.wav").read_bytes().startswith(b"RIFF")


def test_missing_places(run, effect_file):
    code, document = run("render", "a.rsm.json", "--output", "none/a.wav")
    assert (code, codes(document)) == (3, ["write_failed"])
    code, document = run("check", "none.rsm.json")
    assert (code, codes(document)) == (3, ["file_not_found"])


def test_folder_as_file(run, tmp_path):
    (tmp_path / "a.rsm.json").mkdir()
    assert codes(run("check", "a.rsm.json")[1]) == ["read_failed"]
    assert codes(run("create", "a.rsm.json", "--force")[1]) == ["write_failed"]


@pytest.mark.parametrize("function", ["fsync", "replace"])
def test_failure_while_saving(run, effect_file, tmp_path, monkeypatch, function):
    def fail(*arguments):
        raise OSError(28, "No space left on device")

    before = effect_file.read_bytes()
    monkeypatch.setattr(storage.os, function, fail)
    code, document = run("create", "a.rsm.json", "--force")
    assert (code, codes(document)) == (3, ["write_failed"])
    assert effect_file.read_bytes() == before
    assert leftovers(tmp_path) == []


def test_file_created_by_others_while_saving(run, tmp_path, monkeypatch):
    original = os.fsync

    def create_other(handle):
        original(handle)
        (tmp_path / "a.rsm.json").write_bytes(b"other")

    monkeypatch.setattr(storage.os, "fsync", create_other)
    assert codes(run("create", "a.rsm.json")[1]) == ["file_exists"]
    assert (tmp_path / "a.rsm.json").read_bytes() == b"other"


# JSON


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b'{"a": 1, "a": 2}',
        b'{"a": NaN}',
        b"\x83\x65",
        b"[" * 100000,
        b"1" * 5000,
        b'"\\ud800"',
    ],
)
def test_invalid_json(content):
    with pytest.raises(SettingsError) as caught:
        parse_json(content)
    assert [issue.code for issue in caught.value.issues] == ["invalid_json"]


def test_invalid_json_position(run, tmp_path):
    (tmp_path / "a.rsm.json").write_bytes(b'{\n"a": }')
    error = run("check", "a.rsm.json")[1]["errors"][0]
    assert (error["line"], error["column"]) == (2, 6)


def test_japanese_path(tmp_path):
    # 実際の起動で、引数の文字が正しく渡ることを確かめる
    completed = subprocess.run(
        [sys.executable, "-I", "-m", "retro_sound_master", "create", "効果 音.rsm.json"],
        capture_output=True,
        cwd=tmp_path,
    )
    assert completed.returncode == 0
    assert json.loads(completed.stdout.decode("utf-8"))["result"]["file"] == "効果 音.rsm.json"
    assert (tmp_path / "効果 音.rsm.json").exists()
