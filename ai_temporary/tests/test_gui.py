"""画面の表示と試聴。再生機器は使わず、代わりの部品で確かめる。"""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

# 画面を出さずに動かす。PySide6 を読み込む前に指定する必要がある
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QPoint, QPointF, QRect, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QPalette, QScreen
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QTabBar, QToolBar, QToolButton
from retro_synth.algorithms import algorithm_numbers, find_algorithm

from retro_sound_master.effect.document import validate
from retro_sound_master.effect.synthesis import _control, synthesize
from retro_sound_master.files.effect_file import format_json, load_effect
from retro_sound_master.gui import main_window, text, theme
from retro_sound_master.gui.app import ICON
from retro_sound_master.gui.curve_view import CurveView
from retro_sound_master.gui.curves import curve_line, to_octave
from retro_sound_master.gui.diagrams import place_operators
from retro_sound_master.gui.export_dialog import ExportSettings
from retro_sound_master.gui.main_window import MainWindow
from retro_sound_master.gui.panels import SegmentPanel
from retro_sound_master.gui.player import PlaybackError, Player
from retro_sound_master.gui.preview import Preview, audible_channels, only_segments
from retro_sound_master.gui.sound_dialog import SoundDialog

ROOT = Path(__file__).resolve().parents[2]
FILES = sorted([*ROOT.glob("Samples/*.rsm.json"), *ROOT.glob("ai_temporary/tests/references/*.rsm.json")])


def two_channels(**effect):
    return validate(
        {
            "format": "retro_sound_master",
            "version": 1,
            "tones": {"a": {"source": "psg"}, "b": {"source": "opn"}},
            "channels": [
                {
                    "id": "c1",
                    "segments": [
                        {"id": "s1", "start": 0, "length": 0.1, "tone": "a", "pitch": "A4"},
                        {"id": "s2", "start": 0.2, "length": 0.1, "tone": "b", "pitch": "C5"},
                    ],
                },
                {
                    "id": "c2",
                    "volume": 0.5,
                    "segments": [
                        {"id": "s3", "start": 0.1, "length": 0.4, "tone": "b", "pitch": 300}
                    ],
                },
            ],
            **effect,
        }
    )


# 試聴する音


def test_preview_equals_rendered_sound():
    settings = two_channels()
    preview = Preview(settings, 44100)
    expected = synthesize(settings, 44100)
    assert np.array_equal(preview.sound.samples, expected.samples)
    assert preview.sound.volume == expected.volume


def test_muted_preview_keeps_length_and_other_channels():
    settings = two_channels()
    preview = Preview(settings, 44100)
    only = {**settings, "channels": settings["channels"][:1], "duration": 0.5}
    muted = preview.mix({"c1"}).samples
    assert np.allclose(muted, synthesize(only, 44100).samples)
    assert not preview.mix(set()).samples.any()


def test_solo_has_priority_over_mute():
    settings = two_channels()
    assert audible_channels(settings, set(), set()) == {"c1", "c2"}
    assert audible_channels(settings, {"c1"}, set()) == {"c2"}
    assert audible_channels(settings, {"c1"}, {"c1"}) == {"c1"}


def test_only_segments_start_at_once():
    part, start = only_segments(two_channels(duration=0.05), ["s3"])
    sound = synthesize(part, 44100)
    assert start == 0.1 and len(sound.samples) == 17640
    assert sound.samples[:500].any()
    # 区間どうしの間隔と、チャンネルは保つ
    part, start = only_segments(two_channels(), ["s2", "s3"])
    places = [[item["start"] for item in channel["segments"]] for channel in part["channels"]]
    assert start == 0.1 and places == [[0.1], [0]]


# 曲線の表示


@pytest.mark.parametrize(
    "value",
    [
        0.5,
        {"points": [[0, 0], [0.5, 1]]},
        {"points": [[0.1, 1], [0.3, 0.2, "step"], [0.6, 0.8]]},
        {"points": [[0, 0.2, "step"], [0.05, 0.9, "step"]], "repeat": 0.1},
        {"points": [[0, 0], [0.5, 1]], "repeat": 0.3},
    ],
)
def test_drawn_curve_matches_sound(value):
    line = curve_line(value, 1.0)
    assert line[0][0] == 0 and line[-1][0] == pytest.approx(1.0)
    times, levels = zip(*line)
    rate = 1000
    expected = np.broadcast_to(_control(value, rate, rate, float), rate)
    drawn = np.interp(np.arange(rate) / rate, times, levels)
    # 段差のある時刻の前後は、描く線が縦になるため比べない
    jumps = [a for (a, x), (b, y) in zip(line, line[1:]) if b - a < 1e-9 and x != y]
    near = np.zeros(rate, dtype=bool)
    for jump in jumps:
        near |= np.abs(np.arange(rate) / rate - jump) < 0.0015
    assert np.allclose(drawn[~near], expected[~near], atol=1e-6)


