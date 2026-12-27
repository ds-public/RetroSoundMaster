"""選択した区間と、そのトーンの設定。"""

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from retro_synth.fields import OVERRIDES, Number

from retro_sound_master.effect.document import LENGTH, PITCH, TIME
from retro_sound_master.effect.pitch import frequency_to_note, to_frequency
from retro_sound_master.gui import text
from retro_sound_master.gui.curve_view import value_field
from retro_sound_master.gui.editors import (
    Selector,
    ValueEditor,
    ask_memo,
    ask_name,
    number_editor,
    parse_number,
    parse_pitch,
    plain,
)
from retro_sound_master.gui.state import State
from retro_sound_master.gui.tips import SEGMENT, Entry, describe

# 「22050（トーン）」のような、薄く示すトーンの値が収まる幅
_EDITOR_WIDTH = 106


def create_form() -> QFormLayout:
    form = QFormLayout()
    form.setHorizontalSpacing(12)
    form.setVerticalSpacing(4)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
    return form


def row(*widgets: QWidget | str) -> QWidget:
    """入力欄、単位、ボタンなどを1行に並べる。"""
    result = QWidget()
    layout = QHBoxLayout(result)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    for widget in widgets:
        layout.addWidget(QLabel(widget) if isinstance(widget, str) else widget)
    layout.addStretch(1)
    return result


class Panel(QScrollArea):
    """見出しと設定の一覧を持つ領域。

    表示する項目が変わったときだけ部品を作り直し、値だけの変化では表示を更新する。
    入力の途中やスクロールの位置が、変更のたびに失われることを防ぐ。
    """

    # 部品の名前と説明
    tips: dict[str, Entry] = {}

    def __init__(self, state: State, title: str, height: int) -> None:
        super().__init__()
        self.state = state
        self._title = title
        self._height = height
        self._refreshers: list[Callable[[], None]] = []
        self._structure: object = None
        self._pending = False
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        state.settings_changed.connect(self.refresh)
        state.selection_changed.connect(self.refresh)

    def sizeHint(self) -> QSize:
        return QSize(400, self._height)

    def structure(self) -> object:
        """表示する項目を決める値。変わった場合は部品を作り直す。"""
        raise NotImplementedError

    def fill(self, layout: QVBoxLayout) -> None:
        raise NotImplementedError

    def refresh(self) -> None:
        structure = self.structure()
        if structure != self._structure:
            # 操作された部品の処理が終わってから作り直す。古い部品には触れない
            self._refreshers = []
            if not self._pending:
                self._pending = True
                QTimer.singleShot(0, self._rebuild)
            return
        for refresh in self._refreshers:
            refresh()

    def rebuild_now(self) -> None:
        self._pending = False
        self._create_content()

    def _rebuild(self) -> None:
        if not self._pending:
            return
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            # 押したボタンが離される前に消えて、操作が無視されることを防ぐ
            QTimer.singleShot(20, self._rebuild)
            return
        self._pending = False
        self._create_content()

    def _create_content(self) -> None:
        self._structure = self.structure()
        self._refreshers = []
        position = self.verticalScrollBar().value()
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 8, 10, 8)
        heading = QLabel(self._title)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        layout.addWidget(heading)
        self.fill(layout)
        layout.addStretch(1)
        self.setWidget(content)
        for refresh in self._refreshers:
            refresh()
        describe(content, self.tips)
        QTimer.singleShot(0, lambda: self.verticalScrollBar().setValue(position))

    # 部品

    def bind(self, refresh: Callable[[], None]) -> None:
        """設定が変わったときに呼ぶ処理を登録する。"""
        self._refreshers.append(refresh)

    def label(self, read: Callable[[], str]) -> QLabel:
        label = QLabel()
        label.setWordWrap(True)
        self.bind(lambda: label.setText(read()))
        return label

    def number(
        self,
        name: str,
        field: Number,
        read: Callable[[], Any],
        write: Callable[[Any], Any],
        unit: str = "",
        factor: float = 1,
        empty: str = "なし",
    ) -> ValueEditor:
        editor = number_editor(
            name, field, read, write, self.state.failed.emit, unit, factor, empty
        )
        editor.setFixedWidth(_EDITOR_WIDTH)
        self.bind(editor.refresh)
        return editor

    def selector(
        self,
        name: str,
        options: Callable[[], list[tuple[Any, str]]],
        read: Callable[[], Any],
        write: Callable[[Any], Any],
    ) -> Selector:
        selector = Selector(name, options, read, write)
        self.bind(selector.refresh)
        return selector

    def check(
        self, label: str, read: Callable[[], bool], write: Callable[[bool], Any]
    ) -> QCheckBox:
        box = QCheckBox(label)
        box.setObjectName(label)

        def toggle(checked: bool) -> None:
            write(checked)
            box.setChecked(read())

        box.clicked.connect(toggle)
        self.bind(lambda: box.setChecked(read()))
        return box

    def name(self, form: QFormLayout, path: Callable[[], str], read: Callable[[], str]) -> None:
        button = button_of("変更…", lambda: self._edit_name(path(), read()))
        self._written(form, "名前", read, button)

    def memo(self, form: QFormLayout, path: Callable[[], str], read: Callable[[], str]) -> None:
        button = button_of("編集…", lambda: self._edit_memo(path(), read()))
        self._written(form, "メモ", read, button)

    def _written(
        self, form: QFormLayout, title: str, read: Callable[[], str], button: QPushButton
    ) -> None:
        shown = self.label(lambda: read() or "なし")
        line = QWidget()
        layout = QHBoxLayout(line)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(shown, 1)
        layout.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        form.addRow(title, line)

    def _edit_name(self, path: str, current: str) -> None:
        name = ask_name(self, "トーンの名前", current)
        if name is not None and name != current:
            self.state.set_name(path, name, "トーンの名前")

    def _edit_memo(self, path: str, current: str) -> None:
        memo = ask_memo(self, current)
        if memo is not None and memo != current:
            self.state.set_value(path, memo, "メモ")


