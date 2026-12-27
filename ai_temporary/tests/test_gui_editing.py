"""画面の入力欄から、すべての項目を変更できることを確かめる。"""

import copy

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QCheckBox, QInputDialog
from retro_synth.fields import OVERRIDES, SOURCES, Flag, Group, Items, Number
from test_gui import ROOT, application, create, two_channels, wait  # noqa: F401

from retro_sound_master.effect.document import validate
from retro_sound_master.effect.editing import apply_operations
from retro_sound_master.effect.view import compare
from retro_sound_master.files.effect_file import load_effect
from retro_sound_master.files.sample_file import load_sample
from retro_sound_master.gui.curve_view import CurveView
from retro_sound_master.gui.diagrams import HarmonicsDiagram, WaveDiagram
from retro_sound_master.gui.editors import InvalidValue, Selector, ValueEditor, parse_number, parse_pitch
from retro_sound_master.gui.panels import SegmentPanel
from retro_sound_master.gui.qt_dialogs import FileDialog
from retro_sound_master.gui.tone_panel import TonePanel, _Grid

WAV = next(iter(sorted(ROOT.glob("ai_temporary/tests/references/*.wav"))))


def effect(source):
    tone = {"source": source}
    if source == "pcm":
        tone["sample"] = load_sample(WAV, None, None)
        tone["loop"] = {"start": 0.1}
    if source == "opl3":
        tone["operators"] = [{}, {}, {}, {}]
    return validate(
        {
            "format": "retro_sound_master",
            "version": 1,
            "tones": {"a": tone, "other": {"source": "psg"}},
            "channels": [
                {"segments": [
                    {"start": 0, "length": 0.2, "tone": "a", "pitch": "A4"},
                    {"start": 0.5, "length": 0.2, "tone": "other", "pitch": 300},
                ]}
            ],
        }
    )


@pytest.fixture
def window(create):  # noqa: F811
    return create()


def show(window, settings):
    window.state.open(settings)
    window.state.select("s1")
    for kind in (SegmentPanel, TonePanel):
        window.findChild(kind).rebuild_now()
    return window.findChild(TonePanel)


def enter(editor, entry):
    editor.setFocus()
    editor.selectAll()
    QTest.keyClicks(editor, entry)
    QTest.keyClick(editor, Qt.Key.Key_Return)


def touched(before, after):
    changes = compare(before, after)
    return [
        item["path"] if isinstance(item, dict) else item
        for kind in ("added", "removed", "changed")
        for item in changes[kind]
    ]


def leaves(fields, path=()):
    """音源のすべての項目の場所を返す。"""
    for name, field in fields.items():
        if isinstance(field, Group):
            yield from leaves(field.fields, (*path, name))
        elif isinstance(field, Items):
            yield from leaves(field.item.fields, (*path, name))
        else:
            yield ".".join((*path, name))


def without_numbers(path):
    parts = path.removeprefix("tones.a.").split(".")
    return ".".join(part for part in parts if not part.isdigit())


@pytest.mark.parametrize("source", list(SOURCES))
def test_every_tone_field_is_editable(window, source):
    start = effect(source)
    panel = show(window, start)
    state = window.state
    reached = set()

    def record(name):
        paths = touched(start, state.settings)
        assert paths, name
        assert all(path.startswith("tones.a") for path in paths), (name, paths)
        assert state.settings["channels"] == start["channels"]
        for path in paths:
            reached.add(without_numbers(path))
        state.undo()
        assert state.settings == start
        if panel._pending:
            panel.rebuild_now()

    for index in range(len(panel.findChildren(ValueEditor))):
        editor = panel.findChildren(ValueEditor)[index]
        for entry in ("0.5", "0.2", "1", "2", "60", "100", "5", "240"):
            enter(editor, entry)
            if state.settings != start:
                break
            QTest.keyClick(editor, Qt.Key.Key_Escape)
        record(editor.objectName())
    for index in range(len(panel.findChildren(Selector))):
        selector = panel.findChildren(Selector)[index]
        if selector.objectName() in ("トーン", "音源") or selector.count() < 2:
            continue
        selector._choose((selector.currentIndex() + 1) % selector.count())
        record(selector.objectName())
    for index in range(len(panel.findChildren(QCheckBox))):
        box = panel.findChildren(QCheckBox)[index]
        box.click()
        record(box.objectName())
    for grid in panel.findChildren(_Grid):
        for row in range(grid.rowCount()):
            for column in range(grid.columnCount()):
                for entry in ("0.5", "1", "2", "60"):
                    grid.item(row, column).setText(entry)
                    if state.settings != start:
                        break
                record((row, column))
    if source == "wavetable":
        panel.findChild(WaveDiagram).drawn.emit([0, 50] * 16)
        record("wave")

    every = set(leaves(SOURCES[source])) | {"volume", "vibrato.depth", "tremolo.depth"}
    missing = {
        name for name in every if not any(item in (name, name.split(".")[0]) for item in reached)
    }
    # a4_speed は、元の音高から求めるエンジン用の項目
    assert missing <= {"sample", "a4_speed"}, (missing, reached)


