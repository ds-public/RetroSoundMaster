"""トーンの特徴を示す図。接続図、エンベロープ、波形、倍音、サンプル。"""

from collections.abc import Sequence
from typing import Any

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QMouseEvent, QPainter, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget
from retro_synth.algorithms import Algorithm, find_algorithm
from retro_synth.sample import decode_sample, sample_duration

from retro_sound_master.gui.painting import accent_color, begin, line_color, polygon


class Diagram(QWidget):
    """高さを固定し、幅は領域に合わせる図の共通部分。"""

    def __init__(self, height: int, description: str) -> None:
        super().__init__()
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(description)
        self.setToolTip(description)

    def paintEvent(self, _event: QPaintEvent) -> None:
        painter = begin(self)
        painter.setPen(line_color(self))
        painter.drawRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))
        self.paint(painter, self.area())

    def area(self) -> QRectF:
        return QRectF(self.rect()).adjusted(8, 8, -8, -8)

    def paint(self, painter: QPainter, area: QRectF) -> None:
        raise NotImplementedError


def place_operators(algorithm: Algorithm, count: int) -> dict[int, tuple[float, int]]:
    """接続図でのオペレーターの位置を、左からの列と、下からの段で返す。"""
    targets: dict[int, list[int]] = {number: [] for number in range(1, count + 1)}
    for target, sources in algorithm.modulators.items():
        for source in sources:
            targets[source].append(target)

    def level(number: int) -> int:
        return 1 + max(map(level, targets[number])) if targets[number] else 0

    places: dict[int, tuple[float, int]] = {}
    column = 0

    def place(number: int) -> float:
        nonlocal column
        # 複数を変調するオペレーターは、最初の変調先の上に置く
        children = [
            source
            for source in algorithm.modulators.get(number, ())
            if min(targets[source]) == number
        ]
        if children:
            columns = [place(child) for child in children]
            position = sum(columns) / len(columns)
        else:
            position = float(column)
            column += 1
        places[number] = (position, level(number))
        return position

    for carrier in algorithm.carriers:
        place(carrier)
    return places


class AlgorithmDiagram(Diagram):
    """FM の接続図。上が変調する側、下が音として出る側。"""

    def __init__(self) -> None:
        super().__init__(72, "オペレーターの接続図。下の段が音として出る")

    def show_algorithm(self, source: str, count: int, number: int) -> None:
        self._algorithm = find_algorithm(source, count, number)
        self._places = place_operators(self._algorithm, count)
        rows = 1 + max(row for _, row in self._places.values())
        self.setFixedHeight(34 + rows * 38)
        self.update()

    def paint(self, painter: QPainter, area: QRectF) -> None:
        columns = 1 + max(column for column, _ in self._places.values())
        step = min(52.0, area.width() / (columns + 0.6))
        left = area.center().x() - (columns - 1) * step / 2
        size = min(24.0, step * 0.6)

        def center(number: int) -> QPointF:
            column, row = self._places[number]
            return QPointF(left + column * step, area.bottom() - 24 - row * 38)

        painter.setPen(QPen(line_color(self, 0.7), 1.5))
        for target, sources in self._algorithm.modulators.items():
            for source in sources:
                painter.drawLine(center(source), center(target))
        bottom = area.bottom() - 2
        for carrier in self._algorithm.carriers:
            painter.drawLine(center(carrier), QPointF(center(carrier).x(), bottom))
        ends = [center(number).x() for number in self._algorithm.carriers]
        painter.drawLine(QPointF(min(ends) - 10, bottom), QPointF(max(ends) + 10, bottom))

        origin, target = self._algorithm.feedback
        start, end = center(origin), center(target)
        right = max(start.x(), end.x()) + size / 2 + 8
        edge = size / 2 + 5
        painter.setPen(QPen(accent_color(self), 1.5))
        painter.drawPolyline(
            polygon(
                [
                    (start.x(), start.y() + size / 2),
                    (start.x(), start.y() + edge),
                    (right, start.y() + edge),
                    (right, end.y() - edge),
                    (end.x(), end.y() - edge),
                    (end.x(), end.y() - size / 2),
                ]
            )
        )
        for number in self._places:
            box = QRectF(0, 0, size, size)
            box.moveCenter(center(number))
            carrier = number in self._algorithm.carriers
            painter.setPen(QPen(line_color(self, 0.9), 2 if carrier else 1))
            painter.setBrush(self.palette().base())
            painter.drawRoundedRect(box, 4, 4)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, str(number))


