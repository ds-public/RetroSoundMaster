"""時間軸。チャンネルごとに発音区間を並べる。"""

import math
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QHelpEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)
from retro_synth import release_time

from retro_sound_master.effect.document import VOLUME, tone_label
from retro_sound_master.gui import text
from retro_sound_master.gui.arrange import (
    Placement,
    edges,
    move,
    operations,
    overlapping,
    placements,
    snap,
    stretch_end,
    stretch_start,
)
from retro_sound_master.gui.curves import curve_line
from retro_sound_master.gui.editors import ask_memo, number_editor
from retro_sound_master.gui.painting import (
    accent_color,
    begin,
    line_color,
    polygon,
    tick_interval,
    tone_color,
)
from retro_sound_master.gui.state import State
from retro_sound_master.gui.tips import CHANNEL_MENU, CHANNEL_VOLUME, MUTE, SOLO, describe

_RULER = 24
_ROW = 46
_HEADER = 176
# 区間の端をつかめる幅と、ほかの区間の端に吸い付く距離（画素）
_EDGE = 6
_SNAP = 7
_MARGIN = 10
_MAXIMUM_SCALE = 20000.0
# 通常の範囲に対する、表示できる範囲の上限と、1段階で変える割合
MAXIMUM_RANGE = 10.0
RANGE_STEP = 1.25


def shown_span(state: State) -> tuple[float, float]:
    """通常の範囲で表示する、左端の時刻と長さを返す。

    左端は最初の区間の開始とし、後ろへ延ばせるよう、終わりに少し余白を取る。
    """
    segments = state.ordered()
    if not segments:
        return 0.0, 1.0
    start = segments[0]["start"]
    end = max(
        state.complete["duration"], *(item["start"] + item["length"] for item in segments)
    )
    return start, (end - start) * 1.1


@dataclass
class _Drag:
    """マウスで動かしている途中の状態。離すまで設定は変えない。"""

    part: str
    origin: QPoint
    segment: str
    before: list[Placement]
    after: list[Placement] = field(default_factory=list)
    moved: bool = False
    valid: bool = True


