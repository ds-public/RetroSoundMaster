"""複数のサウンドを開くタブ、すべて保存、複製。"""

import json

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QContextMenuEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox, QTabBar
from test_gui import application, create, two_channels, wait  # noqa: F401
from test_work import attempt, press

from retro_sound_master import work
from retro_sound_master.files.effect_file import format_json, load_effect
from retro_sound_master.gui import main_window
from retro_sound_master.gui.curve_view import CurveView
from retro_sound_master.gui.effect_tabs import MAXIMUM_EFFECTS
from retro_sound_master.gui.qt_dialogs import FileDialog
from retro_sound_master.gui.work_request import DISCARD, REFUSE, START


@pytest.fixture
def files(tmp_path):
    paths = [tmp_path / f"{name}.rsm.json" for name in ("甲", "乙", "丙")]
    for number, path in enumerate(paths):
        path.write_bytes(format_json(two_channels(volume=0.1 * (number + 1))))
    return paths


@pytest.fixture
def window(create, monkeypatch):  # noqa: F811
    window = create()
    monkeypatch.setattr(QMessageBox, "exec", lambda box: pytest.fail(box.text()))
    window._watcher.stop()
    window._work_watcher.stop()
    return window


def names(window):
    return [window._tabs.tabText(index) for index in range(window._tabs.count())]


def show(window, index):
    window._tabs.setCurrentIndex(index)
    assert window._document is window._tabs.documents[index]


def change(window, value):
    assert window.state.set_value("volume", value, "音量")


def volume(path):
    return load_effect(path)["volume"]


def answers(window, monkeypatch, *values):
    """確認への答えを順に返し、尋ねた内容を残す。"""
    asked, rest = [], list(values)
    monkeypatch.setattr(window, "_ask", lambda *items: asked.append(items) or rest.pop(0))
    return asked


# 開く、切り替える


def test_open_in_tabs(window, files):
    assert names(window) == ["新しいサウンド"] and not window._tab_actions[0].isEnabled()
    for path in files:
        assert window.open(path)
    # 新しいままのサウンドは、最初に開いたもので置き換える
    assert names(window) == ["甲", "乙", "丙"] and window.path == files[2]
    change(window, 0.5)
    assert names(window) == ["甲", "乙", "丙*"]
    window.state.undo()
    assert names(window) == ["甲", "乙", "丙"]
    window.new()
    assert names(window)[3] == "新しいサウンド" and window.path is None
    window.new()
    assert len(names(window)) == 4


def test_open_again_keeps_changes(window, files):
    window.open(files[0])
    change(window, 0.5)
    window.open(files[1])
    assert window.open(files[0])
    assert names(window) == ["甲*", "乙"] and window.state.settings["volume"] == 0.5
    assert volume(files[0]) == 0.1


def test_broken_file_adds_no_tab(window, files, monkeypatch):
    window.open(files[0])
    files[1].write_text("{", encoding="utf-8")
    monkeypatch.setattr(QMessageBox, "exec", lambda box: 0)
    assert not window.open(files[1])
    assert names(window) == ["甲"] and window.path == files[0]


def test_state_is_kept_for_each_effect(window, files):
    window.open(files[0])
    window.state.select("s3")
    window.state.set_muted("c1", True)
    change(window, 0.5)
    window._timeline.widen(0.25, detail=True)
    window._timeline._scroll.horizontalScrollBar().setValue(120)
    view = window._timeline.view
    assert view[0] < 1 and view[1] == 120
    window.open(files[1])
    assert window.state.selection == () and window.state.audible == {"c1", "c2"}
    assert window._timeline.range == 1 and not window._undo_action.isEnabled()
    change(window, 0.6)
    show(window, 0)
    assert window.state.settings["volume"] == 0.5 and window.state.selection == ("s3",)
    assert window.state.shown_tone == "b" and window.state.muted == {"c1"}
    assert window._timeline.view == pytest.approx(view)
    # 取り消しは、表示中のサウンドだけに効く
    window._undo_action.trigger()
    assert window.state.settings["volume"] == 0.1 and names(window) == ["甲", "乙*"]
    show(window, 1)
    assert window.state.settings["volume"] == 0.6
    window._undo_action.trigger()
    assert window.state.settings["volume"] == 0.2
    show(window, 0)
    window._redo_action.trigger()
    assert window.state.settings["volume"] == 0.5


def test_sound_follows_tab(window, files):
    window.open(files[0])
    wait(lambda: window._preview)
    window.play()
    wait(lambda: window._player.playing)
    window.open(files[1])
    assert not window._player.playing
    wait(lambda: window._preview)
    assert window._preview.settings == load_effect(files[1])
    change(window, 0.7)
    show(window, 0)
    # 編集前の音も、サウンドごとに分ける
    assert not window._compare_action.isEnabled()
    show(window, 1)
    assert window._compare_action.isEnabled() and window.state.original["volume"] == 0.2


