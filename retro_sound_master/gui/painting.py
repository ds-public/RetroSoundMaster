"""自前で描く部品に共通する色と処理。"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget

# 色の見え方の違いがあっても区別しやすいよう、明るさも変えて並べる
_HUES = ((210, 150), (28, 190), (150, 120), (330, 130), (265, 120), (50, 180), (185, 150), (0, 150))


def tone_color(index: int) -> QColor:
    """トーンごとの色を返す。"""
    hue, saturation = _HUES[index % len(_HUES)]
    return QColor.fromHsl(hue, saturation, 130)


def line_color(widget: QWidget, strength: float = 0.2) -> QColor:
    """明るい画面と暗い画面の両方で見える、目盛りや枠の色を返す。"""
    color = widget.palette().color(QPalette.ColorRole.Text)
    color.setAlphaF(strength)
    return color


def accent_color(widget: QWidget) -> QColor:
    return widget.palette().color(QPalette.ColorRole.Highlight)


def begin(widget: QWidget) -> QPainter:
    """背景を塗った状態で描き始める。"""
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.fillRect(widget.rect(), widget.palette().color(QPalette.ColorRole.Base))
    return painter


def polygon(points: list[tuple[float, float]]) -> QPolygonF:
    return QPolygonF([QPointF(x, y) for x, y in points])


def play_all_icon() -> QIcon:
    """並んだ区間の上に再生の三角を置き、全区間の再生を表すアイコンを描く。

    明るい画面と暗い画面の両方で見えるよう、中間の明るさの色を使う。
    """
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(size / 16, size / 16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(46, 158, 91))
        painter.drawPolygon(polygon([(4, 0.5), (13, 5.25), (4, 10)]))
        painter.setBrush(QColor(59, 130, 208))
        for left in (0.5, 5.75, 11):
            painter.drawRoundedRect(QRectF(left, 11.5, 4.5, 4), 1, 1)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def tick_interval(span: float, count: float) -> float:
    """span を count 個ほどに分ける、切りのよい目盛りの間隔を返す。"""
    if span <= 0:
        return 1.0
    rough = span / max(count, 1)
    unit = 10.0
    while unit > rough:
        unit /= 10
    while unit * 10 <= rough:
        unit *= 10
    return next(unit * step for step in (1, 2, 5, 10) if unit * step >= rough)
