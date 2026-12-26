"""AI の作業状態と、作業中に画面の操作を止める動作を確かめる。"""

import json
import threading
from datetime import datetime, timedelta

import pytest
from test_gui import application, create, effect_file, two_channels, wait  # noqa: F401

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from retro_sound_master import work
from retro_sound_master.files.effect_file import load_effect, save_effect
from retro_sound_master.gui.work_request import DISCARD, REFUSE, START
from retro_sound_master.issues import WorkError
from retro_sound_master.work import State

LEFT = Qt.MouseButton.LeftButton
CONTROL = Qt.KeyboardModifier.ControlModifier


def age(folder, seconds):
    """最後の操作を、指定した秒数だけ前にする。"""
    path = folder / "work.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["updated"] = (datetime.now().astimezone() - timedelta(seconds=seconds)).isoformat()
    path.write_text(json.dumps(document), encoding="utf-8")


def edit(run, path, *options):
    return run("edit", str(path), "--set", "volume=0.4", *options)


# コマンド


def test_begin_note_end(run):
    expected = {"state": "active", "text": "取得音を作成中"}
    assert run("work", "begin", "取得音を作成中")[1]["result"] == expected
    started = work.read().started
    assert run("work", "note", "音量を\n調整中")[1]["result"]["text"] == "音量を 調整中"
    assert (work.read().started, work.read().text) == (started, "音量を 調整中")
    assert run("work", "end")[1]["result"] == {"state": "idle", "ended": True}
    assert run("work", "end")[1]["result"] == {"state": "idle", "ended": False}
    code, document = run("work", "note", "x")
    assert (code, document["errors"][0]["code"]) == (7, "not_working")


@pytest.mark.parametrize(
    "arguments", [(), ("x",), ("begin",), ("begin", " "), ("begin", "x" * 201), ("note",), ("end", "x")]
)
def test_invalid_arguments(run, arguments):
    assert run("work", *arguments)[0] == 2
    assert work.read().state is State.IDLE


def test_only_changes_start_work(run, effect_file):  # noqa: F811
    path = str(effect_file)
    run("show", path)
    run("analyze", path)
    run("render", path, "--output", "a.wav")
    run("export-tone", path, "--tone", "a", "--output", "a")
    edit(run, path, "--dry-run")
    assert work.read().state is State.IDLE
    assert edit(run, path)[0] == 0
    assert (work.read().state, work.read().text) == (State.ACTIVE, "音 を変更しています")
    work.end()
    assert run("create", "new.rsm.json")[0] == 0
    assert work.read().text == "new を変更しています"


def test_commands_keep_work_alive(run, effect_file, work_folder):  # noqa: F811
    run("work", "begin", "x")
    age(work_folder, 200)
    run("show", str(effect_file))
    assert work.read().quiet < 100 and work.read().text == "x"
    # 失敗したコマンドの後も、AI がやり直すまで続ける
    assert run("edit", str(effect_file), "--set", "volume=x")[0] == 1
    assert work.read().state is State.ACTIVE


def test_silence_ends_work(run, effect_file, work_folder):  # noqa: F811
    run("work", "begin", "x")
    age(work_folder, work.TIMEOUT + 1)
    run("show", str(effect_file))
    assert work.read().state is State.EXPIRED
    # 続いていた場合は、次の変更でもう一度止める
    assert edit(run, effect_file)[0] == 0
    assert work.read().state is State.ACTIVE


def test_release_refuses_changes(run, effect_file):  # noqa: F811
    before = effect_file.read_bytes()
    run("work", "begin", "x")
    work.release()
    code, document = edit(run, effect_file)
    assert (code, document["errors"][0]["code"]) == (7, "work_released")
    assert effect_file.read_bytes() == before
    assert run("show", str(effect_file))[0] == 0
    assert run("work", "note", "y")[0] == 7
    run("work", "begin", "y")
    assert edit(run, effect_file)[0] == 0
    # 応答を終えた後の次の依頼では、断らない
    work.release()
    run("work", "end")
    assert edit(run, effect_file)[0] == 0


@pytest.mark.parametrize("content", [b"", b"{", b"[]", b'{"format": "x"}', b"\xff"])
def test_broken_state_is_ignored(work_folder, content):
    (work_folder / "work.json").write_bytes(content)
    assert work.read().state is State.IDLE
    work.begin("x")
    assert work.read().state is State.ACTIVE


def test_display_failure_does_not_stop_changes(run, effect_file, monkeypatch, tmp_path):  # noqa: F811
    (tmp_path / "file").write_bytes(b"")
    monkeypatch.setenv(work.FOLDER_VARIABLE, str(tmp_path / "file"))
    assert edit(run, effect_file)[0] == 0
    assert run("work", "begin", "x")[0] == 3


# 画面


@pytest.fixture
def window(create, effect_file, monkeypatch):  # noqa: F811
    window = create()
    # 予期しない確認で、試験が止まらないようにする
    monkeypatch.setattr(QMessageBox, "exec", lambda box: pytest.fail(box.text()))
    # 外部の更新は、試験が決めた時点で調べる
    window._watcher.stop()
    window._work_watcher.stop()
    assert window.open(effect_file)
    wait(lambda: window._preview)
    return window