class EnvelopeDiagram(Diagram):
    """エンベロープの形。区間の終了は縦の点線で示す。"""

    def __init__(self) -> None:
        super().__init__(64, "エンベロープの形。点線は発音区間の終了")

    def show_envelope(self, envelope: dict[str, Any]) -> None:
        self.update()
        self._held, self._released = _envelope_lines(envelope)

    def paint(self, painter: QPainter, area: QRectF) -> None:
        total = self._released[-1][0] or 1

        def place(time: float, level: float) -> tuple[float, float]:
            return area.left() + time / total * area.width(), area.bottom() - level * area.height()

        end = place(self._held[-1][0], 0)[0]
        painter.setPen(QPen(line_color(self, 0.5), 1, Qt.PenStyle.DotLine))
        painter.drawLine(QPointF(end, area.top()), QPointF(end, area.bottom()))
        painter.setPen(QPen(accent_color(self), 2))
        line = [place(*point) for point in self._held + self._released]
        painter.drawPolyline(polygon(line))


type _Line = list[tuple[float, float]]


def _envelope_lines(envelope: dict[str, Any]) -> tuple[_Line, _Line]:
    """発音中と余韻の折れ線を返す。持続する部分は、残りの長さに応じた幅にする。"""
    if "times" in envelope:
        times, levels = envelope["times"], envelope["levels"]
        held = [(0.0, levels[3])]
        for time, level in zip(times[:3], levels[:3]):
            held.append((held[-1][0] + time, level))
        release, final = times[3], levels[3]
        fall = None
    else:
        attack, decay, sustain = (envelope[name] for name in ("attack", "decay", "sustain"))
        # 時間が0の段階は、直ちに次の値から始まる
        held = [(0.0, 0.0), (attack, 1.0), (attack + decay, sustain)]
        release, final = envelope["release"], 0.0
        fall = envelope.get("sustain_decay")
    moving = held[-1][0] + release
    sustained = max(moving * 0.35, 0.05)
    start, level = held[-1]
    if fall is not None:
        reached = min(sustained, fall)
        level *= 1 - reached / fall if fall else 0
        held.append((start + reached, level))
    held.append((start + sustained, level))
    end = held[-1][0]
    return held, [(end, level), (end + release, final)]


class _Drawable(Diagram):
    """マウスでなぞって、値の並びを描く図。ボタンを離した時点で確定する。"""

    drawn = Signal(object)

    def __init__(self, height: int, description: str) -> None:
        super().__init__(height, description)
        self._values: list[Any] = []
        self._shown: list[Any] = []
        self._last: tuple[int, Any] | None = None
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def show_values(self, values: Sequence[Any]) -> None:
        self._values = list(values)
        if self._last is None:
            self._shown = list(values)
            self.update()

    def locate(self, position: QPointF) -> tuple[int, Any]:
        """マウスの位置を、何番目の値をいくつにするかに直す。"""
        raise NotImplementedError

    def put(self, index: int, value: Any) -> None:
        self._shown[index] = value

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._last = self.locate(event.position())
            self.put(*self._last)
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._last is None:
            return
        index, value = self.locate(event.position())
        start, before = self._last
        # 速く動かして飛ばした分は、直線で埋める
        step = 1 if index >= start else -1
        for number in range(start, index + step, step):
            ratio = (number - start) / (index - start) if index != start else 1
            self.put(number, self.between(before, value, ratio))
        self._last = (index, value)
        self.update()

    @staticmethod
    def between(before: Any, after: Any, ratio: float) -> Any:
        return round(before + (after - before) * ratio, 2)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._last is not None and event.button() == Qt.MouseButton.LeftButton:
            self._last = None
            if self._shown != self._values:
                self.drawn.emit(list(self._shown))
            # 反映できなかった場合は、元の値に戻す
            self.show_values(self._values)


class WaveDiagram(_Drawable):
    """波形メモリの1周期分の波形。"""

    def __init__(self) -> None:
        super().__init__(120, "1周期分の波形。マウスでなぞって描けます")

    def locate(self, position: QPointF) -> tuple[int, int]:
        area, count = self.area(), len(self._shown)
        index = int((position.x() - area.left()) / area.width() * count)
        value = round((area.center().y() - position.y()) / area.height() * 2 * 128)
        return min(max(index, 0), count - 1), min(max(value, -128), 127)

    @staticmethod
    def between(before: int, after: int, ratio: float) -> int:
        return round(before + (after - before) * ratio)

    def paint(self, painter: QPainter, area: QRectF) -> None:
        painter.setPen(line_color(self))
        painter.drawLine(
            QPointF(area.left(), area.center().y()), QPointF(area.right(), area.center().y())
        )
        step = area.width() / len(self._shown)
        line = []
        for index, value in enumerate(self._shown):
            y = area.center().y() - value / 128 * area.height() / 2
            line += [(area.left() + index * step, y), (area.left() + (index + 1) * step, y)]
        painter.setPen(QPen(accent_color(self), 2))
        painter.drawPolyline(polygon(line))