def test_pitch_curve_is_drawn_in_octaves():
    line = curve_line({"points": [[0, "A4"], [1, "A5"]]}, 1.0, to_octave)
    assert line[-1][1] - line[0][1] == pytest.approx(1)


def test_fine_repetition_is_limited():
    value = {"points": [[0, 0], [0.0001, 1]], "repeat": 0.0002}
    assert len(curve_line(value, 30)) < 3000


# 接続図


@pytest.mark.parametrize(("source", "count"), [("opl2", 2), ("opl3", 4), ("opn", 4), ("dx7", 6)])
def test_operators_do_not_overlap(source, count):
    for number in algorithm_numbers(source, count):
        algorithm = find_algorithm(source, count, number)
        places = place_operators(algorithm, count)
        assert set(places) == set(range(1, count + 1))
        assert len(set(places.values())) == count
        for target, sources in algorithm.modulators.items():
            assert all(places[item][1] > places[target][1] for item in sources)


def test_text():
    assert text.milliseconds(0.0167) == "16.7 ms"
    assert text.milliseconds(0.3) == "300 ms"
    assert text.volume(0.5) == "0.5（-12.0 dB）"
    assert text.volume(0) == "0（無音）"
    assert text.pitch("A4") == "A4（440 Hz）"
    assert text.segment_value("pitch", {"points": [[0, "C5"], [1, 440]]}) == "曲線 440 Hz〜C5"


# 再生


class FakeLibrary:
    class PortAudioError(Exception):
        pass

    def __init__(self, failures=0):
        self.failures = failures
        self.refreshed = 0
        self.latency = 0.0
        self.streams = []
        self.OutputStream = self.open

    def open(self, **options):
        if self.failures:
            self.failures -= 1
            raise self.PortAudioError("機器がありません")
        stream = SimpleNamespace(
            **{**options, "latency": self.latency, "active": True}, start=lambda: None
        )
        stream.abort = stream.close = lambda: setattr(stream, "active", False)
        self.streams.append(stream)
        return stream

    def query_hostapis(self):
        return []

    def _terminate(self):
        pass

    def _initialize(self):
        self.refreshed += 1


def fake_player(failures=0):
    player = Player()
    player._library = FakeLibrary(failures)
    return player


def pull(player, frames):
    output = np.ones((frames, 1), dtype=np.int16)
    stream = player._library.streams[-1]
    stream.callback(output, frames, None, None)
    return output[:, 0]


def test_player_plays_to_the_end():
    player = fake_player()
    sound = synthesize(two_channels(), 44100)
    player.play(sound)
    parts = [pull(player, 10000)]
    assert player.playing and player.position == pytest.approx(10000 / 44100)
    while player.playing:
        parts.append(pull(player, 10000))
    played = np.concatenate(parts)
    assert np.array_equal(played[: len(sound.samples)], sound.to_pcm16())
    assert not played[len(sound.samples) :].any()


def test_player_waits_until_the_end_is_heard():
    """送り終えてから聞こえるまでの遅れの間も、機器を閉じない。閉じると音の終わりが切れる。"""
    player = fake_player()
    player._library.latency = 0.1
    sound = synthesize(two_channels(), 44100)
    player.play(sound)
    pull(player, len(sound.samples))
    stream = player._library.streams[-1]
    assert player.playing and player.position == pytest.approx(len(sound.samples) / 44100 - 0.1)
    assert not pull(player, 4410).any()
    assert not player.playing and player.position == pytest.approx(len(sound.samples) / 44100)
    # 次の音にも同じ機器を使い、しばらく使わなければ閉じる
    player.play(sound)
    assert stream.active and player._library.streams == [stream]
    player.stop()
    player.poll()
    assert stream.active and not pull(player, 100).any()
    player._last_active -= 60
    player.poll()
    assert not stream.active


def test_player_repeats_until_told():
    player = fake_player()
    sound = synthesize(two_channels(), 44100)
    count = len(sound.samples)
    player.play(sound, repeat=True)
    played = pull(player, count * 2 + 100)
    assert np.array_equal(played, np.resize(sound.to_pcm16(), len(played)))
    assert player.playing and player.position == pytest.approx(100 / 44100)
    player.set_repeat(False)
    assert not pull(player, count)[count - 100 :].any() and not player.playing


def test_player_replaces_sound_at_same_position():
    player = fake_player()
    preview = Preview(two_channels(), 44100)
    player.play(preview.sound)
    pull(player, 1000)
    muted = preview.mix({"c2"})
    player.replace(muted)
    assert np.array_equal(pull(player, 9000), muted.to_pcm16()[1000:10000])


