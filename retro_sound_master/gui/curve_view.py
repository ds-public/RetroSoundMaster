"""変化曲線。選択した区間の値が、時間とともにどう変わるかを表示し、編集する。"""

import math
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QContextMenuEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from retro_synth.fields import OVERRIDES, SOURCES, Number

from retro_sound_master.effect.document import LENGTH, PITCH, TIME, VOLUME
from retro_sound_master.effect.pitch import frequency_to_note
from retro_sound_master.gui import text
from retro_sound_master.gui.curves import curve_line, to_octave
from retro_sound_master.gui.editors import (
    Selector,
    ValueEditor,
    number_editor,
    parse_number,
    parse_pitch,
    plain,
)
from retro_sound_master.gui.painting import (
    accent_color,
    begin,
    line_color,
    polygon,
    tick_interval,
)
from retro_sound_master.gui.state import State
from retro_sound_master.gui.tips import CURVE, CURVE_MENU, CURVE_SWITCH, CURVE_TABS, describe

_LEFT, _RIGHT, _TOP, _BOTTOM = 64, 16, 14, 26
_HIT = 9
# 音程と同じく、比で感じる項目は対数の目盛りにする
_LOGARITHMIC = {"pitch", "noise_rate"}
_MINIMUM_STEP = 0.0001


def value_field(name: str, source: str) -> Number:
    """区間の項目の範囲を返す。"""
    if name == "volume":
        return VOLUME
    if name == "pitch":
        return PITCH
    field = SOURCES[source][name]
    assert isinstance(field, Number)
    return field