def begin(window, text="取得音を作成中"):
    # 目印を残す前に始まった場合と同じにし、確認を挟まない
    window._start_request.stop()
    work.begin(text)
    window.check_work()


def end(window):
    work.end()
    window.check_work()


def update(path, **values):
    # コマンドと同じく、別のファイルに書いて置き換える。直接上書きすると、続けて書いたときに
    # 更新時刻とサイズが同じになり、画面が変化を見分けられないことがある
    save_effect(path, {**load_effect(path), **values}, overwrite=True)


def test_covers_the_whole_window(window):
    begin(window, "<b>取得音</b>")
    lock = window._lock
    assert lock.isVisible() and lock.geometry() == window.rect()
    assert (lock.title.text(), lock.text.text()) == ("AI が作業中です", "<b>取得音</b>")
    assert "経過 0 分" in lock.detail.text()
    # いちばん上にあり、操作バーと状態の表示も覆う
    assert window.childAt(5, 5) is lock
    assert window.childAt(window.width() - 5, window.height() - 5) is lock
    window.resize(window.width() - 40, window.height() - 40)
    assert lock.geometry() == window.rect()
    end(window)
    assert not lock.isVisible()


def test_every_input_is_blocked(window, effect_file):  # noqa: F811
    state = window.state
    begin(window)
    before, selection = state.settings, state.selection
    center = QPoint(window._timeline.width() // 2, window._timeline.height() // 2)
    QTest.mouseDClick(window._timeline, LEFT, pos=center)
    QTest.mouseClick(window, LEFT, pos=QPoint(5, 5))
    keys = (Qt.Key.Key_Space, Qt.Key.Key_Right, Qt.Key.Key_C, Qt.Key.Key_Insert, Qt.Key.Key_Delete)
    for key in keys:
        for target in (window, window._timeline, window._lock):
            QTest.keyClick(target, key)
    QTest.keyClick(window, Qt.Key.Key_N, CONTROL)
    QTest.keyClick(window, Qt.Key.Key_A, CONTROL)
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(effect_file))])
    modifiers = Qt.KeyboardModifier.NoModifier
    event = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, data, LEFT, modifiers)
    event.ignore()
    QApplication.sendEvent(window, event)
    assert not event.isAccepted()
    assert state.settings is before and state.selection == selection
    assert window.path == effect_file.resolve()
    assert not window._player.playing and not window._compare_action.isChecked()
    end(window)
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    QTest.keyClick(window, Qt.Key.Key_A, CONTROL)
    assert len(state.selection) == 3


def test_playback_stops_and_stays_silent(window, effect_file):  # noqa: F811
    window._auto.setChecked(True)
    window.play()
    assert window._player.playing
    begin(window)
    assert not window._player.playing
    update(effect_file, volume=0.3)
    window.check_disk()
    wait(lambda: window._preview)
    # 自動で再生する設定でも、AI の途中の音は鳴らさない
    assert window.state.settings["volume"] == 0.3
    assert not window._player.playing and not window._waiting


def test_dialogs_are_closed(window):
    dialog = QDialog(window)
    dialog.setModal(True)
    dialog.show()
    begin(window)
    assert not dialog.isVisible() and window._lock.isVisible()


def test_updates_appear_under_the_cover(window, effect_file):  # noqa: F811
    begin(window)
    for value in (0.3, 0.2):
        update(effect_file, volume=value)
        window.check_disk()
        assert window.state.settings["volume"] == value
    end(window)
    assert "終わりました" in window._notice.text()


def test_warning_remains_after_work(window, effect_file):  # noqa: F811
    begin(window)
    effect_file.write_bytes(b"{")
    window.check_disk()
    end(window)
    assert "誤り" in window._notice.text()


def test_unsaved_changes_wait_for_the_end(window, effect_file, monkeypatch):  # noqa: F811
    window.state.set_value("volume", 0.33, "音量")
    begin(window)
    update(effect_file, volume=0.2)
    # 予期しない確認が出れば、ここで失敗する
    window.check_disk()
    asked = []
    monkeypatch.setattr(window, "_ask", lambda *arguments: asked.append(arguments) or 3)
    end(window)
    assert len(asked) == 1 and window.state.settings["volume"] == 0.33


def test_missing_file_waits_for_the_end(window, effect_file, monkeypatch):  # noqa: F811
    begin(window)
    effect_file.unlink()
    for _ in range(3):
        window.check_disk()
    asked = []
    monkeypatch.setattr(window, "_ask", lambda *arguments: asked.append(arguments) or 1)
    end(window)
    window.check_disk()
    assert len(asked) == 1


def test_forced_release(window):
    begin(window)
    lock = window._lock
    QTest.mouseClick(lock.ask, LEFT)
    assert lock.accept.isVisible() and not lock.ask.isVisible()
    QTest.mouseClick(lock.cancel, LEFT)
    assert lock.active and lock.ask.isVisible()
    QTest.mouseClick(lock.ask, LEFT)
    QTest.mouseClick(lock.accept, LEFT)
    assert not lock.active and not lock.isVisible()
    assert work.read().state is State.RELEASED
    assert "強制解除しました" in window._notice.text()