def test_player_retries_after_devices_change():
    player = fake_player(failures=1)
    player.play(synthesize(two_channels(), 44100))
    assert player.playing and player._library.refreshed == 1


def test_player_reports_missing_device():
    with pytest.raises(PlaybackError):
        fake_player(failures=9).play(synthesize(two_channels(), 44100))


def test_player_reports_missing_library(monkeypatch):
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    with pytest.raises(PlaybackError):
        Player().prepare()


# 画面


@pytest.fixture(scope="session")
def application():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def create(application, tmp_path):
    windows = []

    def execute(player=None):
        window = MainWindow(
            player or fake_player(),
            QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat),
        )
        windows.append(window)
        window.show()
        return window

    yield execute
    for window in windows:
        # 未保存の確認で止まらないようにする
        window._may_leave = lambda: True
        window.close()


def wait(condition):
    """合成のスレッドが動けるよう、イベントを処理しながら待つ。"""
    loop = QEventLoop()
    timer = QTimer()
    timer.timeout.connect(lambda: condition() and loop.quit())
    timer.start(5)
    QTimer.singleShot(10000, loop.quit)
    loop.exec()
    timer.stop()
    assert condition()


@pytest.fixture
def effect_file(tmp_path):
    path = tmp_path / "音.rsm.json"
    path.write_bytes(format_json(two_channels()))
    return path


def copy_of(path):
    """同じ内容の、別のファイルを作る。"""
    other = path.with_name(f"別の{path.name}")
    other.write_bytes(path.read_bytes())
    return other


def test_window_without_file(create):
    window = create()
    wait(lambda: window._preview)
    assert not window._play_action.isEnabled()
    assert not window._new_action.isEnabled() and not window._undo_action.isEnabled()
    window.play()
    window.grab()


@pytest.mark.parametrize(
    "area",
    [
        QRect(0, 0, 1536, 816),
        QRect(-1536, 0, 1536, 816),
        QRect(1536, 200, 1920, 1040),
        QRect(0, 0, 1000, 600),
    ],
    ids=["primary", "left", "right", "small"],
)
def test_window_is_inside_screen(create, monkeypatch, area):
    monkeypatch.setattr(QScreen, "availableGeometry", lambda _: QRect(area))
    window = create()
    assert area.contains(window.geometry())
    # タイトルバーの分も空ける
    assert window.geometry().top() >= area.top() + 30


def test_icon_is_readable(application):
    # 画像がなくても QIcon は例外を出さないため、読めることを確かめる
    icon = QIcon(str(ICON))
    assert icon.availableSizes() == [QSize(32, 32)]
    assert icon.pixmap(QSize(32, 32)).toImage().hasAlphaChannel()


def test_default_size_does_not_depend_on_scale(create, monkeypatch):
    monkeypatch.setattr(QScreen, "availableGeometry", lambda _: QRect(0, 0, 1536, 816))
    monkeypatch.setattr(QScreen, "devicePixelRatio", lambda _: 1.25)
    assert create().size() == QSize(1280, 720)


def test_window_size_is_restored(create, monkeypatch):
    area = QRect(0, 0, 2560, 1400)
    monkeypatch.setattr(QScreen, "availableGeometry", lambda _: QRect(area))
    window = create()
    assert window.size() == QSize(1600, 900)
    window.resize(1400, 820)
    window.close()
    window = create()
    assert window.size() == QSize(1400, 820)
    # 最大化して閉じても、元に戻したときの大きさは残す
    window.showMaximized()
    window.close()
    window = create()
    assert window.isMaximized()
    window.showNormal()
    assert window.size() == QSize(1400, 820)
    window.close()
    # 画面が小さくなった場合は、収まる大きさに縮める
    area.setSize(QSize(1000, 600))
    assert area.contains(create().geometry())


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name.split(".")[0])
def test_every_file_is_shown(create, path):
    content = path.read_bytes()
    window = create()
    assert window.open(path)
    for name in [item["id"] for channel in window.state.channels for item in channel["segments"]]:
        window.state.select(name)
        # 変化曲線のすべての項目を、実際に描いて確かめる
        tabs = window.findChild(CurveView).findChild(QTabBar)
        for index in range(tabs.count()):
            tabs.setCurrentIndex(index)
            window.grab()
    wait(lambda: window._preview)
    assert "最大振幅" in window._peak_label.text()
    assert path.read_bytes() == content


def test_play_and_stop(create, effect_file):
    window = create()
    window.open(effect_file)
    # 合成が終わる前に押しても、終わりしだい鳴る
    window._play_action.trigger()
    wait(lambda: window._player.playing)
    assert window._stop_action.isEnabled()
    window._play_action.trigger()
    assert not window._player.playing
    assert not window._stop_action.isEnabled()