class _Canvas(QWidget):
    """目盛りと発音区間を描き、マウスで動かす。"""

    add_requested = Signal(str, float)
    # 画面全体での位置と、右クリックしたチャンネルの位置、時刻
    menu_requested = Signal(QPoint, int, float)

    def __init__(self, state: State) -> None:
        super().__init__()
        self._state = state
        self._scale = 100.0
        self._end = 1.0
        self._position: float | None = None
        self._drag: _Drag | None = None
        state.opened.connect(self._cancel_drag)
        self.setMouseTracking(True)
        # 入力欄の値を、別の区間を選ぶ前に確定させる
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    @property
    def scale(self) -> float:
        """1秒あたりの画素数。"""
        return self._scale

    @property
    def dragging(self) -> bool:
        return self._drag is not None

    def set_scale(self, scale: float, end: float) -> None:
        """1秒あたりの画素数と、右端の時刻を変える。"""
        self._scale, self._end = scale, end
        rows = len(self._state.channels)
        self.setFixedSize(round(end * scale) + 2 * _MARGIN, _RULER + rows * _ROW)
        self.update()

    def set_position(self, position: float | None) -> None:
        if position != self._position:
            self._position = position
            self.update()

    def x(self, time: float) -> float:
        return _MARGIN + time * self._scale

    def segment_at(self, point: QPoint) -> dict[str, Any] | None:
        row = (point.y() - _RULER) // _ROW
        if point.y() >= _RULER and row < len(self._state.channels):
            for segment in self._state.channels[row]["segments"]:
                # 短い区間も選べるよう、幅が足りない場合は広げて判定する
                left, width = self.x(segment["start"]), segment["length"] * self._scale
                extra = max(0.0, 6 - width) / 2
                if left - extra <= point.x() <= left + width + extra:
                    return segment
        return None

    def _part_at(self, point: QPoint, segment: dict[str, Any]) -> str:
        """つかんだ部分を返す。狭い区間では、移動を優先する。"""
        left, width = self.x(segment["start"]), segment["length"] * self._scale
        if width >= 3 * _EDGE:
            if point.x() <= left + _EDGE:
                return "start"
            if point.x() >= left + width - _EDGE:
                return "end"
        return "body"

    def mousePressEvent(self, event: QMouseEvent) -> None:
        point = event.position().toPoint()
        segment = self.segment_at(point)
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if not segment:
            # 空いた場所のクリックで選択を外す。選択がなければ、再生は全体になる
            if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self._state.set_selection(())
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._state.select(segment["id"], toggle=True)
            return
        if segment["id"] not in self._state.selection:
            self._state.select(segment["id"])
        part = self._part_at(point, segment)
        names = self._state.selection if part == "body" else (segment["id"],)
        self._drag = _Drag(
            part, point, segment["id"], placements(self._state.settings, names)
        )

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        point = event.position().toPoint()
        drag = self._drag
        if drag is None:
            segment = self.segment_at(point)
            edge = segment and self._part_at(point, segment) != "body"
            self.setCursor(
                Qt.CursorShape.SizeHorCursor if edge else Qt.CursorShape.ArrowCursor
            )
            return
        if not drag.moved and (point - drag.origin).manhattanLength() < 4:
            # 選ぶだけのつもりのクリックで、位置がずれることを防ぐ
            return
        drag.moved = True
        free = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        drag.after = self._dragged(drag, point, free)
        drag.valid = not overlapping(self._state.settings, drag.after)
        self.update()

    def _dragged(self, drag: "_Drag", point: QPoint, free: bool) -> list[Placement]:
        settings = self._state.settings
        seconds = (point.x() - drag.origin.x()) / self._scale
        targets = edges(settings, [item.segment for item in drag.before])
        distance = 0.0 if free else _SNAP / self._scale

        def adjust(time: float) -> float:
            snapped = snap(time, targets, distance)
            # 端に吸い付かない場合は、ミリ秒の単位に揃える
            return snapped if snapped != time or free else round(time, 3)

        grabbed = next(item for item in drag.before if item.segment == drag.segment)
        if drag.part == "end":
            return [stretch_end(grabbed, adjust(grabbed.end + seconds))]
        if drag.part == "start":
            return [stretch_start(grabbed, adjust(grabbed.start + seconds))]
        start = grabbed.start + seconds
        adjusted = adjust(start)
        if adjusted == round(start, 3) and not free:
            # 開始が吸い付かない場合は、終了で合わせる
            end = snap(start + grabbed.length, targets, distance)
            if end != start + grabbed.length:
                adjusted = end - grabbed.length
        rows = (point.y() - _RULER) // _ROW - (drag.origin.y() - _RULER) // _ROW
        return move(settings, drag.before, adjusted - grabbed.start, rows)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        drag, self._drag = self._drag, None
        if event.button() != Qt.MouseButton.LeftButton or drag is None:
            return
        if drag.moved:
            if drag.valid:
                steps = operations(drag.before, drag.after, self._state.stretch)
                label = "区間の移動" if drag.part == "body" else "長さの変更"
                if steps:
                    self._state.apply(steps, label)
            else:
                self._state.failed.emit("ほかの区間と重なる位置には置けません")
            self.update()
        elif len(self._state.selection) > 1:
            self._state.select(drag.segment)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        point = event.position().toPoint()
        row = (point.y() - _RULER) // _ROW
        inside = point.y() >= _RULER and row < len(self._state.channels)
        if inside and not self.segment_at(point):
            self.add_requested.emit(self._state.channels[row]["id"], self._time(point))

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        point = event.pos()
        row = (point.y() - _RULER) // _ROW
        if self._drag or point.y() < _RULER or row >= len(self._state.channels):
            return
        segment = self.segment_at(point)
        if segment and segment["id"] not in self._state.selection:
            self._state.select(segment["id"])
        self.menu_requested.emit(event.globalPos(), row, self._time(point))

    def _time(self, point: QPoint) -> float:
        """画面の位置の時刻を、ミリ秒の単位で返す。"""
        return max(0.0, round((point.x() - _MARGIN) / self._scale, 3))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and self._drag:
            self._cancel_drag()
        else:
            super().keyPressEvent(event)

    def _cancel_drag(self) -> None:
        self._drag = None
        self.update()

    def event(self, event: Any) -> bool:
        if isinstance(event, QHelpEvent):
            segment = self.segment_at(event.pos())
            if segment:
                tip = (
                    f"{segment['id']}　音色: {self._state.label(segment['tone'])}\n"
                    f"開始 {text.milliseconds(segment['start'])}、"
                    f"長さ {text.milliseconds(segment['length'])}\n"
                    f"音程 {text.segment_value('pitch', segment['pitch'])}"
                )
                QToolTip.showText(event.globalPos(), tip, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)

    def paintEvent(self, _event: QPaintEvent) -> None:
        painter = begin(self)
        self._paint_ruler(painter)
        audible = self._state.audible
        tones = list(self._state.settings["tones"])
        for row, channel in enumerate(self._state.channels):
            top = _RULER + row * _ROW
            painter.setPen(line_color(self))
            painter.drawLine(0, top, self.width(), top)
            painter.setOpacity(1 if channel["id"] in audible else 0.3)
            segments = sorted(channel["segments"], key=lambda item: item["start"])
            for segment, following in zip(segments, [*segments[1:], None]):
                color = tone_color(tones.index(segment["tone"]))
                limit = following["start"] if following else self._state.complete["duration"]
                self._paint_segment(painter, segment, limit, top, color)
            painter.setOpacity(1)
        if self._drag and self._drag.moved:
            self._paint_drag(painter, self._drag)
        if self._position is not None:
            x = self.x(self._position)
            painter.setPen(QPen(accent_color(self), 2))
            painter.drawLine(round(x), 0, round(x), self.height())

    def _paint_drag(self, painter: QPainter, drag: _Drag) -> None:
        """移動先の枠と時刻を描く。置けない場合は赤にする。"""
        names = [channel["id"] for channel in self._state.channels]
        color = accent_color(self) if drag.valid else QColor("#d13438")
        painter.setPen(QPen(color, 2, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for item in drag.after:
            top = _RULER + names.index(item.channel) * _ROW
            width = item.length * self._scale
            painter.drawRoundedRect(QRectF(self.x(item.start), top + 4, width, _ROW - 8), 4, 4)
        item = next(item for item in drag.after if item.segment == drag.segment)
        label = f"{text.milliseconds(item.start)}〜{text.milliseconds(item.end)}"
        if drag.part != "body":
            label += f"（長さ {text.milliseconds(item.length)}）"
        box = QRectF(painter.fontMetrics().boundingRect(label)).adjusted(-6, -3, 6, 3)
        # 表示の範囲の外へ動かしている間も、時刻を読めるようにする
        shown = self.visibleRegion().boundingRect()
        left = min(max(self.x(item.start), shown.left()), shown.right() - box.width())
        box.moveTo(left, 1)
        painter.fillRect(box, self.palette().base())
        painter.setPen(QPen(color))
        painter.drawRect(box)
        painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter), label)

    def _paint_ruler(self, painter: QPainter) -> None:
        duration = self._end
        interval = tick_interval(duration, duration * self._scale / 90)
        number = 0
        while number * interval <= duration + 1e-9:
            x = round(self.x(number * interval))
            painter.setPen(line_color(self, 0.12))
            painter.drawLine(x, _RULER, x, self.height())
            painter.setPen(line_color(self, 0.75))
            label = text.milliseconds(number * interval)
            if x + 3 + painter.fontMetrics().horizontalAdvance(label) <= self.width():
                painter.drawText(x + 3, 16, label)
            painter.drawLine(x, _RULER - 6, x, _RULER)
            number += 1

    def _paint_segment(
        self, painter: QPainter, segment: dict[str, Any], limit: float, top: int, color: Any
    ) -> None:
        left, width = self.x(segment["start"]), max(2.0, segment["length"] * self._scale)
        area = QRectF(left, top + 4, width, _ROW - 8)
        end = segment["start"] + segment["length"]
        release = release_time(self._state.resolved_tone(segment["tone"]))
        tail = min(release, max(0.0, limit - end)) * self._scale
        if tail > 1:
            # 余韻は、区間の後ろに薄い三角形で示す
            color.setAlphaF(0.25)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            right = left + width
            painter.drawPolygon(
                polygon([(right, area.top()), (right + tail, area.bottom()), (right, area.bottom())])
            )
        color.setAlphaF(0.22)
        selected = segment["id"] in self._state.selection
        painter.setBrush(color)
        color.setAlphaF(1)
        painter.setPen(QPen(accent_color(self) if selected else color, 3 if selected else 1))
        painter.drawRoundedRect(area, 4, 4)

        # 音量の変化を区間の中に描き、音の形が分かるようにする
        color.setAlphaF(0.4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        inside = area.adjusted(2, 2, -2, -2)
        if inside.width() > 2:
            line = curve_line(segment.get("volume", 1), segment["length"])
            shape = [
                (
                    inside.left() + time / segment["length"] * inside.width(),
                    inside.bottom() - level * inside.height(),
                )
                for time, level in line
            ]
            corners = [(inside.right(), inside.bottom()), (inside.left(), inside.bottom())]
            painter.drawPolygon(polygon([*shape, *corners]))
        if width > 34:
            painter.setPen(line_color(self, 0.95))
            flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            metrics = painter.fontMetrics()
            pitch = text.short_pitch(segment["pitch"])
            name = tone_label(self._state.settings, segment["tone"])
            for part, line in (
                (inside.adjusted(3, 0, 0, -inside.height() / 2), name),
                (inside.adjusted(3, inside.height() / 2, 0, 0), pitch),
            ):
                shown = metrics.elidedText(
                    line, Qt.TextElideMode.ElideRight, int(part.width())
                )
                painter.drawText(part, int(flags), shown)


class _ChannelHeader(QWidget):
    """チャンネル名、音量と、消音・単独再生のボタン。"""

    def __init__(self, state: State, channel: str) -> None:
        super().__init__()
        self.channel = channel
        self._state = state
        self.setFixedHeight(_ROW)
        self._name = QLabel(channel)
        self._volume = number_editor(
            f"{channel} の音量",
            VOLUME,
            lambda: self._settings().get("volume", 1),
            lambda value: state.set_value(f"{channel}.volume", value, "チャンネルの音量"),
            state.failed.emit,
        )
        self._volume.setFixedWidth(56)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(self._name)
        names.addWidget(self._volume)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 1, 4, 1)
        layout.setSpacing(2)
        layout.addLayout(names, 1)
        self._buttons = []
        for label, tip, change, names_in_use in (
            ("消音", MUTE, state.set_muted, lambda: state.muted),
            ("単独", SOLO, state.set_solo, lambda: state.solo),
        ):
            button = QToolButton()
            button.setText(label)
            button.setToolTip(tip)
            button.setAccessibleName(f"{channel} {label}")
            button.setCheckable(True)
            button.clicked.connect(lambda checked, change=change: change(channel, checked))
            layout.addWidget(button)
            self._buttons.append((button, names_in_use))
        menu = QMenu(self)
        menu.addAction("メモを編集…", self._edit_memo)
        menu.addAction(
            "チャンネルを削除",
            lambda: state.apply([{"op": "remove", "id": channel}], "チャンネルの削除"),
        )
        more = QToolButton()
        more.setText("…")
        more.setAccessibleName(f"{channel} の操作")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        more.setMenu(menu)
        layout.addWidget(more)
        describe(self, special=((self._volume, CHANNEL_VOLUME), (more, CHANNEL_MENU)))
        self.refresh()

    def refresh(self) -> None:
        self._volume.refresh()
        self._name.setToolTip(self._settings().get("memo", ""))
        for button, names in self._buttons:
            button.setChecked(self.channel in names())

    def _settings(self) -> dict[str, Any]:
        return next((item for item in self._state.channels if item["id"] == self.channel), {})

    def _edit_memo(self) -> None:
        memo = ask_memo(self, self._settings().get("memo", ""))
        if memo is not None:
            self._state.set_value(f"{self.channel}.memo", memo, "メモ")


