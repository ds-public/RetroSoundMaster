"""ボタンや入力欄の説明（TIPS）。"""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QToolButton,
    QWidget,
)

from retro_sound_master.gui import tips
from retro_sound_master.gui.export_dialog import ExportDialog, ExportSettings
from retro_sound_master.gui.help import AboutDialog, LicenseDialog
from retro_sound_master.gui.main_window import MainWindow
from retro_sound_master.gui.sound_dialog import SoundDialog
from retro_sound_master.gui.tips import Tips, message
from retro_sound_master.issues import Issue, LibraryError
from retro_sound_master.software import load_software

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def preferences(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


class SilentPlayer:
    playing = False
    position = 0.0

    def __getattr__(self, _name):
        return lambda *_: None


@pytest.fixture
def window(preferences, monkeypatch):
    application = QApplication.instance() or QApplication([])
    # 予期しない確認で、試験が止まらないようにする
    monkeypatch.setattr(QMessageBox, "exec", lambda box: pytest.fail(box.text()))
    result = MainWindow(SilentPlayer(), preferences)
    result.show()
    application.processEvents()
    yield result
    result._may_leave = lambda: True
    result.close()
    result.deleteLater()
    Tips.enabled = True


def missing(root):
    """説明のない部品を返す。Qt が内部で作る、文字も名前もない部品は除く。"""
    found = []
    for widget in root.findChildren(QWidget):
        if not isinstance(widget, QAbstractButton | QComboBox | QLineEdit | QAbstractSpinBox):
            continue
        inner = widget.objectName().startswith("qt_") or widget.objectName().startswith("Scroll")
        blank = type(widget) is QAbstractButton or (type(widget) is QToolButton and not widget.text())
        if not widget.toolTip() and not inner and not blank:
            name = widget.text() if isinstance(widget, QAbstractButton) else widget.accessibleName()
            found.append((type(widget).__name__, name))
    return found


def send(widget, kind):
    QApplication.sendEvent(widget, QEvent(kind))


def shown(window):
    """見えている説明の文を返す。出ていなければ None とする。"""
    label = window.findChild(QLabel, "tips")
    return label.text() if label and label.isVisible() else None


def button(window, text):
    return next(item for item in window.findChildren(QToolButton) if item.text() == text)


def editor(window, name):
    return next(item for item in window.findChildren(QLineEdit) if item.accessibleName() == name)


@pytest.mark.parametrize(
    "source", ["psg", "opl2", "opl3", "opn", "dx7", "wavetable", "additive", "pcm"]
)
def test_every_control_has_tip(window, source):
    if source == "pcm":
        assert window.open(ROOT / "ai_temporary/tests/references/pcm-loop.rsm.json")
        window.state.select_all()
    else:
        window.add_segment()
        tone = window.state.shown_tone
        steps = [{"op": "change_source", "tone": tone, "source": source}]
        assert source == "psg" or window.state.apply(steps, "音源")
    QApplication.processEvents()
    window.state.set_value(
        f"{window.state.selected}.volume", {"points": [[0, 1], [0.1, 0]]}, "音量"
    )
    QApplication.processEvents()
    assert window.state.tone(window.state.shown_tone)["source"] == source
    assert missing(window) == []


def test_same_name_depends_on_place(window):
    window.add_segment()
    QApplication.processEvents()
    tips = {item.toolTip() for item in window.findChildren(QLineEdit)
            if item.accessibleName() == "矩形波の幅"}
    assert len(tips) == 2


def test_dialogs(window):
    settings = ExportSettings("wav", 44100, 6)
    problem = LibraryError([Issue("missing", "ありません", {"command": "pip install"})])
    dialogs = [
        ExportDialog(window, settings, None),
        ExportDialog(window, settings, problem),
        AboutDialog(window, load_software()),
        LicenseDialog(window, load_software()),
        SoundDialog(window, window.state),
    ]
    for dialog in dialogs:
        assert [row for row in missing(dialog) if row != ("QLineEdit", "")] == []
        dialog.close()


def test_shows_at_once_and_hides(window):
    new = button(window, "区間を追加")
    send(new, QEvent.Type.Enter)
    assert "発音区間を加えます" in shown(window) and "Ins" in shown(window)
    send(new, QEvent.Type.Leave)
    assert shown(window) is None
    send(new, QEvent.Type.Enter)
    send(new, QEvent.Type.Hide)
    assert shown(window) is None


def test_does_not_take_mouse_or_focus(window):
    send(button(window, "開く"), QEvent.Type.Enter)
    flags = window.findChild(QLabel, "tips").windowFlags()
    assert flags & Qt.WindowType.WindowTransparentForInput
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
    assert window._tips_box.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_reason_only_while_disabled(window):
    copy = button(window, "区間を複製")
    assert "今は使えません: 区間を選ぶと使えます" in message(copy)
    send(copy, QEvent.Type.Enter)
    window.add_segment()
    # 表示中に使えるようになれば、説明も変わる
    assert copy.isEnabled() and "今は使えません" not in shown(window)


def test_range_and_mistake(window):
    volume = editor(window, "全体の音量")
    assert "入力できる範囲: 0〜1" in message(volume)
    volume.setText("5")
    volume.setModified(True)
    assert not volume.commit()
    assert message(volume).startswith("⚠ 0〜1 の範囲") and "サウンド全体の音量" in message(volume)
    volume.setText("0.5")
    volume.setModified(True)
    assert volume.commit() and "⚠" not in message(volume)


def test_menu_and_box_follow_each_other(window, preferences):
    action, box = window._tips_action, window._tips_box
    assert action.isChecked() and box.isChecked() and box.parent() is window.statusBar()
    send(button(window, "開く"), QEvent.Type.Enter)
    box.click()
    assert shown(window) is None and not action.isChecked()
    send(button(window, "開く"), QEvent.Type.Enter)
    assert shown(window) is None
    other = MainWindow(SilentPlayer(), preferences)
    assert not other._tips_action.isChecked() and not other._tips_box.isChecked()
    other.close()
    action.trigger()
    assert box.isChecked() and Tips.enabled and preferences.value("show_tips", False, bool)


def test_wide_area_waits(window):
    """波形の図などでは、操作の邪魔にならないよう、重ねた瞬間には出さない。"""
    diagram = next(w for w in window.findChildren(QWidget) if type(w).__name__ == "EnvelopeDiagram")
    send(diagram, QEvent.Type.Enter)
    assert diagram.property("area") and shown(window) is None
    assert not Tips.shared().eventFilter(diagram, QEvent(QEvent.Type.ToolTip))
    window._tips_box.click()
    assert Tips.shared().eventFilter(diagram, QEvent(QEvent.Type.ToolTip))


def test_hidden_while_other_application_is_used(window, monkeypatch):
    """他のアプリの使用中に説明を出すと、主画面がダイアログの手前に回り込む。"""
    target = button(window, "開く")
    send(target, QEvent.Type.Enter)
    assert shown(window)
    QApplication.instance().applicationStateChanged.emit(Qt.ApplicationState.ApplicationInactive)
    assert shown(window) is None
    monkeypatch.setattr(tips, "_active", lambda: False)
    send(target, QEvent.Type.Enter)
    assert shown(window) is None