def button_of(label: str, function: Callable[[], Any]) -> QPushButton:
    button = QPushButton(label)
    button.setAutoDefault(False)
    button.clicked.connect(lambda: function())
    return button


class SegmentPanel(Panel):
    tips = SEGMENT

    def __init__(self, state: State) -> None:
        super().__init__(state, "区間の設定", 290)
        self.rebuild_now()

    def structure(self) -> object:
        segment = self.state.segment
        if not segment:
            return None
        source = self.state.tone(segment["tone"])["source"]
        names = ("pitch", "volume", *OVERRIDES[source])
        # 一定の値と曲線では、使う部品が違う
        return source, tuple(isinstance(segment[name], dict) for name in names)

    def fill(self, layout: QVBoxLayout) -> None:
        if not self.state.segment:
            layout.addWidget(QLabel("発音区間を選ぶと、設定を表示します"))
            return
        form = create_form()
        form.addRow("区間", self.label(self._heading))
        start = self.number(
            "開始", TIME, lambda: self._read("start"), self._set_start, " ms", 1000
        )
        length = self.number(
            "長さ", LENGTH, lambda: self._read("length"), self._set_length, " ms", 1000
        )
        stretch = self.check("曲線も伸縮", lambda: self.state.stretch, self._set_stretch)
        form.addRow("開始", row(start, "ms"))
        form.addRow("長さ", row(length, "ms", stretch))
        source = self.state.tone(self._read("tone"))["source"]
        for name in ("pitch", "volume", *OVERRIDES[source]):
            label = {"pitch": "音程", "volume": "音量"}.get(name) or text.OVERRIDE_NAMES[name]
            form.addRow(label, self._value_row(name, label, source))
        tones = self.selector("使うトーン", self._tone_options, lambda: self._read("tone"), self._set_tone)
        separate = button_of("別のトーンにする", self._separate_tone)
        form.addRow("使うトーン", row(tones, separate))
        self.memo(
            form,
            lambda: f"{self.state.selected}.memo",
            lambda: (self.state.written_segment or {}).get("memo", ""),
        )
        layout.addLayout(form)

    # 表示

    def _read(self, name: str) -> Any:
        segment = self.state.segment
        return segment[name] if segment else None

    def _heading(self) -> str:
        count = len(self.state.selection)
        if count < 2:
            return self.state.selected or ""
        return f"{self.state.selected}（{count}区間を選択中。トーンの変更だけは全部に効く）"

    def _value_row(self, name: str, label: str, source: str) -> QWidget:
        if isinstance(self._read(name), dict):
            return self.label(lambda: self._curve_text(name))
        field = value_field(name, source)
        inherited = name in text.OVERRIDE_NAMES

        def write(value: Any) -> None:
            path = f"{self.state.selected}.{name}"
            if value is None:
                self.state.apply([{"op": "unset", "path": path}], label)
            else:
                self.state.set_value(path, value, label)

        def read() -> Any:
            # 書かれていない項目は空欄にし、トーンの設定の値を薄く示す
            written = self.state.written_segment or {}
            return written.get(name) if inherited else self._read(name)

        if name == "pitch":
            editor = ValueEditor(
                label, read, write, parse_pitch, _pitch_text, self.state.failed.emit
            )
            editor.setFixedWidth(_EDITOR_WIDTH)
            self.bind(editor.refresh)
            return row(editor, self.label(lambda: _pitch_hint(read())))
        if inherited:
            optional = Number(field.minimum, field.maximum, None, label, optional=True)
            editor = ValueEditor(
                label,
                read,
                write,
                lambda entry: parse_number(entry, optional),
                lambda value: "" if value is None else plain(value),
                self.state.failed.emit,
            )
            editor.setFixedWidth(_EDITOR_WIDTH)

            def refresh() -> None:
                editor.setPlaceholderText(f"{plain(self._read(name))}（トーン）")
                editor.refresh()

            self.bind(refresh)
            unit = {"duty": "%", "noise_rate": "Hz"}.get(name, "")
            return row(editor, unit)
        editor = self.number(label, field, read, write)
        return row(editor, self.label(lambda: text.decibels((read() or 0) ** 2)))

    def _curve_text(self, name: str) -> str:
        value = self._read(name)
        return text.segment_value(name, value) if value is not None else ""

    def _tone_options(self) -> list[tuple[str, str]]:
        return [(name, self.state.label(name)) for name in self.state.settings["tones"]]

    # 編集

    def _set_start(self, value: float) -> None:
        self.state.set_value(f"{self.state.selected}.start", value, "開始の変更")

    def _set_length(self, value: float) -> None:
        operation = {
            "op": "resize",
            "id": self.state.selected,
            "length": value,
            "stretch": self.state.stretch,
        }
        self.state.apply([operation], "長さの変更")

    def _set_stretch(self, enabled: bool) -> None:
        self.state.stretch = enabled

    def _set_tone(self, tone: str) -> None:
        usable = OVERRIDES[self.state.tone(tone)["source"]]
        operations = []
        removed = []
        for identifier in self.state.selection:
            segment = self.state.find_segment(identifier)[1]
            for name in text.OVERRIDE_NAMES:
                if name in segment and name not in usable:
                    operations.append({"op": "unset", "path": f"{identifier}.{name}"})
                    removed.append(f"{identifier} の{text.OVERRIDE_NAMES[name]}")
            operations.append({"op": "set", "path": f"{identifier}.tone", "value": tone})
        if self.state.apply(operations, "使うトーンの変更") and removed:
            message = f"このトーンの音源で使えない項目を削除しました: {'、'.join(removed)}"
            self.state.notified.emit(message)

    def _separate_tone(self) -> None:
        name = self._read("tone")
        others = self.state.usage(name) - sum(
            self.state.complete[item]["tone"] == name for item in self.state.selection
        )
        if not others:
            self.state.notified.emit(f"トーン「{name}」は、ほかの区間では使われていません")
            return
        selected = [
            item for item in self.state.selection if self.state.complete[item]["tone"] == name
        ]
        self.state.apply(
            [
                {
                    "op": "copy_tone",
                    "from": name,
                    "to": new_tone_name(self.state, name),
                    "segments": selected,
                }
            ],
            "別のトーンにする",
        )


def new_tone_name(state: State, base: str) -> str:
    """既存のトーンと重ならない名前を返す。"""
    number = 2
    while f"{base}_{number}" in state.settings["tones"]:
        number += 1
    return f"{base}_{number}"


def _pitch_text(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else plain(value)


def _pitch_hint(value: Any) -> str:
    """音名には周波数を、周波数には音名を添える。"""
    if value is None or isinstance(value, dict):
        return ""
    if isinstance(value, str):
        return f"{to_frequency(value):.5g} Hz"
    return f"Hz（{frequency_to_note(value)}）"


def clear_layout(layout: QLayout) -> None:
    while layout.count():
        widget = layout.takeAt(0).widget()
        if widget:
            widget.deleteLater()


__all__ = [
    "PITCH",
    "Panel",
    "QToolButton",
    "SegmentPanel",
    "button_of",
    "create_form",
    "new_tone_name",
    "row",
]