def test_playback_ends(create, effect_file):
    window = create()
    window.open(effect_file)
    window.play()
    wait(lambda: window._player.playing)
    while window._player.playing:
        pull(window._player, 20000)
    wait(lambda: not window._stop_action.isEnabled())


def heard(window):
    """再生が始まるのを待ち、鳴らしている音を返す。"""
    wait(lambda: window._player.playing)
    return window._player._playback.samples


def test_play_follows_the_selection(create, effect_file):
    """選んだ区間だけを鳴らし、すべて選ぶか、何も選んでいなければ全体を鳴らす。"""
    window = create()
    window.open(effect_file)
    settings = load_effect(effect_file)
    whole = synthesize(settings, 44100).to_pcm16()
    assert window.state.selection == ()
    window.play()
    assert np.array_equal(heard(window), whole)
    for names, start in ((("s2",), 0.2), (("s3", "s2"), 0.1)):
        window.state.set_selection(names)
        window.play()
        expected = synthesize(only_segments(settings, names)[0], 44100).to_pcm16()
        wait(lambda expected=expected: np.array_equal(heard(window), expected))
        # 縦線は、選んだ区間の位置から動く
        window._update_position()
        assert window._timeline._canvas._position == pytest.approx(start)
    window._all_action.trigger()
    window.play()
    assert np.array_equal(heard(window), whole) and window._playing_start == 0


def test_play_all_keeps_the_selection(create, effect_file):
    """全区間の再生は、選択を変えず、選んだ区間の再生中や合成の前でも全体を鳴らす。"""
    window = create()
    assert not window._play_all_action.isEnabled()
    window.open(effect_file)
    whole = synthesize(load_effect(effect_file), 44100).to_pcm16()
    window.state.select("s2")
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    QTest.keyClick(window, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    assert np.array_equal(heard(window), whole) and window.state.selection == ("s2",)
    window.play()
    wait(lambda: len(heard(window)) < len(whole))
    window._play_all_action.trigger()
    assert np.array_equal(heard(window), whole) and window._playing_start == 0
    window._play_action.trigger()
    assert not window._active


def test_file_status_is_not_a_button(create, effect_file):
    window = create()
    assert window._file_label.text() == "新しいサウンド" and not window._unsaved_mark.isVisible()
    window.open(effect_file)
    window.state.set_value("volume", 0.5, "音量")
    assert window._file_label.text() == "音.rsm.json" and window._unsaved_mark.isVisible()
    assert window.save() and not window._unsaved_mark.isVisible()


def test_play_is_not_started_twice(create, effect_file):
    """選んだ区間を合成している間に押すと、始めるのをやめる。"""
    window = create()
    window.open(effect_file)
    window.state.select("s2")
    window._play_action.trigger()
    assert window._play_action.text() == "■ 停止"
    window._play_action.trigger()
    assert window._play_action.text() == "▶ 再生" and not window._active
    QTest.qWait(200)
    assert not window._player.playing


def test_click_on_empty_space_clears_the_selection(create, effect_file):
    window = create()
    window.open(effect_file)
    window.state.select_all()
    canvas = window._timeline._canvas
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(round(canvas.x(0.4)), 24 + 20))
    assert window.state.selection == () and not window._remove_action.isEnabled()


def test_repeat(create, effect_file):
    window = create()
    window.open(effect_file)
    window._repeat_action.trigger()
    window.play()
    count = len(heard(window))
    pull(window._player, count + 1000)
    assert window._player.playing
    window._repeat_action.trigger()
    pull(window._player, count)
    assert not window._player.playing


def test_compare_is_disabled_without_anything_to_compare(create, effect_file):
    """新しく作ったサウンドや、変えていないサウンドでは、編集前の音を選べない。"""
    window = create()
    action = window._compare_action
    assert action.text() == "編集前の音" and not action.isEnabled()
    window.add_segment()
    assert not action.isEnabled()
    window.open(effect_file)
    assert not action.isEnabled()
    window.state.set_value("s2.volume", 0.1, "音量")
    assert action.isEnabled()
    # 保存しても、開いたときの音と比べられる
    assert window.save() and action.isEnabled()
    window._undo_action.trigger()
    assert not action.isEnabled()


def test_compare_plays_the_selected_part(create, effect_file):
    window = create()
    window.open(effect_file)
    window.state.select("s2")
    window.state.set_value("s2.volume", 0.1, "音量")
    window._compare_action.trigger()
    window.play()
    part, _ = only_segments(load_effect(effect_file), ["s2"])
    assert np.array_equal(heard(window), synthesize(part, 44100).to_pcm16())
    window.add_segment()
    window._compare_action.trigger()
    window.play()
    assert "編集前の音にはありません" in window._notice.text() and not window._active
    window._play_all_action.trigger()
    whole = synthesize(load_effect(effect_file), 44100)
    assert np.array_equal(heard(window), whole.to_pcm16())