def test_curve_point_is_not_shared(window, files):
    curve = {"points": [[0, 1], [0.05, 0.5], [0.1, 0]]}
    for path in files[:2]:
        window.open(path)
        window.state.select("s1")
        window.state.set_value("s1.volume", curve, "音量")
    graph = window.findChild(CurveView)._graph
    graph._select(1)
    show(window, 0)
    assert window.state.selection == ("s1",) and graph.point == -1


def test_invalid_input_stays(window, files):
    window.open(files[0])
    window.open(files[1])
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    window._volume.setFocus()
    window._volume.setText("9")
    window._volume.setModified(True)
    window._tabs.setCurrentIndex(0)
    assert window.path == files[1] and window._tabs.currentIndex() == 1
    # 正しい値は、切り替える前のサウンドに入る
    window._volume.setText("0.7")
    window._volume.setModified(True)
    window._tabs.setCurrentIndex(0)
    assert window.path == files[0] and window.state.settings["volume"] == 0.1
    assert names(window) == ["甲", "乙*"]


def test_keys_and_order(window, files):
    for path in files:
        window.open(path)
    window._tab_actions[0].trigger()
    assert window.path == files[0]
    window._tab_actions[1].trigger()
    assert window.path == files[2]
    window._tabs.moveTab(2, 0)
    assert names(window) == ["丙", "甲", "乙"]
    assert [item.stem for item in window._tabs.documents] == names(window)
    assert window.path == files[2] and window._tabs.currentIndex() == 0
    show(window, 2)
    assert window.path == files[1]


def test_limit(window, files, tmp_path):
    for number in range(MAXIMUM_EFFECTS):
        path = tmp_path / f"{number}.rsm.json"
        path.write_bytes(format_json(two_channels()))
        assert window.open(path)
    before = window._document
    assert not window._duplicate_action.isEnabled()
    window.new()
    window.duplicate_effect()
    assert not window.open(files[0]) and "16 個まで" in window._notice.text()
    assert window._document is before and window._tabs.count() == MAXIMUM_EFFECTS
    # 開いているものへの切り替えはできる
    assert window.open(tmp_path / "0.rsm.json")
    window.close_effect()
    assert window._duplicate_action.isEnabled() and window.open(files[0])


def test_choose_and_drop_several(window, files, monkeypatch):
    chosen = [str(path) for path in files[:2]]
    monkeypatch.setattr(FileDialog, "getOpenFileNames", lambda *_: (chosen, ""))
    window.choose_file()
    assert names(window) == ["甲", "乙"]
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(path)) for path in files])
    event = QDropEvent(
        QPointF(5, 5), Qt.DropAction.CopyAction, data,
        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    )  # fmt: skip
    window.dropEvent(event)
    assert names(window) == ["甲", "乙", "丙"]


# 閉じる


def test_close(window, files, monkeypatch):
    for path in files:
        window.open(path)
    window.close_effect(window._tabs.documents[0])
    assert names(window) == ["乙", "丙"] and window.path == files[2]
    change(window, 0.5)
    show(window, 0)
    # 未保存のサウンドは、表示してから尋ねる
    asked = answers(window, monkeypatch, 2, 1)
    assert not window.close_effect(window._tabs.documents[1])
    assert "丙" in asked[0][1] and window.path == files[2] and names(window) == ["乙", "丙*"]
    show(window, 0)
    assert window.close_effect(window._tabs.documents[1])
    assert names(window) == ["乙"] and window.path == files[1] and volume(files[2]) == 0.3
    assert window.close_effect()
    assert names(window) == ["新しいサウンド"] and window.path is None
    assert not window._close_action.isEnabled()


def test_close_button(window, files):
    window.open(files[0])
    window.open(files[1])
    button = window._tabs.tabButton(0, QTabBar.ButtonPosition.RightSide)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert names(window) == ["乙"]


def test_close_window_asks_each(window, files, monkeypatch):
    for number, path in enumerate(files):
        window.open(path)
        change(window, 0.5 + number / 10)
    asked = answers(window, monkeypatch, 1, 2)
    assert not window.close() and len(asked) == 2
    assert names(window) == ["甲*", "乙*", "丙*"]
    answers(window, monkeypatch, 0, 1, 0)
    assert window.close()
    assert [volume(path) for path in files] == [0.5, 0.2, 0.7]


# 右クリックのメニュー


