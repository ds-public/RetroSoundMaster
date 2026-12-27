"""Ogg の書き出しと、変換用ライブラリを使えない場合の動作を確かめる。"""

import io
import sys
import types
import wave

import numpy as np
import pytest
from test_commands import SETTINGS, codes, effect_file, leftovers  # noqa: F401

from retro_sound_master.effect.synthesis import Sound
from retro_sound_master.files import audio_file, ogg_library
from retro_sound_master.files.audio_file import encode_ogg
from retro_sound_master.issues import FileError

RENDER = ("render", "a.rsm.json", "--output")


@pytest.fixture
def soundfile():
    return pytest.importorskip("soundfile")


def sine(count, rate=44100, amplitude=0.8):
    return Sound(amplitude * np.sin(np.arange(count) * 0.1), rate, 0.7)


def break_library(monkeypatch, kind):
    if kind == "missing":
        # None を入れると、導入されていない場合と同じ例外になる
        monkeypatch.setitem(sys.modules, "soundfile", None)
        return
    if kind == "no_vorbis":
        fake = types.SimpleNamespace(available_subtypes=lambda _: {"OPUS": ""})
        monkeypatch.setitem(sys.modules, "soundfile", fake)
        return
    errors = {
        "no_part": ModuleNotFoundError("No module named 'cffi'", name="cffi"),
        "no_dll": OSError("cannot load library"),
        "damaged": SyntaxError("null bytes"),
    }

    def fail(name):
        raise errors[kind]

    monkeypatch.setattr(ogg_library.importlib, "import_module", fail)


@pytest.mark.parametrize("rate", [22050, 44100, 48000])
def test_render(run, effect_file, tmp_path, soundfile, rate):  # noqa: F811
    assert run(*RENDER, "a.wav", "--rate", str(rate))[0] == 0
    code, document = run(*RENDER, "a.OGG", "--rate", str(rate))
    assert code == 0
    result = document["result"]
    assert (result["format"], result["quality"], result["sample_rate"]) == ("ogg", 6, rate)
    information = soundfile.info(str(tmp_path / "a.OGG"))
    assert (information.format, information.subtype) == ("OGG", "VORBIS")
    assert (information.samplerate, information.channels) == (rate, 1)
    with wave.open(str(tmp_path / "a.wav")) as file:
        original = np.frombuffer(file.readframes(file.getnframes()), "<i2") / 32767
    decoded, _ = soundfile.read(str(tmp_path / "a.OGG"))
    assert len(decoded) == len(original)
    assert np.corrcoef(decoded, original)[0, 1] > 0.99
    # 編集ファイルの名前やトーン名を書き込まないこと
    content = (tmp_path / "a.OGG").read_bytes()
    assert b"rsm" not in content and b"lead" not in content
    assert leftovers(tmp_path) == []


@pytest.mark.parametrize("count", [1, 100, 30 * 48000])
def test_length_is_kept(soundfile, count):
    # 長い音は、分けて渡さないと異常終了する
    content = encode_ogg(sine(count, 48000)).content
    assert soundfile.info(io.BytesIO(content)).frames == count


def test_quality_changes_size(run, effect_file, tmp_path, soundfile):  # noqa: F811
    sizes = []
    for quality in (0, 6, 10):
        arguments = ("--quality", str(quality), "--force")
        assert run(*RENDER, "a.ogg", *arguments)[1]["result"]["quality"] == quality
        sizes.append((tmp_path / "a.ogg").stat().st_size)
    assert sizes == sorted(set(sizes))


def test_clipping_by_compression(soundfile):
    wave_shape = Sound(np.where(np.arange(44100) % 100 < 50, 1.0, -1.0), 44100, 0.7)
    audio = encode_ogg(wave_shape)
    assert not wave_shape.clipping and audio.clipping
    warning = audio.warnings()[0]
    assert warning.code == "clipping" and "圧縮" in warning.message
    assert warning.details["allowed"]["max"] < 0.7
    assert encode_ogg(sine(44100)).warnings() == []


def test_clipping_sound_reports_once(soundfile):
    audio = encode_ogg(sine(44100, amplitude=2))
    assert [item.message for item in audio.warnings()] == [
        item.message for item in audio.sound.warnings()
    ]


@pytest.mark.parametrize(
    "arguments",
    [("a.ogg", "--quality", "11"), ("a.ogg", "--quality", "-1"), ("a.wav", "--quality", "6")],
)
def test_invalid_quality(run, effect_file, arguments):  # noqa: F811
    assert run(*RENDER, *arguments)[0] == 2


def test_dry_run_and_existing_file(run, effect_file, tmp_path, soundfile):  # noqa: F811
    assert run(*RENDER, "a.ogg", "--dry-run")[0] == 0
    assert not (tmp_path / "a.ogg").exists()
    (tmp_path / "a.ogg").write_bytes(b"old")
    assert codes(run(*RENDER, "a.ogg")[1]) == ["file_exists"]
    assert (tmp_path / "a.ogg").read_bytes() == b"old"


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("missing", "library_missing"),
        ("no_part", "library_broken"),
        ("no_dll", "library_broken"),
        ("damaged", "library_broken"),
        ("no_vorbis", "library_broken"),
    ],
)
def test_without_library(run, effect_file, tmp_path, monkeypatch, kind, code):  # noqa: F811
    break_library(monkeypatch, kind)
    for extra in ((), ("--dry-run",)):
        exit_code, document = run(*RENDER, "a.ogg", *extra)
        assert (exit_code, codes(document)) == (4, [code])
    error = document["errors"][0]
    assert error["command"].startswith('& "')
    assert ("--force-reinstall" in error["command"]) == (code == "library_broken")
    assert list(tmp_path.iterdir()) == [effect_file]
    # WAV は使える
    assert run(*RENDER, "a.wav")[0] == 0


@pytest.mark.parametrize(
    ("python", "shown"),
    [
        (r"C:\My Tools\python.exe", r"C:\My Tools\python.exe"),
        (r"C:\a\pythonw.exe", r"C:\a\python.exe"),
        (r"C:\$x`y\python.exe", r"C:\`$x``y\python.exe"),
    ],
)
@pytest.mark.skipif(sys.platform != "win32", reason="Windows のパスの規則を使う")
def test_install_command(monkeypatch, python, shown):
    monkeypatch.setattr(sys, "executable", python)
    command = ogg_library.install_command("soundfile")
    assert command == f'& "{shown}" -m pip install --no-cache-dir soundfile'


def test_conversion_failure(monkeypatch):
    class Broken:
        SoundFileError = RuntimeError

        @staticmethod
        def SoundFile(*_, **__):
            raise RuntimeError("failed")

    monkeypatch.setattr(audio_file, "load_library", lambda: Broken)
    with pytest.raises(FileError) as caught:
        encode_ogg(sine(10))
    assert caught.value.issues[0].code == "write_failed"
