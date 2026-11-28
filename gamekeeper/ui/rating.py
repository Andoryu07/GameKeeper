"""A clickable 0.5-10 star rating (half stars allowed)."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import style


def star_path(cx: float, cy: float, r: float) -> QPainterPath:
    p = QPainterPath()
    for i in range(10):
        rad = r if i % 2 == 0 else r * 0.45
        a = math.radians(-90 + i * 36)
        pt = QPointF(cx + rad * math.cos(a), cy + rad * math.sin(a))
        p.moveTo(pt) if i == 0 else p.lineTo(pt)
    p.closeSubpath()
    return p


def format_rating(v: float) -> str:
    """7.5 -> '7.5', 8.0 -> '8'."""
    return f"{v:g}"


def paint_stars(p: QPainter, rect: QRectF, value: float, count: int = 10, gap: float = 3.0,
                empty: str | None = None):
    size = min(rect.height(), (rect.width() - gap * (count - 1)) / count)
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    outline = QPen(QColor(empty or "#4b5463"), 1.2)
    for i in range(count):
        cx = rect.x() + i * (size + gap) + size / 2
        path = star_path(cx, rect.center().y(), size / 2)
        fill = max(0.0, min(1.0, value - i))      # 1 = full, 0.5 = half, 0 = empty
        if fill < 1:
            p.setPen(outline)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        if fill > 0:
            p.save()
            if fill < 1:     # gold on the left half only
                p.setClipRect(QRectF(cx - size / 2 - 1, rect.y() - 1, size * fill + 1, rect.height() + 2))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(style.GOLD))
            p.drawPath(path)
            p.restore()
    p.restore()


class StarRating(QWidget):
    """10 stars, in half steps: the left half of a star gives a half, the right half a whole."""

    changed = Signal(float)

    def __init__(self, star_size: int = 26, parent=None):
        super().__init__(parent)
        self.value = 0.0
        self._hover = 0.0
        self.star = star_size
        self.gap = 5
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setToolTip("Click the left half of a star for a half star, the right half for a full one. "
                        "Click your current rating again to clear it.")

    def sizeHint(self):
        return QSize(self.star * 10 + self.gap * 9 + 2, self.star + 2)

    def set_value(self, v: float):
        self.value = max(0.0, min(10.0, round(float(v) * 2) / 2))
        self.update()

    def _value_at(self, x: float) -> float:
        step = self.star + self.gap
        i = int(max(x - 1, 0) // step)               # which star
        within = (x - 1) - i * step                  # position inside that star
        v = i + (0.5 if within < self.star / 2 else 1.0)
        return max(0.5, min(10.0, v))

    def mouseMoveEvent(self, e):
        self._hover = self._value_at(e.position().x())
        self.update()

    def leaveEvent(self, e):
        self._hover = 0.0
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            v = self._value_at(e.position().x())
            self.value = 0.0 if v == self.value else v
            self.changed.emit(self.value)
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        paint_stars(p, QRectF(1, 1, self.width() - 2, self.star), self._hover or self.value, gap=self.gap,
                    empty="#6b7682" if self._hover else None)