def right_click(window, point):
    """タブを右クリックし、出たメニューの項目を、名前で引けるようにして返す。"""
    menus = []
    make = type(window)._tab_menu

    def keep():
        menus.append(make(window))
        return menus[-1]

    window._tab_menu = keep
    reason = QContextMenuEvent.Reason.Mouse
    window._tabs.contextMenuEvent(QContextMenuEvent(reason, point, point))
    if not menus:
        return None
    items = {item.text().split("\t")[0]: item for item in menus[0].actions() if item.text()}
    menus[0].hide()
    return items


def tab_items(window, index):
    return right_click(window, window._tabs.tabRect(index).center())


def test_tab_menu_shows_the_tab_first(window, files):
    for path in files:
        window.open(path)
    items = tab_items(window, 0)
    assert window.path == files[0] and all(item.isEnabled() for item in items.values())
    assert list(items) == [
        "保存", "別名で保存…", "複製", "閉じる", "ほかのタブをすべて閉じる", "ファイルの場所を開く",
    ]  # fmt: skip
    # タブのない場所では出さない
    assert right_click(window, QPoint(5000, 5)) is None


def test_tab_menu_of_new_effect(window):
    items = tab_items(window, 0)
    assert [name for name, item in items.items() if item.isEnabled()] == ["保存", "別名で保存…"]


def test_tab_menu_actions(window, files, monkeypatch):
    for path in files:
        window.open(path)
        change(window, 0.5)
    tab_items(window, 1)["保存"].trigger()
    assert names(window) == ["甲*", "乙", "丙*"]
    tab_items(window, 0)["複製"].trigger()
    assert names(window) == ["甲*", "乙", "丙*", "甲(1)*"]
    tab_items(window, 1)["閉じる"].trigger()
    assert names(window) == ["甲*", "丙*", "甲(1)*"]
    opened = []
    monkeypatch.setattr(main_window, "open_folder", lambda path: opened.append(path))
    tab_items(window, 0)["ファイルの場所を開く"].trigger()
    assert opened == [files[0].parent] and "開けません" in window._notice.text()


def test_close_others(window, files, monkeypatch):
    for path in files:
        window.open(path)
        change(window, 0.5)
    asked = answers(window, monkeypatch, 1, 2)
    tab_items(window, 1)["ほかのタブをすべて閉じる"].trigger()
    # 1 つでも取りやめたら、破棄と答えたものも残す
    assert len(asked) == 2 and names(window) == ["甲*", "乙*", "丙*"]
    answers(window, monkeypatch, 0, 1)
    tab_items(window, 1)["ほかのタブをすべて閉じる"].trigger()
    assert names(window) == ["乙*"] and window.path == files[1]
    assert [volume(path) for path in files] == [0.5, 0.2, 0.3]


# 保存


def test_save_only_current(window, files):
    for path in files[:2]:
        window.open(path)
        change(window, 0.5)
    assert window.save()
    assert names(window) == ["甲*", "乙"] and [volume(path) for path in files[:2]] == [0.1, 0.5]


def test_save_all(window, files):
    assert not window._save_all_action.isEnabled()
    for path in files:
        window.open(path)
    before = files[1].stat().st_mtime_ns
    for index in (0, 2):
        show(window, index)
        change(window, 0.5)
    show(window, 1)
    assert window._save_all_action.isEnabled()
    window._save_all_action.trigger()
    assert [volume(path) for path in files] == [0.5, 0.2, 0.5]
    assert files[1].stat().st_mtime_ns == before
    assert names(window) == ["甲", "乙", "丙"] and window.path == files[1]
    assert "2 個" in window._notice.text() and not window._save_all_action.isEnabled()
    # 保存した後も、取り消せる
    show(window, 0)
    window.state.undo()
    assert names(window)[0] == "甲*"


def test_save_all_continues_after_refusal(window, files, monkeypatch, tmp_path):
    window.open(files[0])
    window.new()
    change(window, 0.4)
    window.open(files[1])
    change(window, 0.5)
    window.open(files[2])
    change(window, 0.6)
    files[1].write_bytes(format_json(two_channels(volume=0.9)))
    # 新しいサウンドの保存先と、外部で変わったサウンドの扱いを、どちらも取りやめる
    monkeypatch.setattr(window, "_choose_destination", lambda *_: None)
    asked = answers(window, monkeypatch, 3)
    show(window, 0)
    assert not window.save_all()
    assert len(asked) == 1 and window.path == files[0]
    assert volume(files[1]) == 0.9 and volume(files[2]) == 0.6
    assert names(window) == ["甲", "新しいサウンド*", "乙*", "丙"]
    assert "新しいサウンド、乙" in window._notice.text()
    show(window, 1)
    monkeypatch.setattr(window, "_choose_destination", lambda *_: tmp_path / "丁.rsm.json")
    assert window.save() and names(window)[1] == "丁" and volume(tmp_path / "丁.rsm.json") == 0.4