def test_interrupted_work_is_released(window, work_folder):
    begin(window)
    age(work_folder, 130)
    window.check_work()
    assert window._lock.active and "自動で解除" in window._lock.detail.text()
    age(work_folder, work.TIMEOUT + 1)
    window.check_work()
    assert not window._lock.active and "途絶えた" in window._notice.text()


def test_closing_while_working(window, monkeypatch):
    """窓は作業中も閉じられ、未保存の変更の確認も操作できる。"""
    window.state.set_value("volume", 0.33, "音量")
    begin(window)
    shown = []

    def answer(box):
        box.show()
        shown.append(box.buttons()[0].isVisible())
        QTest.mouseClick(box.escapeButton(), LEFT)
        assert not box.isVisible()

    monkeypatch.setattr(QMessageBox, "exec", answer)
    window.close()
    assert shown == [True] and window.isVisible() and window._lock.active


def test_window_opens_locked_and_watches(create):  # noqa: F811
    work.begin("x")
    window = create()
    assert window._lock.isVisible() and window._lock.geometry() == window.rect()
    work.end()
    wait(lambda: not window._lock.active)
    work.begin("x")
    wait(lambda: window._lock.active)


# 作業を始めるときの確認


def attempt(action):
    """AI のコマンドの代わりに、別のスレッドで作業を始める。"""
    result = {}

    def run():
        try:
            action()
        except Exception as error:
            result["error"] = error

    thread = threading.Thread(target=run)
    thread.start()
    result["thread"] = thread
    return result


def asked(window):
    """確認が出るまで待つ。"""

    def shown():
        window.check_work()
        return window._start_request.box

    wait(shown)
    return window._start_request.box


def press(window, label):
    box = asked(window)
    assert {button.text() for button in box.buttons()} == {START, DISCARD, REFUSE}
    QTest.mouseClick(next(b for b in box.buttons() if b.text() == label), LEFT)


@pytest.mark.parametrize("action", [work.begin, work.touch])
@pytest.mark.parametrize("label", [START, DISCARD, REFUSE])
def test_unsaved_changes_are_asked(window, effect_file, action, label):  # noqa: F811
    before = load_effect(effect_file).get("volume")
    window.state.set_value("volume", 0.33, "音量")
    result = attempt(lambda: action("取得音"))
    assert "取得音" in asked(window).informativeText() and not window._lock.active
    press(window, label)
    result["thread"].join(10)
    window.check_work()
    assert window.state.modified == (label == REFUSE)
    assert (load_effect(effect_file).get("volume") == before) == (label != START)
    assert window.state.settings.get("volume") == (before if label == DISCARD else 0.33)
    assert window._lock.active == (label != REFUSE)
    if label == REFUSE:
        assert result["error"].issues[0].code == "work_refused"
        assert work.read().state is State.IDLE
    else:
        assert "error" not in result and work.read().text == "取得音"


def test_unsaved_new_document_is_discarded(window):
    window.new()
    window.state.set_value("volume", 0.33, "音量")
    result = attempt(lambda: work.begin("x"))
    press(window, DISCARD)
    result["thread"].join(10)
    assert "error" not in result and not window.state.modified and work.read().state is State.ACTIVE


def test_failed_save_does_not_start(window, monkeypatch):
    window.state.set_value("volume", 0.33, "音量")
    monkeypatch.setattr(window._start_request, "_save", lambda: False)
    result = attempt(lambda: work.begin("x"))
    press(window, START)
    result["thread"].join(10)
    assert "保存できなかった" in str(result["error"].issues[0].message)
    assert window.state.modified and work.read().state is State.IDLE


def test_unanswered_request_is_withdrawn(window, monkeypatch):
    window.state.set_value("volume", 0.33, "音量")
    work.release()
    monkeypatch.setattr(work, "WAIT", 1)
    result = attempt(lambda: work.begin("x"))
    asked(window)
    # 待っている間は、別の作業を始められない
    with pytest.raises(WorkError):
        work.begin("y")
    result["thread"].join(10)
    window.check_work()
    assert result["error"].issues[0].code == "work_waiting"
    assert window._start_request.box is None and window.state.modified and "待つのをやめた" in window._notice.text()


def test_released_state_survives_a_refusal(window):
    work.begin("x")
    work.release()
    window.state.set_value("volume", 0.33, "音量")
    result = attempt(lambda: work.begin("y"))
    press(window, REFUSE)
    result["thread"].join(10)
    assert "error" in result and work.read().state is State.RELEASED


def test_mark_follows_unsaved_changes(window, work_folder):
    marks = work_folder / "unsaved"
    window.state.set_value("volume", 0.33, "音量")
    assert len(list(marks.glob("*.lock"))) == 1
    window.state.undo()
    assert not list(marks.glob("*.lock"))
    # 異常終了した画面の目印と、途絶えた要求は、作業の開始を妨げない
    (marks / "old.lock").write_bytes(b"")
    work.begin("x")
    assert work.read().state is State.ACTIVE and not list(marks.glob("*.lock"))