class _Scroll(QScrollArea):
    """横だけをスクロールする。"""

    def __init__(self, timeline: "Timeline") -> None:
        super().__init__()
        self._timeline = timeline
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def wheelEvent(self, event: QWheelEvent) -> None:
        # 時間の範囲の変更は、外側でまとめて扱う
        event.ignore()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._timeline.resized()


class Timeline(QScrollArea):
    """左にチャンネル名、右に発音区間を表示する。"""

    add_requested = Signal(str, float)
    menu_requested = Signal(QPoint, int, float)
    range_changed = Signal()

    def __init__(self, state: State) -> None:
        super().__init__()
        self._state = state
        # 表示する時間の、通常の範囲に対する倍率。大きいほど広い時間を示す
        self.range = 1.0
        self._channel_headers: list[_ChannelHeader] = []
        self._canvas = _Canvas(state)
        self._scroll = _Scroll(self)
        self._scroll.setWidget(self._canvas)
        self._headers = QWidget()
        self._headers.setFixedWidth(_HEADER)
        self._header_layout = QVBoxLayout(self._headers)
        self._header_layout.setContentsMargins(0, _RULER, 0, 0)
        self._header_layout.setSpacing(0)
        content = QWidget()
        layout = QHBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._headers, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self._scroll, 1, Qt.AlignmentFlag.AlignTop)
        self.setWidget(content)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        state.settings_changed.connect(self._refresh)
        state.selection_changed.connect(self._show_selection)
        state.audible_changed.connect(self._refresh)
        self._canvas.add_requested.connect(self.add_requested)
        self._canvas.menu_requested.connect(self.menu_requested)
        self._refresh()

    def sizeHint(self) -> QSize:
        return QSize(640, _RULER + 5 * _ROW)

    def set_position(self, position: float | None) -> None:
        self._canvas.set_position(position)
        if position is not None and self.range < 1:
            self._scroll.ensureVisible(round(self._canvas.x(position)), 0, 40, 0)

    def fit(self) -> None:
        """すべての区間が収まる、通常の範囲にする。"""
        self._show_range(1.0)

    @property
    def view(self) -> tuple[float, int]:
        """表示中の範囲と、横の位置を返す。"""
        return self.range, self._scroll.horizontalScrollBar().value()

    def restore(self, view: tuple[float, int] | None) -> None:
        """前に示していた範囲へ戻す。なければ、通常の範囲にする。"""
        self._show_range(view[0] if view else 1.0)
        if view:
            self._scroll.horizontalScrollBar().setValue(view[1])

    def widen(self, factor: float, detail: bool = False, anchor: float | None = None) -> None:
        """表示する時間の範囲を factor 倍にする。通常の範囲の 1〜10 倍に収める。

        detail では、通常の範囲より狭くもでき、anchor（表示領域の左からの画素数）の時刻を保つ。
        """
        before = self.range
        lowest = min(1.0, before)
        if detail:
            lowest = min(1.0, self._fitting_scale() / _MAXIMUM_SCALE)
        after = min(max(before * factor, lowest), MAXIMUM_RANGE)
        if math.isclose(after, 1) or min(before, after) < 1 < max(before, after):
            # 範囲を変える途中で、通常の範囲に必ず止まるようにする
            after = 1.0
        if anchor is None:
            anchor = self._scroll.viewport().width() / 2
        time = (self._scroll.horizontalScrollBar().value() + anchor - _MARGIN) / self._canvas.scale
        self._show_range(after)
        if after < 1:
            place = time * self._canvas.scale + _MARGIN - anchor
            self._scroll.horizontalScrollBar().setValue(round(place))

    def wheelEvent(self, event: QWheelEvent) -> None:
        turn = event.angleDelta().y() / 120
        detail = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        place = event.position().x() - _HEADER
        if not detail and place < 0 and self.verticalScrollBar().maximum() > 0:
            # チャンネルが多いときは、チャンネル名の上で縦に動かせるようにする
            super().wheelEvent(event)
            return
        if turn and not self._canvas.dragging:
            self.widen(RANGE_STEP**turn, detail, max(place, 0.0))
        event.accept()

    def resized(self) -> None:
        if self.range >= 1:
            self._show_range(self.range)
        else:
            self._keep_scale()

    def _show_range(self, value: float) -> None:
        self.range = value
        start, length = shown_span(self._state)
        scale = self._fitting_scale() / value
        self._canvas.set_scale(scale, start + length * max(value, 1.0))
        if value >= 1:
            self._scroll.horizontalScrollBar().setValue(round(start * scale))
        self.range_changed.emit()

    def _keep_scale(self) -> None:
        """サウンドの長さや窓の幅が変わっても、区間の見える大きさを保つ。"""
        value = self._fitting_scale() / self._canvas.scale
        if self.range < 1:
            self._show_range(min(value, 1.0))
        else:
            self._show_range(min(max(value, 1.0), MAXIMUM_RANGE))

    def _fitting_scale(self) -> float:
        width = self._scroll.viewport().width() - 2 * _MARGIN
        return max(width, 100) / shown_span(self._state)[1]

    def take_focus(self) -> None:
        self._canvas.setFocus()

    def _refresh(self) -> None:
        names = [channel["id"] for channel in self._state.channels]
        if [header.channel for header in self._channel_headers] != names:
            self._rebuild(names)
        for header in self._channel_headers:
            header.refresh()
        if self.range == 1:
            self.fit()
        else:
            self._keep_scale()

    def _rebuild(self, names: list[str]) -> None:
        for header in self._channel_headers:
            self._header_layout.removeWidget(header)
            header.hide()
            header.deleteLater()
        self._channel_headers = [_ChannelHeader(self._state, name) for name in names]
        for header in self._channel_headers:
            self._header_layout.addWidget(header)
        bar = self._scroll.horizontalScrollBar().sizeHint().height()
        self._scroll.setFixedHeight(_RULER + len(names) * _ROW + bar)

    def _show_selection(self) -> None:
        self._canvas.update()
        segment = self._state.segment
        if segment:
            center = segment["start"] + segment["length"] / 2
            place = round(self._canvas.x(center))
            left = self._scroll.horizontalScrollBar().value()
            if not left <= place <= left + self._scroll.viewport().width():
                self._scroll.ensureVisible(place, 0, 60, 0)
