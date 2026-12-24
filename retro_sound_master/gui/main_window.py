"""主画面。"""

import json
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QDragEnterEvent,
    QDropEvent,
    QKeySequence,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QToolBar,
    QToolButton,
    QWidget,
)

from retro_sound_master import work
from retro_sound_master.effect.document import EFFECT_VOLUME, LENGTH, Settings, new_settings
from retro_sound_master.effect.synthesis import SAMPLE_RATES, Sound, synthesize
from retro_sound_master.effect.tone_export import export_tone
from retro_sound_master.files.audio_file import (
    DEFAULT_QUALITY,
    MAXIMUM_QUALITY,
    AudioData,
    encode_ogg,
    encode_wav,
    save_audio,
)
from retro_sound_master.files.effect_file import EXTENSION
from retro_sound_master.files.ogg_library import find_problem
from retro_sound_master.files.tone_file import TONE_EXTENSION, save_tone
from retro_sound_master.gui import text
from retro_sound_master.gui.arrange import duplicate, free_space
from retro_sound_master.gui.curve_view import CurveView
from retro_sound_master.gui.disk import Change, DiskFile
from retro_sound_master.gui.editors import (
    InvalidValue,
    ValueEditor,
    ask_memo,
    ask_name,
    number_editor,
    parse_number,
    plain,
)
from retro_sound_master.gui.export_dialog import ExportDialog, ExportSettings
from retro_sound_master.gui.help import AboutDialog, open_page
from retro_sound_master.gui.painting import play_all_icon
from retro_sound_master.gui.panels import SegmentPanel
from retro_sound_master.gui.player import PlaybackError, Player
from retro_sound_master.gui.preview import Preview, audible_channels, only_segments
from retro_sound_master.gui.renderer import Renderer
from retro_sound_master.gui.state import State
from retro_sound_master.gui.theme import apply_theme, is_dark, unsaved_style
from retro_sound_master.gui.timeline import MAXIMUM_RANGE, RANGE_STEP, Timeline
from retro_sound_master.gui.tips import SAMPLE_RATE, SWITCH, TOP, Tips, describe, describe_menus
from retro_sound_master.gui.tone_panel import TonePanel
from retro_sound_master.gui.work_lock import WorkLock
from retro_sound_master.gui.work_request import StartRequest
from retro_sound_master.issues import IssueError
from retro_sound_master.software import Software, load_software

_DEFAULT_RATE = 44100
# 外部の更新を調べる間隔（ミリ秒）
_POLL = 500
# 窓の初期の大きさ（画面の実際のピクセル数）。タイトルバーと枠は含めない
_SIZE = QSize(1600, 900)
# 最近使った効果音として覚える数
_RECENT = 10
# 操作バーに示すファイル名の幅の上限（ピクセル）。長い名前は途中を省く
_NAME_WIDTH = 320
# タイトルバーの、おおよその高さ
_TITLE_BAR = 32