def test_menus(create, effect_file):
    """操作は用途ごとのメニューにまとめ、よく使うものだけを外にも並べる。"""
    window = create()
    menus = {action.text(): action.menu() for action in window.menuBar().actions()}
    assert list(menus) == ["ファイル", "編集", "再生", "表示", "ヘルプ"]
    names = {name: [item.text() for item in menu.actions()] for name, menu in menus.items()}
    for label in ("新規", "開く…", "保存", "別名で保存…", "効果音を書き出し…", "音色を書き出し…"):
        assert label in names["ファイル"]
    for label in ("元に戻す", "やり直し", "区間を追加", "区間を複製", "区間を削除", "すべて選択"):
        assert label in names["編集"]
    outside = [action.text() for bar in window.findChildren(QToolBar) for action in bar.actions()]
    assert "別名で保存…" not in outside and "音色を書き出し…" not in outside
    for label in ("保存", "元に戻す", "やり直し", "▶ 再生", "区間を追加"):
        assert label in outside
    assert names["ファイル"].index("音色を書き出し…") < names["ファイル"].index("効果音を書き出し…")
    assert window._tone_action.shortcut().toString() == "Ctrl+F"
    assert "全区間を再生" in names["再生"] and "全区間を再生" in outside
    assert not window._play_all_action.icon().isNull()
    # 同じキーを、別の操作に割り当てない
    keys = [
        action.shortcut().toString()
        for action in window.findChildren(QAction)
        if not action.shortcut().isEmpty()
    ]
    assert len(keys) == len(set(keys))


def test_recent_files(create, effect_file):
    window = create()
    window._fill_recent()
    assert not window._recent.actions()[0].isEnabled()
    window.open(effect_file)
    window.new()
    window._fill_recent()
    window._recent.actions()[0].trigger()
    assert window.path == effect_file


