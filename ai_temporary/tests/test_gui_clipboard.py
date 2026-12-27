"""発音区間、トーン、変化曲線のコピーと貼り付け。"""

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from test_gui import application, create, wait  # noqa: F401
from test_gui_tabs import names, show, window  # noqa: F401

from retro_sound_master.effect.document import MAXIMUM_CHANNELS, validate
from retro_sound_master.effect.editing import apply_operations
from retro_sound_master.effect.synthesis import synthesize
from retro_sound_master.files.effect_file import format_json
from retro_sound_master.gui.clipboard import clip_segments, find_tone, paste_segments
from retro_sound_master.gui.preview import only_segments

CURVE = {"points": [[0, 1], [0.05, 0.5, "step"], [0.1, 0]]}


def segment(start, tone="a", length=0.1, **values):
    return {"start": start, "length": length, "tone": tone, "pitch": "A4", **values}


def effect(*channels, tones=None, **values):
    return validate(
        {
            "format": "retro_sound_master",
            "version": 2,
            "tones": tones or {"a": {"source": "psg"}},
            "channels": [{"segments": list(items)} for items in channels],
            **values,
        }
    )


def pasted(target, clip, place=None):
    steps = paste_segments(target, clip, place)
    return apply_operations(target, {"operations": steps})


def places(settings):
    return [[item["start"] for item in channel["segments"]] for channel in settings["channels"]]


# 置く場所


def test_same_time_when_free():
    source = effect([segment(0.1), segment(0.3)], [segment(0.2)])
    clip = clip_segments(source, ["s1", "s2", "s3"])
    assert places(pasted(effect([], []), clip)) == [[0.1, 0.3], [0.2]]
    # チャンネルが足りなければ加える
    assert places(pasted(effect([]), clip)) == [[0.1, 0.3], [0.2]]


def test_overlap_moves_to_another_channel():
    clip = clip_segments(effect([segment(0.1)]), ["s1"])
    assert places(pasted(effect([segment(0.15)], []), clip)) == [[0.15], [0.1]]
    # 端が接するだけなら、同じチャンネルに置ける
    assert places(pasted(effect([segment(0.2)]), clip)) == [[0.2, 0.1]]
    source = effect([segment(0.1)])
    source = {**source, "channels": [{**source["channels"][0], "volume": 0.3, "memo": "低音"}]}
    added = pasted(effect([segment(0.15)]), clip_segments(source, ["s1"]))["channels"][1]
    assert added["volume"] == 0.3 and added["memo"] == "低音"


def test_full_channels_move_later():
    full = effect(*[[segment(0.1), segment(0.25)] for _ in range(MAXIMUM_CHANNELS)])
    clip = clip_segments(effect([segment(0.05), segment(0.2, length=0.04)]), ["s1", "s2"])
    result = pasted(full, clip)
    assert places(result)[0] == [0.1, 0.25, 0.35, 0.5]
    assert all(row == [0.1, 0.25] for row in places(result)[1:])


def test_same_content_goes_after():
    source = effect([segment(0), segment(0.1)], [segment(0.05)])
    clip = clip_segments(source, ["s1", "s2", "s3"])
    once = pasted(source, clip)
    assert places(once) == [[0, 0.1, 0.2, 0.3], [0.05, 0.25]]
    assert len(once["channels"]) == 2


def test_no_room():
    long = effect(*[[segment(0, length=30)] for _ in range(MAXIMUM_CHANNELS)])
    assert paste_segments(long, clip_segments(effect([segment(0.1)]), ["s1"])) is None


def test_clicked_place():
    source = effect([segment(0.1)], [segment(0.2)])
    clip = clip_segments(source, ["s1", "s2"])
    target = effect([], [], [segment(2)])
    assert places(pasted(target, clip, (1, 0.5))) == [[], [0.5], [2, 0.6]]
    # 時刻を先に戻すこともできる
    assert places(pasted(target, clip, (0, 0))) == [[0], [0.1], [2]]


# トーン


def test_tone_is_matched_by_sound():
    named = {"source": "psg", "name": "主旋律", "volume": 1}
    target = effect([], tones={"x": {"source": "opn"}, "lead": {"source": "psg"}})
    assert find_tone(target, "a", named) == "lead"
    assert find_tone(target, "lead", {"source": "psg", "duty": 12.5}) is None
    both = effect([], tones={"x": {"source": "psg"}, "a": {"source": "psg"}})
    assert find_tone(both, "a", {"source": "psg"}) == "a"