class HarmonicsDiagram(_Drawable):
    """倍音ごとの強さの棒グラフ。ない倍音の場所をなぞると、その番号まで増える。"""

    _SLOTS = 32
    _LABEL = 14

    def __init__(self) -> None:
        super().__init__(120, "倍音ごとの強さ。左から番号1。マウスでなぞって変えられます")

    def locate(self, position: QPointF) -> tuple[int, float]:
        area = self.area()
        index = int((position.x() - area.left()) / area.width() * self._SLOTS)
        height = area.height() - self._LABEL
        level = round((area.top() + height - position.y()) / height, 2)
        return min(max(index, 0), self._SLOTS - 1), min(max(level, 0.0), 1.0)

    def put(self, index: int, value: float) -> None:
        self._shown += [0] * (index + 1 - len(self._shown))
        self._shown[index] = value

    def paint(self, painter: QPainter, area: QRectF) -> None:
        step = area.width() / self._SLOTS
        base = area.bottom() - self._LABEL
        height = base - area.top()
        flags = int(Qt.AlignmentFlag.AlignCenter)
        for index in range(self._SLOTS):
            left = area.left() + index * step
            if index < len(self._shown):
                level = self._shown[index] * height
                bar = QRectF(left + step * 0.15, base - level, step * 0.7, level)
                painter.fillRect(bar, accent_color(self))
            if index == 0 or (index + 1) % 4 == 0:
                # 使っていない番号は薄く示す
                painter.setPen(line_color(self, 0.75 if index < len(self._shown) else 0.3))
                box = QRectF(left + step / 2 - 12, base + 1, 24, self._LABEL)
                painter.drawText(box, flags, str(index + 1))
        painter.setPen(line_color(self, 0.5))
        painter.drawLine(QPointF(area.left(), base), QPointF(area.right(), base))


class SampleDiagram(Diagram):
    """PCM のサンプルの波形と、再生範囲・ループの範囲。"""

    def __init__(self) -> None:
        super().__init__(110, "サンプルの波形。明るい部分が再生範囲、帯がループの範囲")
        self._data: str | None = None

    def show_tone(self, tone: dict[str, Any]) -> None:
        sample = tone["sample"]
        if sample["data"] != self._data:
            self._data = sample["data"]
            self._samples = decode_sample(sample["data"], sample["bits"])
        self._duration = sample_duration(sample)
        self.update()
        self._range = (tone["start"], tone["end"])
        self._loop = tone["loop"]

    def paint(self, painter: QPainter, area: QRectF) -> None:
        def x(time: float) -> float:
            return area.left() + time / self._duration * area.width()

        if self._loop:
            color = accent_color(self)
            color.setAlphaF(0.25)
            start, end = x(self._loop["start"]), x(self._loop["end"])
            painter.fillRect(QRectF(start, area.top(), end - start, area.height()), color)
        columns = max(1, min(int(area.width()), len(self._samples)))
        edges = np.linspace(0, len(self._samples), columns, endpoint=False).astype(int)
        high = np.maximum.reduceat(self._samples, edges)
        low = np.minimum.reduceat(self._samples, edges)
        middle, half = area.center().y(), area.height() / 2
        step = area.width() / columns
        shape = QPolygonF()
        for index in range(columns):
            shape.append(QPointF(area.left() + (index + 0.5) * step, middle - high[index] * half))
        for index in reversed(range(columns)):
            y = middle - low[index] * half + 1
            shape.append(QPointF(area.left() + (index + 0.5) * step, y))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent_color(self))
        painter.drawPolygon(shape)
        # 使わない範囲は、背景の色を重ねて薄く見せる
        shade = self.palette().base().color()
        shade.setAlphaF(0.75)
        start, end = x(self._range[0]), x(self._range[1])
        painter.fillRect(QRectF(area.left(), area.top(), start - area.left(), area.height()), shade)
        painter.fillRect(QRectF(end, area.top(), area.right() - end, area.height()), shade)