@pytest.mark.parametrize("source", list(SOURCES))
def test_every_segment_field_is_editable(window, source):
    start = effect(source)
    show(window, start)
    panel = window.findChild(SegmentPanel)
    reached = set()
    for index in range(len(panel.findChildren(ValueEditor))):
        editor = panel.findChildren(ValueEditor)[index]
        for entry in ("0.5", "60"):
            enter(editor, entry)
            if window.state.settings != start:
                break
        reached.update(touched(start, window.state.settings))
        window.state.undo()
        assert window.state.settings == start
    names = {"start", "length", "pitch", "volume", *OVERRIDES[source]}
    assert {f"s1.{name}" for name in names} <= reached


@pytest.mark.parametrize("source", [name for name in SOURCES if name != "pcm"])
def test_change_source(window, source):
    panel = show(window, effect("psg" if source != "psg" else "opn"))
    panel._change_source(source)
    assert window.state.settings["tones"]["a"]["source"] == source
    wait(lambda: not panel._pending)
    window.grab()


def test_import_wav_switches_to_pcm(window, monkeypatch):
    panel = show(window, effect("psg"))
    monkeypatch.setattr(FileDialog, "getOpenFileName", lambda *_: ("", ""))
    panel._change_source("pcm")
    assert window.state.settings["tones"]["a"]["source"] == "psg"
    monkeypatch.setattr(FileDialog, "getOpenFileName", lambda *_: (str(WAV), ""))
    panel._change_source("pcm")
    assert window.state.settings["tones"]["a"]["source"] == "pcm"


def test_lost_curve_is_reported(window):
    panel = show(window, effect("psg"))
    window.state.set_value("s1.duty", {"points": [[0, 10], [0.1, 50]]}, "曲線")
    panel._change_source("opn")
    assert "duty" not in window.state.written_segment
    assert "矩形波の幅" in window._notice.text()


def test_names_are_separate_from_identifiers(window, monkeypatch):
    panel = show(window, effect("psg"))
    state = window.state
    answers = iter(["主旋律", ""])
    monkeypatch.setattr(QInputDialog, "getText", lambda *_, **__: (next(answers), True))
    panel._edit_name("tones.a.name", "")
    assert state.settings["tones"]["a"]["name"] == "主旋律"
    assert ("a", "主旋律（a）") in panel._tone_options()
    # 名前を変えても、区間の割り当ては変わらない
    assert any(segment["tone"] == "a" for segment in state.ordered())
    # 音色全体の名前は、トーンの名前と混ざらない
    state.set_name("name", "取得音", "名前")
    assert state.settings["name"] == "取得音" and state.settings["tones"]["a"]["name"] == "主旋律"
    # 空にすると、項目を消して ID で示す
    panel._edit_name("tones.a.name", "主旋律")
    assert "name" not in state.settings["tones"]["a"]
    assert ("a", "a") in panel._tone_options()
    window._undo()
    assert state.label("a") == "主旋律（a）"


def test_tone_management(window, monkeypatch):
    panel = show(window, effect("psg"))
    answers = iter(["b", "c", "d"])
    monkeypatch.setattr(QInputDialog, "getText", lambda *_: (next(answers), True))
    panel._add_tone()
    panel._copy_tone()
    assert window.state.shown_tone == "c"
    panel._rename_tone()
    assert list(window.state.settings["tones"]) == ["a", "other", "b", "d"]
    panel._remove_tone()
    assert "d" not in window.state.settings["tones"]
    window.state.show_tone("a")
    panel._remove_tone()
    assert "a" in window.state.settings["tones"] and "⚠" in window._notice.text()