class MainWindow(QMainWindow):
    def __init__(
        self, player: Player | None = None, preferences: QSettings | None = None
    ) -> None:
        super().__init__()
        self._lock = WorkLock(self, self._release_lock)
        self.state = State()
        self._player = player or Player()
        self._renderer = Renderer()
        # 出力と試聴の設定。編集ファイルには含めない
        self._preferences = preferences or QSettings("RetroSoundMaster", "RetroSoundMaster")
        apply_theme(self._preferences.value("theme", "", str))
        Tips.set_enabled(self._preferences.value("show_tips", True, bool))
        self._disk: DiskFile | None = None
        self._asking = False
        self._exporting = False
        self._preview: Preview | None = None
        # 合成し直す範囲を減らすための、直前の音
        self._last_preview: Preview | None = None
        # 選んだ区間だけの音と編集前の音。値は音と開始時刻で、作った元の設定を _sources に控える
        self._prepared: dict[tuple[bool, tuple[str, ...]], tuple[Preview, float]] = {}
        self._sources: dict[tuple[bool, tuple[str, ...]], Settings] = {}
        # 合成が終わる前に再生を求められた場合、終わりしだい鳴らす
        self._waiting = False
        self._playing_start = 0.0
        self._playing_names: tuple[str, ...] = ()
        # 選んだ区間や編集前の音を、再生のために合成しているか
        self._preparing = False
        self._timer = QTimer(self)
        self._timer.setInterval(25)
        self._timer.timeout.connect(self._update_position)

        self._create_actions()
        self._create_layout()
        self._create_status()
        describe(self, TOP, ((self._rate, SAMPLE_RATE), (self._tips_box, SWITCH)))
        describe_menus(self.menuBar())
        self.setAcceptDrops(True)
        self._place_window()
        self.state.settings_changed.connect(self._render)
        self.state.selection_changed.connect(self._update_actions)
        self.state.audible_changed.connect(self._change_mix)
        self.state.saved_changed.connect(self._update_title)
        self.state.edited.connect(self._play_after_edit)
        self.state.failed.connect(lambda message: self.notify(message, warning=True))
        self.state.notified.connect(self.notify)
        self._timeline.add_requested.connect(self.add_segment)
        self._timeline.range_changed.connect(self._show_range)
        self._show_range()
        QApplication.styleHints().colorSchemeChanged.connect(self._show_theme)
        self._show_theme()
        self._watcher = QTimer(self)
        self._watcher.setInterval(_POLL)
        self._watcher.timeout.connect(self.check_disk)
        self._watcher.timeout.connect(self._player.poll)
        self._watcher.start()
        self._renderer.request("prepare", self._player.prepare, self._player_prepared)
        self._render()
        self._update_actions()
        self._timeline.take_focus()
        self._start_request = StartRequest(
            self,
            lambda: self.state.modified,
            lambda: self.path.name if self.path else "まだ保存していない効果音",
            self.save,
            self._discard,
            self.notify,
        )
        self.state.settings_changed.connect(self._start_request.track)
        self.state.saved_changed.connect(self._start_request.track)
        self._work_watcher = QTimer(self)
        self._work_watcher.setInterval(_POLL)
        self._work_watcher.timeout.connect(self.check_work)
        self._work_watcher.start()
        # AI の作業中に開いた場合は、最初から操作を止める
        self.check_work()

    # 構成

    def _place_window(self) -> None:
        """前回の大きさで、画面の中央に置く。

        位置を OS に任せると、複数の画面がある場合に画面の外へ出ることがある。
        """
        area = self.screen().availableGeometry()
        # 高さは表示するまで分からないため、標準の値を見込む。左右と下の枠は透明なので、空けない
        area.adjust(0, _TITLE_BAR, 0, 0)
        place = self.geometry()
        saved = self._preferences.value("window_size")
        if isinstance(saved, QSize) and not saved.isEmpty():
            size = saved
        else:
            # Qt の大きさは、Windows の拡大率を掛ける前の値で指定する
            size = _SIZE / self.screen().devicePixelRatio()
        place.setSize(size.boundedTo(area.size()))
        # 座標が負の画面では、moveCenter の端数の扱いで外へずれるため、余白から求める
        left = (area.width() - place.width()) // 2
        top = (area.height() - place.height()) // 2
        place.moveTopLeft(area.topLeft() + QPoint(left, top))
        self.setGeometry(place)
        if self._preferences.value("window_maximized", False, bool):
            self.setWindowState(Qt.WindowState.WindowMaximized)

    def _save_window_size(self) -> None:
        """次に開くときのために残す。最大化と最小化の間は、元に戻したときの大きさとする。"""
        resized = self.isMaximized() or self.isMinimized()
        size = self.normalGeometry().size() if resized else self.size()
        if not size.isEmpty():
            self._preferences.setValue("window_size", size)
        self._preferences.setValue("window_maximized", self.isMaximized())

    def show_about(self) -> None:
        software = self._load_software()
        if software:
            AboutDialog(self, software).exec()

    def show_manual(self) -> None:
        software = self._load_software()
        if software and not open_page(software.manual):
            self.notify(f"マニュアルを開けません: {software.manual}", warning=True)

    def show_release_note(self) -> None:
        software = self._load_software()
        if software and not open_page(software.release_note):
            self.notify(f"リリースノートを開けません: {software.release_note}", warning=True)

    def _load_software(self) -> Software | None:
        try:
            return load_software()
        except ValueError as error:
            self.notify(str(error), warning=True)
            return None

    def _create_actions(self) -> None:
        def add(
            menu: QMenu, label: str, function: Callable[[], Any], keys: Any = None, tip: str = ""
        ) -> QAction:
            action = menu.addAction(label)
            self._set_keys(action, keys, tip or label.rstrip("…"))
            action.triggered.connect(lambda _=False: function())
            return action

        def toggle(
            menu: QMenu, label: str, function: Callable[[bool], Any], keys: Any, tip: str
        ) -> QAction:
            action = menu.addAction(label)
            action.setCheckable(True)
            self._set_keys(action, keys, tip)
            action.triggered.connect(function)
            return action

        menus, keys = self.menuBar(), QKeySequence.StandardKey
        menu = menus.addMenu("ファイル")
        self._new_action = add(menu, "新規", self.new, keys.New, "新しい効果音を作ります")
        opening = add(menu, "開く…", self.choose_file, keys.Open, "編集ファイルを開きます")
        self._recent = menu.addMenu("最近使った効果音")
        self._recent.aboutToShow.connect(self._fill_recent)
        menu.addSeparator()
        saving = add(menu, "保存", self.save, keys.Save, "編集ファイルを保存します")
        add(menu, "別名で保存…", self.save_as, "Ctrl+Shift+S", "別の編集ファイルとして保存します")
        menu.addSeparator()
        self._tone_action = add(
            menu,
            "音色を書き出し…",
            self.export_tone,
            "Ctrl+F",
            "音色の設定に表示中の音色を、RetroMusicMaster 用の JSON に書き出します",
        )
        self._export_action = add(
            menu, "音声を書き出し…", self.export, "Ctrl+E", "ゲーム用の音声を書き出します"
        )
        menu.addSeparator()
        add(menu, "全体の長さ…", self._edit_duration)
        add(menu, "名前…", self._edit_name)
        add(menu, "メモ…", self._edit_memo)
        menu.addSeparator()
        add(menu, "終了", self.close)

        menu = menus.addMenu("編集")
        self._undo_action = add(menu, "元に戻す", self._undo, "Ctrl+Z")
        self._redo_action = add(menu, "やり直し", self._redo, "Ctrl+Y")
        # 操作バーでは、離れた位置からも見分けられるよう記号を付ける
        self._undo_action.setIconText("↶ 元に戻す")
        self._redo_action.setIconText("↷ やり直し")
        menu.addSeparator()
        adding = add(
            menu, "区間を追加", self.add_segment, "Insert", "選んだ区間のチャンネルの最後に、発音区間を加えます"
        )
        self._copy_action = add(
            menu, "区間を複製", self._duplicate, "Ctrl+D", "選んだ区間を後ろに複製します"
        )
        self._remove_action = add(
            menu, "区間を削除", self._remove, "Delete", "選んだ区間を削除します"
        )
        menu.addSeparator()
        self._all_action = add(
            menu, "すべて選択", self.state.select_all, "Ctrl+A", "すべての区間を選びます"
        )
        self._previous_action = add(menu, "前の区間を選択", lambda: self.state.select_next(-1), "Left")
        self._next_action = add(menu, "次の区間を選択", lambda: self.state.select_next(1), "Right")
        menu.addSeparator()
        channel = add(menu, "チャンネルを追加", self._add_channel, None, "空のチャンネルを加えます")

        menu = menus.addMenu("再生")
        self._play_action = add(menu, "▶ 再生", self.toggle, "Space")
        self._play_all_action = add(
            menu,
            "全区間を再生",
            self.play_all,
            "Shift+Space",
            "区間の選択を変えずに、全体を最初から再生します",
        )
        self._play_all_action.setIcon(play_all_icon())
        self._repeat_action = toggle(
            menu, "ループ", self._set_repeat, "L", "止めるまで繰り返して再生します"
        )
        self._repeat_action.setChecked(self._preferences.value("repeat", False, bool))
        self._compare_action = toggle(
            menu,
            "編集前の音",
            lambda _: self._switch_sound(),
            "C",
            "開いた時点、または AI の更新を読み込んだ時点の音に切り替えて、今の音と比べます",
        )
        menu.addSeparator()
        self._auto = toggle(
            menu,
            "変更後に自動で再生",
            lambda on: self._preferences.setValue("auto_play", on),
            None,
            "音を変えるたびに再生します",
        )
        self._auto.setChecked(self._preferences.value("auto_play", False, bool))

        menu = menus.addMenu("表示")
        self._narrow_action = add(
            menu, "拡大", lambda: self._timeline.widen(1 / RANGE_STEP), "Ctrl++"
        )
        self._widen_action = add(menu, "縮小", lambda: self._timeline.widen(RANGE_STEP), "Ctrl+-")
        add(menu, "全体を表示", lambda: self._timeline.fit(), "Ctrl+0")
        menu.addSeparator()
        themes = QActionGroup(self)
        self._light_action = toggle(
            menu, "ライトモード", lambda _: self._set_theme("light"), None, "明るい配色にします"
        )
        self._dark_action = toggle(
            menu, "ダークモード", lambda _: self._set_theme("dark"), None, "暗い配色にします"
        )
        themes.addAction(self._light_action)
        themes.addAction(self._dark_action)

        menu.addSeparator()
        self._tips_action = toggle(
            menu, "TIPS を表示", self._set_tips, None, "マウスを重ねた部品の説明を表示します"
        )

        menu = menus.addMenu("ヘルプ")
        add(menu, "このソフトウェアについて", self.show_about)
        menu.addSeparator()
        add(menu, "マニュアル", self.show_manual)
        add(menu, "リリースノート", self.show_release_note)

        # 入力や移動の取りやめに使う Esc を妨げないよう、再生中だけ受け取る
        for action, reason in (
            (self._new_action, "すでに空の効果音です"),
            (self._undo_action, "取り消せる操作がありません"),
            (self._redo_action, "やり直せる操作がありません"),
            (self._copy_action, "区間を選ぶと使えます"),
            (self._remove_action, "区間を選ぶと使えます"),
            (self._all_action, "発音区間がありません"),
            (self._play_action, "発音区間がありません"),
            (self._play_all_action, "発音区間がありません"),
            (self._export_action, "発音区間がありません"),
            (self._compare_action, "音を変えていないか、比べる音がありません"),
        ):
            action.setProperty("off_reason", reason)

        self._stop_action = QAction(self)
        self._stop_action.setShortcut(QKeySequence("Esc"))
        self._stop_action.triggered.connect(lambda _=False: self.stop())
        self.addAction(self._stop_action)

        bar = self._create_bar(
            "操作",
            (self._new_action, opening, saving),
            (self._undo_action, self._redo_action),
            (
                self._play_action,
                self._play_all_action,
                self._repeat_action,
                self._compare_action,
            ),
            (self._export_action,),
        )
        button = bar.widgetForAction(self._play_all_action)
        assert isinstance(button, QToolButton)
        bar.setIconSize(QSize(18, 18))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._create_file_status(bar)
        self.addToolBarBreak()
        bar = self._create_bar(
            "編集",
            (adding, self._copy_action, self._remove_action, self._all_action),
            (channel,),
        )
        self._create_sound_settings(bar)

    def _set_theme(self, name: str) -> None:
        self._preferences.setValue("theme", name)
        apply_theme(name)
        self._show_theme()

    def _set_tips(self, on: bool) -> None:
        """メニューとチェックボックスのどちらから切り替えても、両方を揃える。"""
        Tips.set_enabled(on)
        self._tips_action.setChecked(on)
        self._tips_box.setChecked(on)
        self._preferences.setValue("show_tips", on)

    def _show_theme(self) -> None:
        """今の配色を、メニューの印と文字の色に反映する。"""
        dark = is_dark()
        self._dark_action.setChecked(dark)
        self._light_action.setChecked(not dark)
        # 枠や背景を付けるとボタンに見えるため、文字色だけで示す
        self._unsaved_label.setStyleSheet(unsaved_style())

    def _show_range(self) -> None:
        self._narrow_action.setEnabled(self._timeline.range > 1)
        self._widen_action.setEnabled(self._timeline.range < MAXIMUM_RANGE)

    @staticmethod
    def _set_keys(action: QAction, keys: Any, tip: str) -> None:
        if keys:
            action.setShortcut(QKeySequence(keys))
            tip += f"（{action.shortcut().toString()}）"
        action.setToolTip(tip)

    def _create_bar(self, title: str, *groups: tuple[QAction, ...]) -> QToolBar:
        """よく使う操作を、メニューの外にも並べる。"""
        bar = QToolBar(title)
        bar.setMovable(False)
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.addToolBar(bar)
        for group in groups:
            bar.addActions(group)
            bar.addSeparator()
        return bar

    def _create_file_status(self, bar: QToolBar) -> None:
        """編集中のファイルを示す。ボタンと間違えないよう、見出しを付けて右端に離して置く。"""
        space = QWidget()
        space.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(space)
        caption = QLabel("編集中のファイル:")
        caption.setEnabled(False)
        bar.addWidget(caption)
        self._file_label = QLabel()
        self._file_label.setContentsMargins(6, 0, 10, 0)
        bar.addWidget(self._file_label)
        self._unsaved_label = QLabel("● 未保存の変更あり")
        self._unsaved_label.setToolTip("保存していない変更があります")
        # 操作バーの部品は、対応する項目で表示を切り替える
        self._unsaved_mark = bar.addWidget(self._unsaved_label)
        margin = QWidget()
        margin.setFixedWidth(10)
        bar.addWidget(margin)

    def _create_sound_settings(self, bar: QToolBar) -> None:
        bar.addWidget(QLabel(" 全体の音量 "))
        self._volume = number_editor(
            "全体の音量",
            EFFECT_VOLUME,
            lambda: self.state.complete["volume"],
            lambda value: self.state.set_value("volume", value, "全体の音量"),
            self.state.failed.emit,
        )
        self._volume.setFixedWidth(60)
        bar.addWidget(self._volume)
        self._volume_label = QLabel()
        self._volume_label.setContentsMargins(6, 0, 10, 0)
        bar.addWidget(self._volume_label)
        bar.addWidget(QLabel("  書き出しと試聴 "))
        self._rate = QComboBox()
        for rate in SAMPLE_RATES:
            self._rate.addItem(f"{rate} Hz", rate)
        saved = self._preferences.value("sample_rate", _DEFAULT_RATE, int)
        rate = saved if saved in SAMPLE_RATES else _DEFAULT_RATE
        self._rate.setCurrentIndex(self._rate.findData(rate))
        self._rate.currentIndexChanged.connect(self._change_rate)
        bar.addWidget(self._rate)

    def _create_layout(self) -> None:
        self._timeline = Timeline(self.state)
        left = QSplitter(Qt.Orientation.Vertical)
        left.addWidget(self._timeline)
        left.addWidget(CurveView(self.state))
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(SegmentPanel(self.state))
        right.addWidget(TonePanel(self.state))
        whole = QSplitter(Qt.Orientation.Horizontal)
        whole.addWidget(left)
        whole.addWidget(right)
        whole.setStretchFactor(0, 1)
        whole.setStretchFactor(1, 0)
        right.setStretchFactor(1, 1)
        left.setStretchFactor(0, 1)
        left.setStretchFactor(1, 1)
        for splitter in (left, right, whole):
            splitter.setChildrenCollapsible(False)
        self.setCentralWidget(whole)

    def _create_status(self) -> None:
        bar = self.statusBar()
        self._notice = QLabel()
        self._peak_label, self._clipping_label, self._duration_label = QLabel(), QLabel(), QLabel()
        bar.addWidget(self._notice, 1)
        for label in (self._peak_label, self._clipping_label, self._duration_label):
            label.setContentsMargins(8, 0, 8, 0)
            bar.addPermanentWidget(label)
        self._tips_box = QCheckBox("TIPS")
        # 押した後も、Space などを画面全体の操作に使う
        self._tips_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._tips_box.clicked.connect(self._set_tips)
        bar.addPermanentWidget(self._tips_box)
        for switch in (self._tips_action, self._tips_box):
            switch.setChecked(Tips.enabled)

    # ファイル

    @property
    def path(self) -> Path | None:
        return self._disk.path if self._disk else None

    def new(self) -> None:
        if self._may_leave():
            self._disk = None
            self.state.open(new_settings())
            self._timeline.fit()

    def choose_file(self) -> None:
        if not self._may_leave():
            return
        folder = str(self.path.parent) if self.path else ""
        name, _ = QFileDialog.getOpenFileName(
            self, "編集ファイルを開く", folder, f"編集ファイル (*{EXTENSION})"
        )
        if name:
            self.open(Path(name))

    def open(self, path: Path) -> bool:
        disk = DiskFile(path)
        try:
            settings = disk.load()
        except IssueError as error:
            self._show_issues(path, error)
            return False
        self._disk = disk
        self._remember(path)
        self.state.open(settings)
        self._timeline.fit()
        # 入力欄ではなく時間軸から始め、キーで選択や再生ができるようにする
        self._timeline.take_focus()
        self.notify(f"{path.name} を開きました")
        return True

    @property
    def _recent_files(self) -> list[str]:
        try:
            names = json.loads(self._preferences.value("recent", "[]", str))
        except ValueError:
            return []
        return [name for name in names if isinstance(name, str)] if isinstance(names, list) else []

    def _remember(self, path: Path) -> None:
        name = str(path.resolve())
        names = [name, *(item for item in self._recent_files if item != name)]
        self._preferences.setValue("recent", json.dumps(names[:_RECENT], ensure_ascii=False))

    def _fill_recent(self) -> None:
        self._recent.clear()
        for name in self._recent_files:
            path = Path(name)
            action = self._recent.addAction(f"{path.name}　{path.parent}")
            action.triggered.connect(lambda _=False, path=path: self._may_leave() and self.open(path))
        if self._recent.isEmpty():
            self._recent.addAction("最近使った効果音はありません").setEnabled(False)

    def save(self) -> bool:
        if not self._finish_input():
            return False
        if self._disk is None:
            return self.save_as()
        # 保存の直前にも、外部の更新を上書きしないかを確かめる
        change = self._disk.check()
        if change is Change.MISSING:
            return self.save_as()
        if change is Change.UPDATED:
            return self._resolve_conflict()
        if change is Change.INVALID:
            answer = self._ask(
                "保存の確認",
                f"ファイルが外部で変わり、誤りがあります。\n{self._disk.error}",
                ["別名で保存", "自分の版で上書き", "キャンセル"],
            )
            if answer != 1:
                return answer == 0 and self.save_as()
        return self._write(self._disk, True)

    def save_as(self) -> bool:
        if not self._finish_input():
            return False
        path = self._choose_destination(
            "別名で保存", self.path or Path(f"sound{EXTENSION}"), EXTENSION, "編集ファイル"
        )
        return path is not None and self._write(DiskFile(path), True)

    def _write(self, disk: DiskFile, overwrite: bool) -> bool:
        try:
            disk.save(self.state.settings, overwrite)
        except IssueError as error:
            self.notify(error.issues[0].message, warning=True)
            return False
        self._disk = disk
        self._remember(disk.path)
        self.state.mark_saved()
        self.notify(f"{disk.path.name} に保存しました")
        return True

    def _choose_destination(
        self, title: str, default: Path, extension: str, kind: str
    ) -> Path | None:
        name, _ = QFileDialog.getSaveFileName(
            self, title, str(default), f"{kind} (*{extension})"
        )
        if not name:
            return None
        if name.lower().endswith(extension):
            return Path(name)
        # 拡張子を補った名前は、保存先の画面で上書きを確認していない
        path = Path(name + extension)
        if path.exists():
            message = f"{path.name} はすでにあります。上書きしますか。"
            if self._ask(title, message, ["上書き", "キャンセル"]) != 0:
                return None
        return path

    def _ask(self, title: str, message: str, labels: list[str]) -> int:
        """選ばれたボタンの番号を返す。最後のボタンは、閉じた場合の答えを兼ねる。"""
        box = QMessageBox(QMessageBox.Icon.Question, title, message, parent=self)
        buttons = [box.addButton(label, QMessageBox.ButtonRole.ActionRole) for label in labels]
        box.setEscapeButton(buttons[-1])
        self._asking = True
        try:
            box.exec()
        finally:
            self._asking = False
        clicked = box.clickedButton()
        return buttons.index(clicked) if clicked in buttons else len(buttons) - 1

    def _finish_input(self) -> bool:
        """入力中の値を確定する。確定できない場合は False を返す。"""
        widget = self.focusWidget()
        if isinstance(widget, ValueEditor):
            return widget.commit()
        if widget:
            widget.clearFocus()
        return True

    def _may_leave(self) -> bool:
        """未保存の変更があれば扱いを尋ね、今の内容を離れてよいかを返す。"""
        if not self._finish_input():
            return False
        if not self.state.modified:
            return True
        answer = self._ask(
            "未保存の変更", "変更を保存しますか。", ["保存", "破棄", "キャンセル"]
        )
        return answer == 1 or (answer == 0 and self.save())

    # AI との同時編集

    def check_disk(self) -> None:
        """外部の更新を調べる。ほかの操作の途中では行わない。"""
        busy = (
            self._asking
            or QApplication.activeModalWidget()
            or QApplication.activePopupWidget()
            or QApplication.mouseButtons() != Qt.MouseButton.NoButton
        )
        if self._disk is None or busy:
            return
        # AI の作業中は、利用者に尋ねる必要のある変化を、作業が終わるまで待つ
        if self._lock.active and (self.state.modified or not self._disk.path.exists()):
            return
        change = self._disk.poll()
        if change is Change.UPDATED:
            if self.state.modified and self._disk.settings != self.state.settings:
                self._resolve_conflict()
            else:
                self._load_update()
        elif change is Change.INVALID:
            message = f"更新されたファイルに誤りがあるため、画面の内容を保っています: {self._disk.error}"
            self.notify(message, warning=True)
        elif change is Change.MISSING:
            # 画面の内容がどこにも残っていないため、未保存として扱う
            self.state.saved = {}
            self.state.saved_changed.emit()
            message = "ファイルが削除または移動されました。画面の内容は残っています。"
            if self._ask("ファイルがありません", message, ["保存先を選ぶ", "あとで"]) == 0:
                self.save_as()

    def check_work(self) -> None:
        """AI の作業状態を画面に反映する。"""
        current = work.read()
        self._start_request.check(current)
        if current.state is not work.State.ACTIVE:
            if self._lock.active:
                self._unlock(current.state)
            return
        if not self._lock.active:
            if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
                # ドラッグの途中で止めると、離した操作が部品に届かない
                return
            self.stop()
            self._lock.start()
        self._lock.show_work(current)

    def _discard(self) -> bool:
        """未保存の変更を捨て、最後に保存した内容に戻す。"""
        if self.path:
            return self.open(self.path)
        self.state.open(new_settings())
        self._timeline.fit()
        return True

    def _release_lock(self) -> None:
        try:
            work.release()
        except IssueError as error:
            self._ask("強制解除できませんでした", error.issues[0].message, ["閉じる"])
        self.check_work()

    def _unlock(self, state: work.State) -> None:
        self._lock.stop()
        self._timeline.take_focus()
        # ファイルの誤りなどの警告は、読めるように残す
        if not self._notice.text().startswith("⚠"):
            message = {
                work.State.RELEASED: "強制解除しました。AI は、作業を始め直すまで変更できません",
                work.State.EXPIRED: "AI の操作が途絶えたため、操作できるように戻しました",
            }.get(state, "AI の作業が終わりました")
            self.notify(message)
        self.check_disk()

    def _load_update(self) -> None:
        assert self._disk and self._disk.settings
        self._disk.accept()
        self.state.reload(self._disk.settings)
        self.notify("ファイルが更新されたため、読み直しました（「元に戻す」で戻せます）")

    def _resolve_conflict(self) -> bool:
        assert self._disk
        answer = self._ask(
            "ファイルが更新されています",
            "未保存の変更がある間に、ファイルが外部で更新されました。",
            ["AI の版を読み込む", "別名で保存", "自分の版で上書き", "あとで決める"],
        )
        if answer == 0:
            self._load_update()
            return True
        if answer == 1:
            return self.save_as()
        return answer == 2 and self._write(self._disk, True)

    # 書き出し

    def export(self) -> None:
        if self._exporting or not self._finish_input():
            return
        options = self._ask_export()
        if options is None:
            return
        self._preferences.setValue("export_format", options.format)
        self._preferences.setValue("ogg_quality", options.quality)
        self._rate.setCurrentIndex(self._rate.findData(options.sample_rate))
        stem = self.path.name.removesuffix(EXTENSION) if self.path else "sound"
        extension = f".{options.format}"
        path = self._choose_destination(
            "音声の書き出し",
            self._folder("export_folder") / f"{stem}{extension}",
            extension,
            "Ogg Vorbis" if options.format == "ogg" else "WAV",
        )
        if path is None:
            return
        self._preferences.setValue("export_folder", str(path.parent))
        settings = self.state.settings

        def work() -> AudioData:
            sound = synthesize(settings, options.sample_rate)
            if options.format == "ogg":
                return encode_ogg(sound, options.quality)
            return encode_wav(sound)

        self._exporting = True
        self.notify("書き出し中…")
        self._renderer.request(
            "export", work, lambda audio, error: self._exported(path, audio, error)
        )

    def _ask_export(self) -> ExportSettings | None:
        quality = self._preferences.value("ogg_quality", DEFAULT_QUALITY, int)
        current = ExportSettings(
            self._preferences.value("export_format", "wav", str),
            self._sample_rate,
            min(max(quality, 0), MAXIMUM_QUALITY),
        )
        dialog = ExportDialog(self, current, find_problem())
        return dialog.settings if dialog.exec() else None

    def _folder(self, name: str) -> Path:
        """前回の保存先を返す。使えない場合は、編集ファイルのフォルダとする。"""
        saved = self._preferences.value(name, "", str)
        if saved and Path(saved).is_dir():
            return Path(saved)
        return self.path.parent if self.path else Path()

    def _exported(self, path: Path, audio: AudioData | None, error: Exception | None) -> None:
        self._exporting = False
        if audio is None:
            if isinstance(error, IssueError):
                self.notify(error.issues[0].message, warning=True)
            else:
                self._report_failure(error)
            return
        for warning in audio.warnings():
            labels = ["このまま書き出す", "キャンセル"]
            if self._ask("音割れの警告", warning.message, labels) != 0:
                self.notify("書き出しを取りやめました")
                return
        try:
            save_audio(path, audio, True)
        except IssueError as issue:
            self.notify(issue.issues[0].message, warning=True)
        else:
            self.notify(f"{path.name} を書き出しました（{audio.sound.sample_rate} Hz）")

    def export_tone(self) -> None:
        """RetroMusicMaster 用に、表示中の音色を書き出す。"""
        name = self.state.shown_tone
        if not name or not self._finish_input():
            return
        document, warnings = export_tone(self.state.settings, name)
        if warnings:
            message = "\n\n".join(warning.message for warning in warnings)
            labels = ["このまま書き出す", "キャンセル"]
            if self._ask("音色の書き出しの確認", message, labels) != 0:
                return
        # 音色名には、ファイル名に使えない文字も入る
        stem = re.sub(r'[<>:"/\\|?*]', "_", name)
        path = self._choose_destination(
            f"音色「{self.state.label(name)}」の書き出し",
            self._folder("tone_folder") / f"{stem}{TONE_EXTENSION}",
            TONE_EXTENSION,
            "音色 JSON",
        )
        if path is None:
            return
        self._preferences.setValue("tone_folder", str(path.parent))
        try:
            save_tone(path, document, True)
        except IssueError as error:
            self.notify(error.issues[0].message, warning=True)
        else:
            self.notify(f"音色「{self.state.label(name)}」を {path.name} に書き出しました")

    # 編集

    def add_segment(self, channel: str | None = None, start: float | None = None) -> None:
        state = self.state
        if not state.channels:
            state.failed.emit("先にチャンネルを追加してください")
            return
        segment = state.segment
        if channel is None:
            found = state.find_segment(state.selected)[0] if state.selected else state.channels[0]
            channel = found["id"]
        start, length = free_space(state.settings, channel, start, 0.1)
        if length <= 0:
            state.failed.emit("区間を置ける空きがありません")
            return
        pitch = segment["pitch"] if segment else "A4"
        if isinstance(pitch, dict):
            pitch = pitch["points"][0][1]
        content = {"start": start, "length": length, "tone": state.shown_tone, "pitch": pitch}
        step = {"op": "add_segment", "channel": channel, "segment": content}
        state.apply([step], "区間の追加", select_new=True)

    def _duplicate(self) -> None:
        steps = duplicate(self.state.settings, self.state.selection)
        if steps is None:
            self.state.failed.emit("複製を置ける空きがありません")
        else:
            self.state.apply(steps, "区間の複製", select_new=True)

    def _remove(self) -> None:
        steps = [{"op": "remove", "id": name} for name in self.state.selection]
        self.state.apply(steps, "区間の削除")

    def _add_channel(self) -> None:
        self.state.apply([{"op": "add_channel", "channel": {"segments": []}}], "チャンネルの追加")

    def _edit_duration(self) -> None:
        current = self.state.settings.get("duration")
        entry, accepted = QInputDialog.getText(
            self,
            "全体の長さ",
            "効果音の長さ（ミリ秒）。空欄にすると、最後の音の余韻が終わるまでになります",
            text=plain(current, 1000) if current is not None else "",
        )
        if not accepted:
            return
        try:
            value = parse_number(entry, replace(LENGTH, optional=True), 1000)
        except InvalidValue as error:
            self.state.failed.emit(f"全体の長さ: {error}")
            return
        if value is not None:
            self.state.set_value("duration", value, "全体の長さ")
        elif current is not None:
            self.state.apply([{"op": "unset", "path": "duration"}], "全体の長さ")

    def _edit_name(self) -> None:
        current = self.state.settings.get("name", "")
        name = ask_name(self, "効果音の名前", current)
        if name is not None and name != current:
            self.state.set_name("name", name, "名前")

    def _edit_memo(self) -> None:
        memo = ask_memo(self, self.state.settings.get("memo", ""))
        if memo is not None:
            self.state.set_value("memo", memo, "メモ")

    def _undo(self) -> None:
        if self._finish_input():
            self.state.undo()

    def _redo(self) -> None:
        if self._finish_input():
            self.state.redo()

    def _show_issues(self, path: Path, error: IssueError) -> None:
        # 誤りが多い場合も画面に収まるよう、先頭の数件だけを本文に出す
        messages = [f"・{issue.message}" for issue in error.issues]
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("ファイルを開けません")
        more = f"\n他{len(messages) - 5}件" if len(messages) > 5 else ""
        box.setText(f"{path.name} を開けません。\n\n" + "\n".join(messages[:5]) + more)
        if more:
            box.setDetailedText("\n".join(messages))
        box.exec()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._dropped_file(event):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        path = self._dropped_file(event)
        if path and self._may_leave():
            event.acceptProposedAction()
            self.open(path)

    @staticmethod
    def _dropped_file(event: QDropEvent) -> Path | None:
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].toLocalFile().endswith(EXTENSION):
            return Path(urls[0].toLocalFile())
        return None

    # 試聴

    @property
    def _active(self) -> bool:
        return self._player.playing or self._waiting or self._preparing

    def toggle(self) -> None:
        if self._active:
            self.stop()
        else:
            self.play()

    @property
    def _targets(self) -> tuple[str, ...]:
        """再生する区間を返す。選んでいないか、すべて選んでいれば、全体を表す空の並びとする。"""
        names = self.state.selection
        return () if len(names) == len(self.state.ordered()) else names

    def play(self) -> None:
        """選んだ区間を再生する。"""
        self._play(self._targets)

    def play_all(self) -> None:
        """選択にかかわらず、全体を最初から再生する。"""
        self._play(())

    def _play(self, names: tuple[str, ...]) -> None:
        if not self._has_sound():
            self.notify("発音区間がないため、再生する音がありません")
        elif not names and self._preview is None:
            self.stop()
            self._waiting = True
            self._update_actions()
        else:
            self.stop()
            self._preparing = True
            self._update_actions()
            self._with_sound(names, lambda sound, start: self._start(sound, start, names))

    def _set_repeat(self, on: bool) -> None:
        self._preferences.setValue("repeat", on)
        self._player.set_repeat(on)

    @property
    def _sample_rate(self) -> int:
        return self._rate.currentData()

    def _change_rate(self) -> None:
        self._preferences.setValue("sample_rate", self._sample_rate)
        self._render()

    def _play_after_edit(self) -> None:
        # AI の作業中は、途中の音を鳴らさない。利用者が止められないためでもある
        if self._auto.isChecked() and self._has_sound() and not self._lock.active:
            self.play()

    def _with_sound(self, names: tuple[str, ...], use: Callable[[Sound, float], None]) -> None:
        """現在の音か編集前の音のうち選ばれているほうを用意し、開始時刻とともに渡す。

        names があれば、その区間だけの音にする。
        """
        comparing, rate = self._compare_action.isChecked(), self._sample_rate
        settings = self.state.original if comparing else self.state.settings
        known = {
            segment["id"]: channel["id"]
            for channel in settings["channels"]
            for segment in channel["segments"]
        }
        shown = tuple(name for name in names if name in known)
        if names and not shown:
            self.stop()
            self.notify(
                "選んだ区間は後から加えたもので、編集前の音にはありません。"
                "「全区間を再生」なら、編集前の音を通しで聴けます"
            )
            return
        key = (comparing, shown)
        ready, start = self._prepared.get(key, (None, 0.0))
        if not key[0] and not shown and self._preview:
            ready = self._preview
        elif ready and (self._sources.get(key) is not settings or ready.sample_rate != rate):
            ready = None
        if ready:
            audible = audible_channels(settings, self.state.muted, self.state.solo)
            if shown and not audible & {known[name] for name in shown}:
                self.notify("選んだ区間のチャンネルは、消音しているため聞こえません")
            use(ready.mix(audible), start)
            return

        def work() -> tuple[Preview, float]:
            if not shown:
                return Preview(settings, rate), 0.0
            part, begin = only_segments(settings, shown)
            return Preview(part, rate), begin

        def finished(result: tuple[Preview, float] | None, error: Exception | None) -> None:
            if result is None:
                self.stop()
                self._report_failure(error)
            else:
                self._prepared[key], self._sources[key] = result, settings
                self._with_sound(names, use)

        self._renderer.request("part", work, finished)

    def _switch_sound(self) -> None:
        shown = "編集前の音" if self._compare_action.isChecked() else "現在の音"
        self.notify(f"{shown}を再生します")
        self._change_mix()

    def stop(self) -> None:
        self._waiting = self._preparing = False
        self._renderer.cancel("part")
        self._player.stop()
        self._timer.stop()
        self._timeline.set_position(None)
        self._update_actions()

    def _start(self, sound: Sound, start: float, names: tuple[str, ...]) -> None:
        self.stop()
        try:
            self._player.play(sound, self._repeat_action.isChecked())
        except PlaybackError as error:
            self.notify(f"試聴できません。編集はそのまま続けられます。{error}", warning=True)
            return
        self._playing_start, self._playing_names = start, names
        self._timer.start()
        self._update_actions()

    def _update_position(self) -> None:
        if self._player.playing:
            self._timeline.set_position(self._playing_start + self._player.position)
        else:
            self.stop()

    def _change_mix(self) -> None:
        """再生中に消音などを切り替えたら、続きから新しい組み合わせで鳴らす。"""

        def replace(sound: Sound, start: float) -> None:
            self._playing_start = start
            self._player.replace(sound)

        if self._player.playing:
            self._with_sound(self._playing_names, replace)

    def _player_prepared(self, _result: None, error: Exception | None) -> None:
        if error:
            self.notify(f"試聴できません。編集はそのまま続けられます。{error}", warning=True)

    # 合成

    def _render(self) -> None:
        self.stop()
        self._preview = None
        settings = self.state.settings
        # 編集前の音は、編集しても変わらないため残す
        for key in [key for key in self._prepared if not key[0]]:
            del self._prepared[key], self._sources[key]
        # 編集した結果をすぐ聞けるよう、現在の音に戻す
        self._compare_action.setChecked(False)
        self._notice.clear()
        self._update_title()
        self._volume.refresh()
        self._volume_label.setText(text.decibels(self.state.complete["volume"] ** 2))
        duration = self.state.complete["duration"]
        self._duration_label.setText(f"長さ {text.milliseconds(duration)}")
        self._peak_label.setText("合成中…")
        self._clipping_label.clear()
        rate, previous = self._sample_rate, self._last_preview

        def work() -> Preview:
            return Preview(settings, rate, previous)

        self._renderer.request("whole", work, self._rendered)

    def _rendered(self, preview: Preview | None, error: Exception | None) -> None:
        if preview is None:
            self._waiting = False
            self._peak_label.clear()
            self._report_failure(error)
            return
        self._preview = self._last_preview = preview
        sound = preview.sound
        self._peak_label.setText(f"最大振幅 {sound.peak:.2f}（{text.decibels(sound.peak)}）")
        if sound.clipping:
            self._clipping_label.setText(
                f"⚠ 音割れあり（全体の音量を {sound.safe_volume:g} 以下に）"
            )
        else:
            self._clipping_label.setText("音割れなし")
        if self._waiting:
            self.play_all()
        self._update_actions()

    def _report_failure(self, error: Exception | None) -> None:
        self.notify(f"音を合成できませんでした: {error}", warning=True)

    # 状態

    def notify(self, message: str, warning: bool = False) -> None:
        self._notice.setText(f"⚠ {message}" if warning else message)
        self._notice.setToolTip(message)

    def _update_title(self) -> None:
        name = self.path.name if self.path else "新しい効果音"
        mark = "　● 未保存" if self.state.modified else ""
        metrics = self._file_label.fontMetrics()
        self._file_label.setText(
            metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, _NAME_WIDTH)
        )
        self._file_label.setToolTip(str(self.path or "まだ保存していない効果音です"))
        self._unsaved_mark.setVisible(self.state.modified)
        self.setWindowTitle(f"{name}{mark} - RetroSoundMaster")
        self._update_actions()

    def _has_sound(self) -> bool:
        return self.state.complete["duration"] > 0

    def _update_actions(self) -> None:
        state, active = self.state, self._active
        # 起動した直後と同じ内容なら、新しく作り直す意味がない
        self._new_action.setEnabled(self._disk is not None or state.settings != new_settings())
        self._play_action.setEnabled(self._has_sound())
        self._play_all_action.setEnabled(self._has_sound())
        self._play_action.setText("■ 停止" if active else "▶ 再生")
        target = "選んだ区間" if self._targets else "全体"
        self._set_keys(self._play_action, "Space", "再生を止めます" if active else f"{target}を再生します")
        self._stop_action.setEnabled(active)
        # 新しく作った効果音や、何も変えていない効果音には、比べる音がない
        original = state.original
        self._compare_action.setEnabled(
            original != state.settings and any(item["segments"] for item in original["channels"])
        )
        for action in (self._copy_action, self._remove_action):
            action.setEnabled(bool(state.selection))
        for action in (self._all_action, self._previous_action, self._next_action):
            action.setEnabled(bool(state.ordered()))
        self._export_action.setEnabled(self._has_sound())
        self._tone_action.setEnabled(bool(state.shown_tone))
        for action, keys, label in (
            (self._undo_action, "Ctrl+Z", state.history.undo_label),
            (self._redo_action, "Ctrl+Y", state.history.redo_label),
        ):
            action.setEnabled(label is not None)
            done = f"（{label}）" if label else ""
            undoing = action is self._undo_action
            tip = f"直前の操作{done}を取り消します" if undoing else f"取り消した操作{done}をもう一度行います"
            self._set_keys(action, keys, tip)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._lock.fit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._exporting:
            self.notify("書き出しが終わるまでお待ちください", warning=True)
            event.ignore()
            return
        if not self._may_leave():
            event.ignore()
            return
        self._save_window_size()
        self._watcher.stop()
        self._work_watcher.stop()
        self._start_request.stop()
        self._lock.stop()
        self.stop()
        self._player.close()
        self._renderer.close()
        event.accept()