def test_new_and_undo_are_disabled_when_useless(create, effect_file):
    window = create()
    new, undo, redo = window._new_action, window._undo_action, window._redo_action

    def enabled():
        return [action.isEnabled() for action in (new, undo, redo)]

    assert enabled() == [False, False, False]
    window.add_segment()
    assert enabled() == [True, True, False]
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    QTest.keyClick(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert enabled() == [False, False, True]
    QTest.keyClick(window, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert enabled() == [True, True, False]
    undo.trigger()
    window.open(effect_file)
    assert enabled() == [True, False, False]
    new.trigger()
    assert enabled() == [False, False, False] and window.path is None


def test_mute_while_playing(create, effect_file):
    window = create()
    window.open(effect_file)
    window.play()
    wait(lambda: window._player.playing)
    button = next(
        item for item in window.findChildren(QToolButton) if item.accessibleName() == "c1 消音"
    )
    button.click()
    assert window._player.playing
    assert np.array_equal(window._player._playback.samples, window._preview.mix({"c2"}).to_pcm16())
    # 別のファイルを開くと、消音は解除される
    window.open(copy_of(effect_file))
    assert window.state.audible == {"c1", "c2"}


def test_window_works_without_device(create, effect_file):
    window = create(fake_player(failures=99))
    window.open(effect_file)
    wait(lambda: window._preview)
    window.play()
    assert "試聴できません" in window._notice.text()
    window.state.select("s3")
    window.grab()


def test_select_by_mouse_and_keyboard(create, effect_file):
    window = create()
    window.open(effect_file)
    canvas = window._timeline._canvas
    place = QPoint(round(canvas.x(0.3)), 24 + 46 + 20)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=place)
    assert window.state.selected == "s3"
    window.state.select_next(1)
    assert window.state.selected == "s2"
    window.state.select_next(1)
    assert window.state.selected == "s2"
    wait(lambda: not window.findChild(SegmentPanel)._pending)
    labels = {label.text() for label in window.findChildren(QLabel)}
    assert "523.25 Hz" in labels


def test_zoom(create, effect_file):
    window = create()
    window.open(effect_file)
    canvas, fitted = window._timeline._canvas, window._timeline._canvas.scale
    narrow, widen = window._narrow_action, window._widen_action
    assert not narrow.isEnabled() and widen.isEnabled()
    # ホイールを上に回すと広い範囲を示し、10倍で止まる
    turn_wheel(canvas, 1)
    assert canvas.scale == pytest.approx(fitted / 1.25)
    turn_wheel(canvas, 30)
    assert canvas.scale == pytest.approx(fitted / 10) and not widen.isEnabled()
    # 下に回すと、通常の範囲まで戻る
    turn_wheel(canvas, -30)
    assert canvas.scale == pytest.approx(fitted) and not narrow.isEnabled()
    widen.trigger()
    assert canvas.scale == pytest.approx(fitted / 1.25) and narrow.isEnabled()
    narrow.trigger()
    assert canvas.scale == pytest.approx(fitted) and not narrow.isEnabled()
    # Ctrl を押している間だけ、細かい編集のために通常より大きくできる
    turn_wheel(canvas, -3, Qt.KeyboardModifier.ControlModifier)
    assert canvas.scale == pytest.approx(fitted * 1.25**3)
    turn_wheel(canvas, -1)
    assert canvas.scale == pytest.approx(fitted * 1.25**3)
    turn_wheel(canvas, 5)
    assert canvas.scale == pytest.approx(fitted)
    widen.trigger()
    window.open(copy_of(effect_file))
    assert canvas.scale == pytest.approx(fitted)


def turn_wheel(canvas, steps, keys=Qt.KeyboardModifier.NoModifier):
    """マウスのホイールを、上（正の数）か下へ回す。"""
    window = canvas.window()
    place = QPointF(canvas.parentWidget().mapTo(window, QPoint(100, 40)))
    QTest.wheelEvent(window.windowHandle(), place, QPoint(0, 120 * steps), QPoint(), keys)
    QApplication.processEvents()


def test_first_segment_is_at_the_left(create, effect_file):
    """左端は最初の区間とし、範囲を広げても変えない。前の空いた時間へはスクロールで戻れる。"""
    window = create()
    window.open(effect_file)
    for name, start in (("s2", 0.9), ("s3", 0.8), ("s1", 0.7)):
        window.state.set_value(f"{name}.start", start, "開始")
    bar, canvas = window._timeline._scroll.horizontalScrollBar(), window._timeline._canvas
    for _ in range(3):
        assert canvas.x(0.7) - bar.value() == pytest.approx(10, abs=1)
        # すべての区間が見えている
        assert canvas.x(1.2) - bar.value() <= window._timeline._scroll.viewport().width()
        window._widen_action.trigger()
    assert bar.minimum() == 0


def test_range_is_kept_while_editing(create, effect_file):
    window = create()
    window.open(effect_file)
    turn_wheel(window._timeline._canvas, 5)
    scale = window._timeline._canvas.scale
    window.state.set_value("s2.start", 0.8, "開始")
    assert window._timeline._canvas.scale == pytest.approx(scale)


def test_accent_is_kept_in_the_background(application, monkeypatch):
    """暗い配色で前面にない窓の強調色が背景と同じ色になっても、前面にあるときの色で示す。"""
    groups, roles = QPalette.ColorGroup, QPalette.ColorRole
    shown = []

    class Application:
        @staticmethod
        def palette():
            palette = QPalette()
            for role in (roles.Accent, roles.Highlight):
                palette.setColor(groups.Active, role, QColor("#4cc2ff"))
                palette.setColor(groups.Inactive, role, QColor("#1e1e1e"))
            return palette

        setPalette = shown.append

    monkeypatch.setattr(theme, "QApplication", Application)
    monkeypatch.setattr(theme, "is_dark", lambda: True)
    theme.keep_accent()
    for role in (roles.Accent, roles.Highlight):
        assert shown[-1].color(groups.Inactive, role) == QColor("#4cc2ff")
    # 明るい配色では、標準の配色に戻すだけにする
    monkeypatch.setattr(theme, "is_dark", lambda: False)
    theme.keep_accent()
    assert len(shown) == 3 and shown[-1] == QPalette()


def test_theme(create, monkeypatch):
    """配色を切り替え、次に開いたときも使う。"""
    # 試験用の画面では Qt の配色を変えられないため、選んだ配色だけを確かめる
    themes = []
    monkeypatch.setattr(main_window, "apply_theme", themes.append)
    monkeypatch.setattr(main_window, "is_dark", lambda: themes[-1] == "dark")
    window = create()
    assert themes == [""] and window._light_action.isChecked()
    for _ in range(2):
        window._dark_action.trigger()
        assert window._dark_action.isChecked() and not window._light_action.isChecked()
    assert create()._dark_action.isChecked() and themes == ["", "dark", "dark", "dark"]
    window._light_action.trigger()
    assert themes[-1] == "light" and window._light_action.isChecked()


def test_invalid_file_keeps_current_content(create, effect_file, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append(box.text()))
    window = create()
    window.open(effect_file)
    broken = tmp_path / "broken.rsm.json"
    broken.write_text('{"format": "retro_sound_master"', encoding="utf-8")
    assert not window.open(broken)
    assert "broken.rsm.json" in shown[0]
    assert window.path == effect_file.resolve()
    assert window.state.settings == load_effect(effect_file)


def test_clipping_is_shown(create, tmp_path):
    path = tmp_path / "loud.rsm.json"
    settings = two_channels(volume=1)
    settings["channels"][1]["volume"] = 1
    path.write_bytes(format_json(settings))
    window = create()
    window.open(path)
    wait(lambda: window._preview)
    assert window._preview.sound.clipping
    assert "音割れあり" in window._clipping_label.text()


# 編集と保存


def test_edit_undo_and_save(create, effect_file):
    window = create()
    window.open(effect_file)
    before = window.state.settings
    for number in range(120):
        assert window.state.set_value("s3.start", 0.1 + (number + 1) / 1000, "開始")
    assert window.state.modified
    assert window.save() and not window.state.modified
    assert load_effect(effect_file) == window.state.settings
    for _ in range(120):
        window.state.undo()
    assert window.state.settings == before and window.state.modified
    window.state.redo()
    assert window.state.settings["channels"][1]["segments"][0]["start"] == 0.101


def test_edit_changes_only_the_target(create, effect_file):
    window = create()
    window.open(effect_file)
    window.state.select("s3")
    window.state.set_value("s3.volume", 0.4, "音量")
    expected = two_channels()
    expected["channels"][1]["segments"][0]["volume"] = 0.4
    assert window.state.settings == validate(expected)
    assert not window.state.set_value("s1.length", 0.5, "長さ")
    assert window.state.settings == validate(expected)


def test_outside_update_is_loaded_and_undoable(create, effect_file):
    window = create()
    window.open(effect_file)
    before = window.state.settings
    effect_file.write_bytes(format_json(two_channels(volume=0.3)))
    window.check_disk()
    assert window.state.settings["volume"] == 0.3 and not window.state.modified
    window.state.undo()
    assert window.state.settings == before and window.state.modified


@pytest.mark.parametrize(("answer", "screen", "disk"), [(0, 0.3, 0.3), (2, 0.5, 0.5), (3, 0.5, 0.3)])
def test_conflict(create, effect_file, monkeypatch, answer, screen, disk):
    window = create()
    window.open(effect_file)
    window.state.set_value("volume", 0.5, "音量")
    effect_file.write_bytes(format_json(two_channels(volume=0.3)))
    monkeypatch.setattr(window, "_ask", lambda *_: answer)
    # 定期の確認より先に保存しても、必ず尋ねる
    assert window.save() == (answer != 3)
    assert window.state.settings["volume"] == screen
    assert load_effect(effect_file)["volume"] == disk


def test_broken_or_missing_file_keeps_screen(create, effect_file, monkeypatch):
    window = create()
    window.open(effect_file)
    before = window.state.settings
    effect_file.write_text("{", encoding="utf-8")
    window.check_disk()
    assert "誤り" in window._notice.text() and window.state.settings is before
    effect_file.unlink()
    monkeypatch.setattr(window, "_ask", lambda *_: 1)
    window.check_disk()
    window.check_disk()
    assert window.state.settings is before and window.state.modified


def test_export(create, effect_file, tmp_path, monkeypatch):
    window = create()
    window.open(effect_file)
    path = tmp_path / "音.wav"
    monkeypatch.setattr(window, "_ask_export", lambda: ExportSettings("wav", 44100, 6))
    monkeypatch.setattr(window, "_choose_destination", lambda *_: path)
    monkeypatch.setattr(window, "_ask", lambda *_: 0)
    window.export()
    wait(lambda: not window._exporting)
    assert path.stat().st_size > 44


def test_duration_and_compare(create, effect_file, monkeypatch):
    window = create()
    window.open(effect_file)
    original = synthesize(window.state.original, 44100)

    def change(length):
        def fill(dialog):
            dialog.automatic.setChecked(not length)
            dialog.length.setText(length)
            dialog.accept()
            return dialog.result()

        monkeypatch.setattr(SoundDialog, "exec", fill)
        window.edit_sound()

    change("80")
    assert window.state.settings["duration"] == 0.08
    window._compare_action.trigger()
    wait(lambda: window._preview)
    window.play()
    wait(lambda: window._player.playing)
    assert np.array_equal(window._player._playback.samples, original.to_pcm16())
    # 編集すると、現在の音に戻る
    change("")
    assert "duration" not in window.state.settings
    assert not window._compare_action.isChecked()


def test_sound_settings(create, effect_file, monkeypatch):
    """名前、メモ、音量、長さを、1 回の操作で変える。"""
    window = create()
    window.open(effect_file)
    before = window.state.settings

    def show(fill):
        monkeypatch.setattr(SoundDialog, "exec", lambda dialog: (fill(dialog), dialog.accept(), dialog.result())[-1])
        window.edit_sound()

    show(lambda dialog: None)
    assert window.state.settings == before and not window._undo_action.isEnabled()

    def fill(dialog):
        dialog.name.setText(" 拾う音 ")
        dialog.memo.setPlainText("1 行目\n2 行目")
        dialog.volume.setValue(0.55)
        dialog.automatic.setChecked(False)
        dialog.length.setText("250")

    show(fill)
    settings = window.state.settings
    assert [settings[name] for name in ("name", "memo", "volume", "duration")] == ["拾う音", "1 行目\n2 行目", 0.55, 0.25]
    window._undo_action.trigger()
    assert window.state.settings == before
    window._redo_action.trigger()

    # 誤りがあれば、閉じずに理由を示し、何も変えない
    dialog = SoundDialog(window, window.state)
    dialog.name.setText("別の名前")
    dialog.length.setText("x")
    dialog.accept()
    assert dialog.result() == 0 and "数値" in dialog.problem.text()
    assert window.state.settings == settings

    def clear(dialog):
        dialog.name.clear()
        dialog.memo.clear()
        dialog.automatic.setChecked(True)

    show(clear)
    assert not {"name", "memo", "duration"} & set(window.state.settings)


def test_file_menu(create):
    """RetroMusicMaster に近い並びにする。"""
    window = create()
    menu = window.menuBar().actions()[0].menu()
    assert [action.text() for action in menu.actions()] == [
        "新規", "開く…", "最近使ったサウンド", "",
        "保存", "別名で保存…", "すべて保存", "サウンドを複製", "音色を書き出し…", "効果音を書き出し…", "",
        "サウンドの設定…", "",
        "サウンドを閉じる", "終了",
    ]  # fmt: skip


def test_play_after_edit(create, effect_file):
    window = create()
    window.open(effect_file)
    window.state.set_value("volume", 0.5, "音量")
    wait(lambda: window._preview)
    assert not window._player.playing
    window._auto.setChecked(True)
    window.state.set_value("volume", 0.4, "音量")
    wait(lambda: window._player.playing)


def test_close_with_unsaved_changes(create, effect_file, monkeypatch):
    window = create()
    window.open(effect_file)
    window.state.set_value("volume", 0.5, "音量")
    monkeypatch.setattr(window, "_ask", lambda *_: 2)
    assert not window.close()
    monkeypatch.setattr(window, "_ask", lambda *_: 0)
    assert window.close()
    assert load_effect(effect_file)["volume"] == 0.5


def test_add_duplicate_remove(create):
    window = create()
    window.add_segment()
    window._duplicate()
    assert [item["start"] for item in window.state.ordered()] == [0, 0.1]
    window._remove()
    assert len(window.state.ordered()) == 1


def test_drag_segment(create, effect_file):
    window = create()
    window.open(effect_file)
    canvas = window._timeline._canvas
    y = 24 + 46 + 20
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(round(canvas.x(0.3)), y))
    QTest.mouseMove(canvas, QPoint(round(canvas.x(0.45)), y))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(round(canvas.x(0.45)), y))
    start = window.state.find_segment("s3")[1]["start"]
    assert start == pytest.approx(0.25, abs=0.02)