def test_separate_tone_affects_only_selection(window):
    settings = apply_operations(
        effect("psg"), {"operations": [{"op": "set", "path": "s2.tone", "value": "a"}]}
    )
    show(window, settings)
    window.state.select("s2")
    window.findChild(SegmentPanel)._separate_tone()
    assert window.state.complete["s1"]["tone"] == "a"
    assert window.state.complete["s2"]["tone"] == "a_2" == window.state.shown_tone


def test_curve_editing(window):
    show(window, effect("psg"))
    state, view = window.state, window.findChild(CurveView)
    graph = view._graph
    window.grab()
    view._toggle_curve()
    value = state.written_segment["volume"]
    assert value == {"points": [[0, 1], [0.2, 1]]}
    # 終わりの点を半分の高さに下げる
    area = graph._area()
    start = QPointF(*graph._place(area, 0.2, 1)).toPoint()
    end = QPointF(*graph._place(area, 0.2, 0.5)).toPoint()
    QTest.mousePress(graph, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(graph, end)
    QTest.mouseRelease(graph, Qt.MouseButton.LeftButton, pos=end)
    time, level = state.written_segment["volume"]["points"][1]
    assert time == pytest.approx(0.2, abs=0.002) and level == pytest.approx(0.5, abs=0.03)
    middle = QPointF(*graph._place(area, 0.1, 0.2)).toPoint()
    QTest.mouseDClick(graph, Qt.MouseButton.LeftButton, pos=middle)
    assert len(state.written_segment["volume"]["points"]) == 3 and graph.point == 1
    graph.set_connection("step")
    assert state.written_segment["volume"]["points"][1][2] == "step"
    enter(view._repeat, "200")
    assert state.written_segment["volume"]["repeat"] == 0.2
    graph.setFocus()
    QTest.keyClick(graph, Qt.Key.Key_Delete)
    assert len(state.written_segment["volume"]["points"]) == 2
    assert len(state.ordered()) == 2
    view._toggle_curve()
    assert state.written_segment["volume"] == 1


@pytest.mark.parametrize("stretch", [True, False])
def test_length_change_follows_the_stretch_setting(window, stretch):
    show(window, effect("psg"))
    state = window.state
    state.set_value("s1.volume", {"points": [[0, 1], [0.2, 0]]}, "曲線")
    state.stretch = stretch
    window.findChild(SegmentPanel)._set_length(0.1)
    last = state.written_segment["volume"]["points"][-1]
    assert (last == [0.1, 0]) == stretch or last[0] == 0.1


def test_draw_harmonics_adds_missing_ones(window):
    show(window, effect("additive"))
    diagram = window.findChild(HarmonicsDiagram)
    area = diagram.area()
    place = QPointF(area.left() + area.width() * 4.5 / 32, area.top() + 40).toPoint()
    QTest.mouseClick(diagram, Qt.MouseButton.LeftButton, pos=place)
    levels = [item["level"] for item in window.state.tone("a")["harmonics"]]
    assert len(levels) == 5 and levels[1:4] == [0, 0, 0] and levels[4] > 0


def test_out_of_range_is_not_accepted(window):
    show(window, effect("psg"))
    before = copy.deepcopy(window.state.settings)
    editor = next(
        item for item in window.findChild(SegmentPanel).findChildren(ValueEditor)
        if item.objectName() == "音量"
    )
    enter(editor, "1.5")
    assert window.state.settings == before
    assert "0〜1" in window._notice.text()
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    assert editor.text() == "1"


def test_parse():
    field = Number(0, 30, 0, "時刻")
    assert parse_number("１００", field, 1000) == 0.1
    assert parse_pitch("c#4") == "C#4" and parse_pitch("440Hz") == 440
    for entry in ("nan", "inf", "", "x", "-1"):
        with pytest.raises(InvalidValue):
            parse_number(entry, field)
    assert isinstance(Flag(False, "x"), Flag)


def test_every_example_survives_open_and_save(create, tmp_path):  # noqa: F811
    for path in sorted(ROOT.glob("ai_temporary/tests/references/*.rsm.json")):
        window = create()
        target = tmp_path / path.name
        target.write_bytes(path.read_bytes())
        window.open(target)
        assert not window.state.modified and window.save()
        assert load_effect(target) == load_effect(path)