def test_cannot_save_over_another_tab(window, files, monkeypatch):
    window.open(files[0])
    window.open(files[1])
    monkeypatch.setattr(window, "_choose_destination", lambda *_: files[0])
    assert not window.save_as()
    assert "別のタブ" in window._notice.text() and volume(files[0]) == 0.1


# 複製


def test_duplicate(window, files, monkeypatch, tmp_path):
    action = window._duplicate_action
    assert action.text() == "サウンドを複製" and not action.isEnabled()
    window.open(files[0])
    assert action.isEnabled()
    change(window, 0.5)
    action.trigger()
    assert names(window) == ["甲*", "甲(1)*"] and window.path is None
    assert window.state.settings["volume"] == 0.5 and not window._undo_action.isEnabled()
    # 複製の変更は、元に影響しない
    change(window, 0.6)
    action.trigger()
    assert names(window) == ["甲*", "甲(1)*", "甲(2)*"]
    show(window, 0)
    assert window.state.settings["volume"] == 0.5 and volume(files[0]) == 0.1
    show(window, 1)
    offered = []
    monkeypatch.setattr(
        window, "_choose_destination", lambda _, path, *__: offered.append(path) or path
    )
    assert window.save()
    assert offered == [tmp_path / "甲(1).rsm.json"] and volume(offered[0]) == 0.6
    assert names(window) == ["甲*", "甲(1)", "甲(2)*"]


def test_duplicate_skips_existing_file(window, files, tmp_path):
    (tmp_path / "甲(1).rsm.json").write_bytes(files[1].read_bytes())
    window.open(files[0])
    window.duplicate_effect()
    assert names(window)[1] == "甲(2)*"


def test_duplicate_new_effect(window):
    window.add_segment()
    assert window._duplicate_action.isEnabled()
    window.duplicate_effect()
    assert names(window) == ["新しいサウンド*", "新しいサウンド(1)*"]


# AI との同時編集


def test_outside_update_of_hidden_tab(window, files):
    window.open(files[0])
    window.open(files[1])
    files[0].write_bytes(format_json(two_channels(volume=0.8)))
    window.check_disk()
    assert window.path == files[1] and "「甲」" in window._notice.text()
    assert names(window) == ["甲", "乙"]
    show(window, 0)
    assert window.state.settings["volume"] == 0.8 and "読み直しました" in window._notice.text()
    window.state.undo()
    assert window.state.settings["volume"] == 0.1 and names(window)[0] == "甲*"


def test_conflict_of_hidden_tab_waits(window, files, monkeypatch):
    window.open(files[0])
    change(window, 0.5)
    window.open(files[1])
    files[0].write_bytes(format_json(two_channels(volume=0.8)))
    asked = answers(window, monkeypatch, 0)
    window.check_disk()
    assert not asked
    show(window, 0)
    window.check_disk()
    assert len(asked) == 1 and window.state.settings["volume"] == 0.8


def test_missing_file_of_hidden_tab_waits(window, files, monkeypatch):
    window.open(files[0])
    window.open(files[1])
    files[0].unlink()
    asked = answers(window, monkeypatch, 1)
    for _ in range(3):
        window.check_disk()
    assert not asked
    show(window, 0)
    window.check_disk()
    window.check_disk()
    assert len(asked) == 1 and names(window) == ["甲*", "乙"]


def test_broken_update_of_hidden_tab(window, files):
    window.open(files[0])
    window.open(files[1])
    files[0].write_text("{", encoding="utf-8")
    window.check_disk()
    assert "「甲」" in window._notice.text() and "誤り" in window._notice.text()
    show(window, 0)
    assert "誤り" in window._notice.text() and window.state.settings["volume"] == 0.1


@pytest.mark.parametrize("label", [START, DISCARD, REFUSE])
def test_work_asks_for_all(window, files, label):
    for path in files:
        window.open(path)
    for index in (0, 1):
        show(window, index)
        change(window, 0.5)
    show(window, 2)
    result = attempt(lambda: work.begin("x"))
    wait(lambda: window.check_work() or window._start_request.box)
    shown = window._start_request.box.informativeText()
    assert "甲" in shown and "乙" in shown and "丙" not in shown
    press(window, label)
    result["thread"].join(10)
    assert ("error" in result) == (label == REFUSE)
    assert [volume(path) for path in files] == ([0.5, 0.5, 0.3] if label == START else [0.1, 0.2, 0.3])
    assert bool(window._tabs.unsaved) == (label == REFUSE) and window.path == files[2]
    show(window, 0)
    assert window.state.settings["volume"] == (0.1 if label == DISCARD else 0.5)


def test_recent_files_keep_each(window, files):
    for path in files:
        window.open(path)
    recent = json.loads(window._preferences.value("recent", "[]", str))
    assert recent == [str(path) for path in reversed(files)]