class _Graph(QWidget):
    """曲線を描き、点をマウスで動かす。"""

    # 新しい点の並びと、選ぶ点の番号
    edited = Signal(object, int)
    # 点のない場所で右クリックした、画面全体での位置
    menu_requested = Signal(QPoint)
    point_selected = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self._name = "volume"
        self._value: Any = None
        self._field = VOLUME
        self._length = 1.0
        self._range = (0.0, 1.0)
        self.point = -1
        self._dragging = False
        self._changed = False
        self.setMinimumHeight(110)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def show_value(self, name: str, value: Any, length: float, field: Number) -> None:
        self._name, self._value, self._length, self._field = name, value, length, field
        self._dragging = False
        if not isinstance(value, dict) or self.point >= len(value["points"]):
            self.point = -1
        if name in _LOGARITHMIC:
            levels = [level for _, level in curve_line(value, length, to_octave)]
            # 上下へ動かせるよう、1オクターブの余白を取る
            low = max(min(levels) - 1, math.log2(field.minimum))
            high = min(max(levels) + 1, math.log2(field.maximum))
            self._range = (low, high)
        else:
            self._range = (0.0, float(round(field.maximum)))
        self.update()

    def clear(self) -> None:
        self._value = None
        self.update()

    # 編集

    @property
    def _points(self) -> list[Any]:
        return self._value["points"] if isinstance(self._value, dict) else []

    def _end(self) -> float:
        """点を置ける時刻の上限。"""
        repeat = self._value.get("repeat") if isinstance(self._value, dict) else None
        if repeat is None:
            return self._length
        return min(self._length, round(repeat - _MINIMUM_STEP, 4))

    def _point_at(self, position: QPointF) -> int:
        area = self._area()
        best, distance = -1, float(_HIT)
        for index, point in enumerate(self._points):
            x, y = self._place(area, point[0], self._convert(point[1]))
            away = math.hypot(position.x() - x, position.y() - y)
            if away <= distance and point[0] <= self._length:
                best, distance = index, away
        return best

    def _time_and_value(self, position: QPointF, sample: Any) -> tuple[float, Any]:
        """画面の位置を、時刻と設定の値にする。sample は値の書き方の見本。"""
        area = self._area()
        low, high = self._range
        time = (position.x() - area.left()) / area.width() * self._length
        time = min(max(0.0, round(time, 3 if self._length > 0.02 else 4)), self._end())
        level = low + (area.bottom() - position.y()) / area.height() * (high - low)
        level = min(max(level, low), high)
        field = self._field
        if self._name not in _LOGARITHMIC:
            value = round(level, 0 if field.maximum > 10 else 2)
            return time, _whole(min(max(value, field.minimum), field.maximum))
        frequency = min(max(2**level, field.minimum), field.maximum)
        if isinstance(sample, str):
            # 音名で書かれた曲線は、半音の単位で動かす
            semitone = round(12 * math.log2(frequency / 440))
            note = frequency_to_note(440 * 2 ** (semitone / 12))
            return time, note
        digits = 0 if frequency >= 100 else 1
        return time, _whole(min(max(round(frequency, digits), field.minimum), field.maximum))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._select(self._point_at(event.position()))
        self._dragging = self.point >= 0
        self._changed = False

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._dragging:
            over = self._point_at(event.position()) >= 0
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor
            )
            return
        points = [list(point) for point in self._points]
        time, value = self._time_and_value(event.position(), points[self.point][1])
        # 隣の点を追い越さない
        if self.point:
            time = max(time, round(points[self.point - 1][0] + _MINIMUM_STEP, 4))
        if self.point + 1 < len(points):
            time = min(time, round(points[self.point + 1][0] - _MINIMUM_STEP, 4))
        points[self.point][:2] = [_whole(time), value]
        if points != self._points:
            self._value = {**self._value, "points": points}
            self._changed = True
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            if self._changed:
                self.edited.emit(self._points, self.point)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if not self._points or self._point_at(event.position()) >= 0:
            return
        time, value = self._time_and_value(event.position(), self._points[0][1])
        if any(point[0] == time for point in self._points):
            return
        index = sum(point[0] < time for point in self._points)
        points = [*self._points[:index], [_whole(time), value], *self._points[index:]]
        self._select(index)
        self.edited.emit(points, index)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        index = self._point_at(QPointF(event.pos()))
        if index < 0:
            if self._value is not None:
                self.menu_requested.emit(event.globalPos())
            return
        self._select(index)
        menu = QMenu(self)
        stepped = self._points[index][2:] == ["step"]
        for label, kind in (("次の点まで直線でつなぐ", "linear"), ("次の点まで値を保つ", "step")):
            action = menu.addAction(label, lambda kind=kind: self.set_connection(kind))
            action.setCheckable(True)
            action.setChecked(stepped == (kind == "step"))
        menu.addSeparator()
        menu.addAction("点を削除", self.remove_point).setEnabled(len(self._points) > 1)
        menu.exec(event.globalPos())

    def set_connection(self, kind: str) -> None:
        points = [list(point) for point in self._points]
        points[self.point] = points[self.point][:2] + (["step"] if kind == "step" else [])
        self.edited.emit(points, self.point)

    def set_point(self, time: float | None = None, value: Any = None) -> None:
        points = [list(point) for point in self._points]
        if time is not None:
            points[self.point][0] = time
        if value is not None:
            points[self.point][1] = value
        self.edited.emit(points, self.point)

    def remove_point(self) -> None:
        if self.point >= 0 and len(self._points) > 1:
            points = [point for index, point in enumerate(self._points) if index != self.point]
            self.edited.emit(points, min(self.point, len(points) - 1))

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride and self.point >= 0:
            if event.key() == Qt.Key.Key_Delete:
                # 点を選んでいる間は、区間ではなく点を削除する
                event.accept()
                return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Delete and self.point >= 0:
            self.remove_point()
        else:
            super().keyPressEvent(event)

    def _select(self, index: int) -> None:
        self.point = index
        self.point_selected.emit(index)
        self.update()

    # 描画

    def _area(self) -> QRectF:
        return QRectF(self.rect()).adjusted(_LEFT, _TOP, -_RIGHT, -_BOTTOM)

    @property
    def _convert(self) -> Callable[[Any], float]:
        return to_octave if self._name in _LOGARITHMIC else float

    def paintEvent(self, _event: QPaintEvent) -> None:
        painter = begin(self)
        if self._value is None:
            painter.setPen(line_color(self, 0.6))
            center = Qt.AlignmentFlag.AlignCenter
            painter.drawText(self.rect(), center, "発音区間を選ぶと、変化を表示します")
            return
        area = self._area()
        self._paint_axes(painter, area)
        line = curve_line(self._value, self._length, self._convert)
        painter.setPen(QPen(accent_color(self), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(polygon([self._place(area, *point) for point in line]))
        for index, point in enumerate(self._points):
            if point[0] <= self._length:
                selected = index == self.point
                painter.setBrush(accent_color(self) if selected else self.palette().base())
                place = self._place(area, point[0], self._convert(point[1]))
                painter.drawEllipse(QPointF(*place), 5, 5)

    def _place(self, area: QRectF, time: float, level: float) -> tuple[float, float]:
        low, high = self._range
        x = area.left() + time / self._length * area.width()
        return x, area.bottom() - (level - low) / (high - low) * area.height()

    def _paint_axes(self, painter: QPainter, area: QRectF) -> None:
        flags = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for level, label in self._levels(area.height()):
            y = self._place(area, 0, level)[1]
            painter.setPen(line_color(self, 0.15))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            painter.setPen(line_color(self, 0.75))
            painter.drawText(QRectF(0, y - 9, _LEFT - 8, 18), flags, label)
        interval = tick_interval(self._length, area.width() / 90)
        number = 0
        while number * interval <= self._length + 1e-9:
            time = number * interval
            x = self._place(area, time, 0)[0]
            painter.setPen(line_color(self, 0.15))
            painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            if x < area.right() - 30 or number == 0:
                painter.setPen(line_color(self, 0.75))
                painter.drawText(QPointF(x + 3, area.bottom() + 17), text.milliseconds(time))
            number += 1

    def _levels(self, height: float) -> list[tuple[float, str]]:
        low, high = self._range
        if self._name not in _LOGARITHMIC:
            interval = tick_interval(high, height / 32)
            count = round(high / interval + 0.001)
            unit = " %" if self._name == "duty" else ""
            return [(n * interval, f"{n * interval:g}{unit}") for n in range(count + 1)]
        # 音名で読めるよう、半音かオクターブの単位で目盛りを付ける
        step = next(
            size
            for size in (1, 2, 3, 6, 12, 24, 48, 96, 192)
            if (high - low) * 12 / size <= max(height / 24, 2)
        )
        base = math.log2(440) - 57 / 12
        first = math.ceil((low - base) * 12 / step)
        last = math.floor((high - base) * 12 / step)
        levels = [base + number * step / 12 for number in range(first, last + 1)]
        if self._name == "pitch":
            return [(level, frequency_to_note(2**level)) for level in levels]
        return [(level, f"{2**level:.0f} Hz") for level in levels]


def _whole(value: float) -> int | float:
    value = round(value, 4)
    return int(value) if value == int(value) else value


class CurveView(QWidget):
    """項目を切り替えて、曲線または一定の値を表示する。"""

    # 示す項目が変わったとき
    shown_changed = Signal()

    def __init__(self, state: State) -> None:
        super().__init__()
        self._state = state
        self._names: list[str] = []
        self._shown: object = None
        self._tabs = QTabBar()
        self._tabs.setExpanding(False)
        self._tabs.setDrawBase(False)
        self._graph = _Graph()
        self._note = QLabel()
        self._switch = QPushButton()
        self._switch.setAutoDefault(False)
        self._menu = QMenu(self)
        self._copy = self._menu.addAction("コピー", self.copy)
        self._paste = (
            self._menu.addAction("区間の長さに合わせて貼り付け", lambda: self.paste(True)),
            self._menu.addAction("元の時間のまま貼り付け", lambda: self.paste(False)),
        )
        self._menu.aboutToShow.connect(self._update_menu)
        self._more = QToolButton()
        self._more.setText("曲線の操作")
        self._more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._more.setMenu(self._menu)
        report = state.failed.emit
        self._time = number_editor(
            "点の時刻",
            TIME,
            lambda: self._current_point(0),
            lambda value: self._graph.set_point(time=value),
            report,
            " ms",
            1000,
        )
        self._level = ValueEditor(
            "点の値",
            lambda: self._current_point(1),
            lambda value: self._graph.set_point(value=value),
            self._parse_level,
            lambda value: value if isinstance(value, str) else "" if value is None else plain(value),
            report,
        )
        self._connection = Selector(
            "点のつなぎ方",
            lambda: [("linear", "直線"), ("step", "階段")],
            lambda: self._current_point(2) or "linear",
            self._graph.set_connection,
        )
        self._remove = QPushButton("点を削除")
        self._remove.clicked.connect(self._graph.remove_point)
        self._repeat = ValueEditor(
            "繰り返しの周期",
            lambda: self._value().get("repeat"),
            self._set_repeat,
            lambda entry: parse_number(entry, _REPEAT, 1000),
            lambda value: "" if value is None else plain(value, 1000),
            report,
        )
        self._repeat.setPlaceholderText("なし")

        self._point_row = QWidget()
        point_layout = QHBoxLayout(self._point_row)
        point_layout.setContentsMargins(0, 0, 0, 0)
        for label, widget in (
            ("点の時刻", self._time),
            ("ms　値", self._level),
            ("つなぎ方", self._connection),
            (None, self._remove),
        ):
            if label:
                point_layout.addWidget(QLabel(label))
            point_layout.addWidget(widget)
        self._curve_row = QWidget()
        curve_layout = QHBoxLayout(self._curve_row)
        curve_layout.setContentsMargins(0, 0, 0, 0)
        curve_layout.addWidget(self._point_row)
        self._guide = QLabel("点を選ぶか、空いた場所をダブルクリックして点を加えます")
        curve_layout.addWidget(self._guide)
        curve_layout.addStretch(1)
        curve_layout.addWidget(QLabel("繰り返し"))
        curve_layout.addWidget(self._repeat)
        curve_layout.addWidget(QLabel("ms"))
        for editor in (self._time, self._level, self._repeat):
            editor.setFixedWidth(76)

        top = QHBoxLayout()
        top.addWidget(self._tabs, 1)
        top.addWidget(self._more)
        top.addWidget(self._switch)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addLayout(top)
        layout.addWidget(self._graph, 1)
        layout.addWidget(self._curve_row)
        layout.addWidget(self._note)
        self._tabs.currentChanged.connect(self._show)
        self._switch.clicked.connect(self._toggle_curve)
        self._graph.edited.connect(self._edit_points)
        self._graph.menu_requested.connect(self._menu.popup)
        self._graph.point_selected.connect(lambda _: self._show_point())
        state.opened.connect(self._forget)
        state.settings_changed.connect(self._refresh)
        state.selection_changed.connect(self._refresh)
        self._refresh()
        special = (
            (self._tabs, CURVE_TABS),
            (self._switch, CURVE_SWITCH),
            (self._more, CURVE_MENU),
        )
        describe(self, CURVE, special)

    def sizeHint(self) -> QSize:
        return QSize(640, 290)

    # 参照

    @property
    def _name(self) -> str:
        return self._names[self._tabs.currentIndex()]

    def _source(self) -> str:
        assert self._state.segment
        return self._state.tone(self._state.segment["tone"])["source"]

    def _value(self) -> dict[str, Any]:
        """表示中の曲線を返す。一定の値の場合は空とする。"""
        segment = self._state.segment
        value = segment.get(self._name) if segment and self._names else None
        return value if isinstance(value, dict) else {}

    def _current_point(self, part: int) -> Any:
        points = self._value().get("points", [])
        index = self._graph.point
        point = points[index] if 0 <= index < len(points) else []
        return point[part] if part < len(point) else None

    def _parse_level(self, entry: str) -> Any:
        if self._name == "pitch":
            return parse_pitch(entry)
        return parse_number(entry, value_field(self._name, self._source()))

    # 編集

    def _label(self) -> str:
        return f"{text.item_name(self._name)}の曲線"

    def _set(self, value: Any) -> None:
        self._state.set_value(f"{self._state.selected}.{self._name}", value, self._label())
        # 反映できなかった場合は、元の曲線に戻す
        self._show()

    def _edit_points(self, points: list[Any], index: int) -> None:
        self._graph.point = index
        self._set({**self._value(), "points": points})

    def _set_repeat(self, period: float | None) -> None:
        value = {name: item for name, item in self._value().items() if name != "repeat"}
        if period is not None:
            value["repeat"] = period
            # 終わりの点が周期と重なる場合は、直前に寄せて形を保つ
            last = value["points"][-1]
            if last[0] == period:
                moved = [round(period - _MINIMUM_STEP, 4), *last[1:]]
                value["points"] = [*value["points"][:-1], moved]
        self._set(value)

    def _toggle_curve(self) -> None:
        """一定の値と曲線を切り替える。曲線は、始めの値を保って一定にする。"""
        segment = self._state.segment
        if not segment:
            return
        value = segment[self._name]
        if isinstance(value, dict):
            self._set(value["points"][0][1])
        else:
            self._graph.point = 1
            self._set({"points": [[0, value], [segment["length"], value]]})

    @property
    def can_copy(self) -> bool:
        return bool(self._value())

    @property
    def can_paste(self) -> bool:
        clip = self._state.clipboard.curve
        return clip is not None and clip.name in self._names

    def copy(self) -> None:
        if self._names:
            self._state.copy_curve(self._name)

    def paste(self, fit: bool) -> None:
        """コピー元と同じ項目に貼り付け、その項目を示す。"""
        clip = self._state.clipboard.curve
        if self._state.paste_curve(fit) and clip:
            self._graph.point = -1
            self._tabs.setCurrentIndex(self._names.index(clip.name))
            self._show()

    def _update_menu(self) -> None:
        self._copy.setEnabled(self.can_copy)
        for action in self._paste:
            action.setEnabled(self.can_paste)

    # 表示

    def _forget(self) -> None:
        """別のサウンドに同じ ID の区間があっても、点の選択を引き継がない。"""
        self._shown = None

    def _refresh(self) -> None:
        segment = self._state.segment
        # 別の区間を選んでも、同じ項目を見続けられるようにする
        current = self._name if self._names else "volume"
        names = ["volume", "pitch", *OVERRIDES[self._source()]] if segment else []
        if names != self._names:
            self._tabs.blockSignals(True)
            while self._tabs.count():
                self._tabs.removeTab(0)
            self._names = names
            for name in names:
                self._tabs.addTab(text.item_name(name))
            if current in names:
                self._tabs.setCurrentIndex(names.index(current))
            self._tabs.blockSignals(False)
        self._show()

    def _show(self) -> None:
        self._show_value()
        self.shown_changed.emit()

    def _show_value(self) -> None:
        segment = self._state.segment
        self._switch.setVisible(segment is not None)
        self._more.setVisible(segment is not None)
        self._curve_row.setVisible(bool(segment and self._value()))
        if not segment:
            self._graph.clear()
            self._note.clear()
            return
        name = self._name
        if self._shown != (segment["id"], name):
            self._shown = (segment["id"], name)
            self._graph.point = -1
        value = segment[name]
        field = value_field(name, self._source())
        self._graph.show_value(name, value, segment["length"], field)
        self._switch.setText("一定の値にする" if isinstance(value, dict) else "曲線にする")
        note = text.segment_value(name, value)
        if isinstance(value, dict):
            note += f"　点の数 {len(value['points'])}"
            outside = sum(point[0] > segment["length"] for point in value["points"])
            if outside:
                note += f"（うち{outside}個は区間の終了より後）"
        else:
            note = f"一定の値 {note}"
            if name not in (self._state.written_segment or {}):
                note += "（音色の設定）" if name in text.OVERRIDE_NAMES else "（初期値）"
        self._note.setText(note)
        self._repeat.refresh()
        self._show_point()

    def _show_point(self) -> None:
        selected = self._current_point(0) is not None
        self._point_row.setVisible(selected)
        self._guide.setVisible(not selected)
        for editor in (self._time, self._level, self._connection):
            editor.refresh()
        self._remove.setEnabled(len(self._value().get("points", [])) > 1)


_REPEAT = Number(LENGTH.minimum, LENGTH.maximum, None, "繰り返しの周期", optional=True)
