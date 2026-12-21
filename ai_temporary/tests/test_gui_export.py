"""画面からの書き出しを確かめる。"""

import json

import pytest
from PySide6.QtWidgets import QApplication, QDialog
from test_gui import application, create, effect_file, wait  # noqa: F401
from test_ogg import break_library
from test_tone_schema import VALIDATOR

from retro_sound_master.files.ogg_library import find_problem
from retro_sound_master.gui.export_dialog import ExportDialog, ExportSettings

# ruff: noqa: F811


@pytest.fixture
def window(create, effect_file):
    window = create()
    window.open(effect_file)
    return window


def choose(monkeypatch, window, path, change=lambda dialog: None):
    """ダイアログを操作して、保存先を選んだことにする。"""
    shown = []

    def execute(dialog):
        shown.append((dialog.settings, dialog))
        change(dialog)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ExportDialog, "exec", execute)
    monkeypatch.setattr(window, "_choose_destination", lambda *_: path)
    return shown


def export(window):
    window.export()
    wait(lambda: not window._exporting)


def test_export_ogg_and_remember(window, tmp_path, monkeypatch):
    soundfile = pytest.importorskip("soundfile")

    def change(dialog):
        dialog.ogg.setChecked(True)
        dialog.quality.setValue(9)
        dialog.rate.setCurrentIndex(dialog.rate.findData(22050))

    shown = choose(monkeypatch, window, tmp_path / "a.ogg", change)
    settings = window.state.settings
    export(window)
    assert soundfile.info(str(tmp_path / "a.ogg")).samplerate == 22050
    assert window._sample_rate == 22050
    export(window)
    assert shown[0][0] == ExportSettings("wav", 44100, 6)
    assert shown[1][0] == ExportSettings("ogg", 22050, 9)
    assert window.state.settings is settings and not window.state.modified


@pytest.mark.parametrize("kind", ["missing", "no_dll"])
def test_ogg_is_disabled_without_library(window, tmp_path, monkeypatch, kind):
    window._preferences.setValue("export_format", "ogg")
    break_library(monkeypatch, kind)
    shown = choose(monkeypatch, window, tmp_path / "a.wav")
    export(window)
    settings, dialog = shown[0]
    assert settings.format == "wav"
    assert not dialog.ogg.isEnabled() and "利用できません" in dialog.ogg.text()
    dialog._copy_command()
    command = find_problem().issues[0].details["command"]
    assert QApplication.clipboard().text() == dialog.command.text() == command
    assert (tmp_path / "a.wav").read_bytes().startswith(b"RIFF")


def test_clipping_can_be_cancelled(window, tmp_path, monkeypatch):
    path = tmp_path / "a.wav"
    choose(monkeypatch, window, path)
    tone = window.state.shown_tone
    for _ in range(3):
        window.state.apply(
            [{"op": "add_channel", "channel": {"segments": [
                {"start": 0, "length": 0.1, "tone": tone, "pitch": "A4"}]}}], "追加")
    window.state.set_value("volume", 1, "音量")
    asked = []
    monkeypatch.setattr(window, "_ask", lambda *arguments: asked.append(arguments) or 1)
    export(window)
    assert "音割れ" in asked[0][1] and not path.exists()


def test_failure_is_shown(window, tmp_path, monkeypatch):
    choose(monkeypatch, window, tmp_path / "none" / "a.wav")
    export(window)
    assert "フォルダがありません" in window._notice.text()


def test_export_tone(window, tmp_path, monkeypatch):
    given, asked = [], []
    path = tmp_path / "x.rtone.json"
    monkeypatch.setattr(
        window, "_choose_destination", lambda *arguments: given.append(arguments) or path
    )
    monkeypatch.setattr(window, "_ask", lambda *arguments: asked.append(arguments) or 1)
    state = window.state
    name = state.shown_tone
    state.apply([{"op": "rename_tone", "from": name, "to": "a/b"}], "改名")
    state.show_tone("a/b")
    settings = state.settings
    window._tone_action.trigger()
    document = json.loads(path.read_bytes())
    VALIDATOR.validate(document)
    assert document["name"] == "a/b"
    assert given[0][1].name == "a_b.rtone.json"
    assert state.settings is settings and asked == []
    # 区間で置き換えた値がある場合は、含まれないことを先に知らせる
    segment = next(
        item["id"] for part in state.channels for item in part["segments"] if item["tone"] == "a/b"
    )
    path.unlink()
    assert state.set_value(f"{segment}.duty", 10, "幅")
    window._tone_action.trigger()
    assert f"{segment}.duty" in asked[0][1] and not path.exists()


def test_tone_action_is_disabled_without_tones(create):
    window = create()
    assert window._tone_action.isEnabled()
    window.state.apply([{"op": "remove_tone", "name": "tone1"}], "削除")
    assert not window._tone_action.isEnabled()