def test_missing_tones_are_added():
    tones = {"a": {"source": "psg", "duty": 25, "name": "細い音"}, "b": {"source": "opn"}, "c": {"source": "dx7"}}
    source = effect([segment(0), segment(0.1, "b")], tones=tones)
    target = effect([segment(0.5), segment(0.7, "a_2")], tones={"a": {"source": "psg"}, "a_2": {"source": "opl2"}})
    result = pasted(target, clip_segments(source, ["s1", "s2"]))
    # 同じ ID の別のトーンは変えず、番号を付けて加える。使っていないトーンは運ばない
    assert list(result["tones"]) == ["a", "a_2", "a_3", "b"]
    assert result["tones"]["a_3"] == source["tones"]["a"]
    assert result["tones"]["a"] == target["tones"]["a"]
    assert [item["tone"] for item in result["channels"][0]["segments"]] == ["a", "a_2", "a_3", "b"]


def test_pasted_sound_is_the_same():
    tones = {"a": {"source": "psg", "duty": 25}, "b": {"source": "opn"}}
    source = effect([segment(0, volume=CURVE, duty=12.5)], [segment(0.05, "b", modulation=0.5)], tones=tones)
    target = effect([segment(1)], tones={"a": {"source": "additive"}})
    result = pasted(target, clip_segments(source, ["s1", "s2"]))
    new = [item["id"] for channel in result["channels"] for item in channel["segments"] if item["start"] < 1]
    part, _ = only_segments(result, new)
    assert np.allclose(synthesize(part, 44100).samples, synthesize(source, 44100).samples)


# 画面


@pytest.fixture
def files(tmp_path):
    first = effect(
        [segment(0, volume=CURVE), segment(0.2)], [segment(0.1, "b")],
        tones={"a": {"source": "psg", "duty": 25}, "b": {"source": "opn"}},
    )  # fmt: skip
    second = effect([segment(0.3)])
    paths = [tmp_path / "甲.rsm.json", tmp_path / "乙.rsm.json"]
    for path, settings in zip(paths, (first, second)):
        path.write_bytes(format_json(settings))
    return paths


@pytest.fixture
def opened(window, files):  # noqa: F811
    for path in files:
        assert window.open(path)
    show(window, 0)
    return window


def test_segments_between_tabs(opened, files):
    state, before = opened.state, [path.read_bytes() for path in files]
    assert not opened._paste_action.isEnabled()
    state.set_selection(("s1", "s3"))
    opened._clip_action.trigger()
    assert names(opened) == ["甲", "乙"]
    # コピーした後に元を変えても、貼り付ける内容は変わらない
    state.set_value("s1.volume", 0.1, "音量")
    state.set_value("tones.a.duty", 75, "幅")
    show(opened, 1)
    opened._paste_action.trigger()
    assert places(state.settings) == [[0.3, 0], [0.1]]
    assert state.settings["tones"]["a_2"]["duty"] == 25 and "a_2" in opened._notice.text()
    assert state.segment["tone"] == "b" and len(state.selection) == 2
    assert state.written_segment["start"] == 0.1
    assert names(opened) == ["甲*", "乙*"]
    # トーンも含めて、1 回で取り消せる。保存するまでファイルは変わらない
    opened._undo_action.trigger()
    assert list(state.settings["tones"]) == ["a"] and names(opened) == ["甲*", "乙"]
    assert [path.read_bytes() for path in files] == before


def test_clip_remains_after_close(opened):
    opened.state.select("s2")
    opened._clip_action.trigger()
    assert opened.close_effect() and names(opened) == ["乙"]
    opened._paste_action.trigger()
    assert places(opened.state.settings) == [[0.3, 0.2]]