# 起動


def launch(*arguments):
    process = subprocess.Popen(
        [sys.executable, "-I", "-X", "utf8", "-m", "retro_sound_master.gui", *arguments],
        stdout=subprocess.PIPE,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
    )
    try:
        return json.loads(process.stdout.readline())
    finally:
        process.kill()
        process.stdout.close()
        process.wait()


def test_launch(effect_file):
    assert launch(str(effect_file))["code"] == "ready"
    assert launch()["code"] == "ready"


def test_command_checks_file_before_launch(run):
    code, document = run("gui", "nothing.rsm.json")
    assert (code, document["errors"][0]["code"]) == (3, "file_not_found")


def started(monkeypatch, line):
    def popen(_command, **_options):
        reader, writer = os.pipe()
        os.write(writer, line)
        os.close(writer)
        return SimpleNamespace(stdout=os.fdopen(reader, "rb"))

    monkeypatch.setattr(subprocess, "Popen", popen)


def test_command_reports_launch(run, monkeypatch):
    started(monkeypatch, b'{"code": "ready", "message": ""}\n')
    code, document = run("gui")
    assert (code, document["result"]["started"]) == (0, True)
    started(monkeypatch, b'{"code": "library_missing", "message": "setup.bat"}\n')
    code, document = run("gui")
    assert (code, document["errors"][0]["code"]) == (4, "library_missing")
    started(monkeypatch, b"")
    assert run("gui")[0] == 5