def test_cut_and_keys(opened):
    state = opened.state
    state.select("s2")
    opened.activateWindow()
    assert QTest.qWaitForWindowActive(opened)
    opened._timeline.take_focus()
    control = Qt.KeyboardModifier.ControlModifier
    QTest.keyClick(opened, Qt.Key.Key_X, control)
    assert places(state.settings) == [[0], [0.1]] and not opened._cut_action.isEnabled()
    QTest.keyClick(opened, Qt.Key.Key_V, control)
    assert places(state.settings) == [[0, 0.2], [0.1]]
    QTest.keyClick(opened, Qt.Key.Key_C, control)
    QTest.keyClick(opened, Qt.Key.Key_V, control)
    assert places(state.settings) == [[0, 0.2, 0.3], [0.1]]


def test_text_field_keeps_its_keys(opened, application):  # noqa: F811
    """入力欄での Ctrl＋V は、区間ではなく文字を貼り付ける。"""
    opened.state.select("s2")
    opened._clip_action.trigger()
    before = opened.state.settings
    opened.activateWindow()
    assert QTest.qWaitForWindowActive(opened)
    application.clipboard().setText("0.4")
    opened._volume.setFocus()
    opened._volume.selectAll()
    QTest.keyClick(opened._volume, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert opened._volume.text() == "0.4" and opened.state.settings is before
    opened._volume.setText("0.7")


def test_context_menu_pastes_there(opened):
    opened.state.select("s2")
    opened._clip_action.trigger()
    show(opened, 1)
    canvas, asked = opened._timeline._canvas, []
    opened._timeline.menu_requested.disconnect()
    opened._timeline.menu_requested.connect(lambda *items: asked.append(items))
    point = QPoint(round(canvas.x(0.45)), 40)
    canvas.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, point))
    _, row, start = asked[0]
    assert row == 0 and start == pytest.approx(0.45, abs=0.002)
    # 区間の上では、その区間を選ぶ
    assert opened.state.selection == ("s1",)
    menu = opened._segment_menu(row, start)
    paste = next(item for item in menu.actions() if item.text() == "ここに貼り付け")
    paste.trigger()
    assert places(opened.state.settings) == [[0.3, start]]
    menu.close()


def test_tone_between_tabs(opened):
    state = opened.state
    state.show_tone("b")
    opened._clip_tone_action.trigger()
    # 同じ音のトーンがあれば加えない
    opened._paste_tone_action.trigger()
    assert "加えていません" in opened._notice.text() and not state.modified
    show(opened, 1)
    opened._paste_tone_action.trigger()
    assert state.settings["tones"]["b"] == {"source": "opn"} and state.shown_tone == "b"
    # 区間が使うトーンは変えない
    assert state.usage("b") == 0 and names(opened) == ["甲", "乙*"]


def test_curve_between_tabs(opened):
    state, curves = opened.state, opened._curves
    state.select("s2")
    assert not opened._clip_curve_action.isEnabled()
    state.select("s1")
    assert opened._clip_curve_action.isEnabled()
    opened._clip_curve_action.trigger()
    show(opened, 1)
    state.set_value("s1.length", 0.2, "長さ")
    curves._tabs.setCurrentIndex(1)
    opened._paste_curve_action.trigger()
    fitted = {"points": [[0, 1], [0.1, 0.5, "step"], [0.2, 0]]}
    assert state.settings["channels"][0]["segments"][0]["volume"] == fitted
    # 貼り付けた項目を示す
    assert curves._name == "volume"
    curves.paste(False)
    assert state.settings["channels"][0]["segments"][0]["volume"] == CURVE


def test_repeating_curve_keeps_period(opened):
    state = opened.state
    value = {"points": [[0, "A4"], [0.01, "C5"]], "repeat": 0.02}
    state.select("s1")
    state.set_value("s1.pitch", value, "音程")
    state.copy_curve("pitch")
    state.set_value("s2.length", 0.3, "長さ")
    state.select("s2")
    assert state.paste_curve(True) and state.written_segment["pitch"] == value


def test_curve_needs_the_same_item(opened):
    state = opened.state
    state.select("s1")
    state.set_value("s1.duty", {"points": [[0, 50], [0.1, 10]]}, "幅")
    state.copy_curve("duty")
    assert opened._paste_curve_action.isEnabled()
    # FM のトーンには、矩形波の幅がない
    state.select("s3")
    assert not opened._paste_curve_action.isEnabled()
    before = state.settings
    assert not state.paste_curve(True) and state.settings is before
    assert "矩形波の幅" in opened._notice.text()
    state.set_selection(())
    assert not opened._paste_curve_action.isEnabled()
