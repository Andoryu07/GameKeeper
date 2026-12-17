"""Small animation helpers: hover glows, gliding underlines, count-ups, smooth fills.

Everything here is decoration: if an animation can't run, the widget still
works and simply shows its final state.
"""
from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QRectF, Qt, QTimer, QVariantAnimation, Property,
)
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QProgressBar, QPushButton, QWidget

from . import style

GLOW_COLORS = {"Primary": "#47bfff", "Play": "#8ed629", "Locate": "#47bfff"}


def repolish(widget: QWidget):
    """Re-apply the stylesheet after a property change and redraw right away.

    Without this, a button whose look depends on a property (or on being
    checked) can keep showing its old look while the cursor is over it.
    """
    st = widget.style()
    st.unpolish(widget)
    st.polish(widget)
    widget.update()


# --------------------------------------------------------------------------- #
# Hover glow for the main buttons (installed app-wide in app.py)
# --------------------------------------------------------------------------- #
class _Glow(QObject):
    def __init__(self, button: QPushButton, color: str):
        super().__init__(button)
        self.button = button
        self.effect = QGraphicsDropShadowEffect(button)
        self.effect.setOffset(0, 0)
        self.color = QColor(color)
        self.effect.setColor(self._col(0.0))
        self.effect.setBlurRadius(8)
        button.setGraphicsEffect(self.effect)
        self.anim = QVariantAnimation(self, duration=220, easingCurve=QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self._apply)
        self.level = 0.0
        button.installEventFilter(self)

    def _col(self, t: float) -> QColor:
        c = QColor(self.color)
        c.setAlphaF(0.15 + 0.6 * t)
        return c

    def _apply(self, t):
        self.level = float(t)
        self.effect.setBlurRadius(8 + 18 * self.level)
        self.effect.setColor(self._col(self.level))

    def _to(self, target: float):
        self.anim.stop()
        self.anim.setStartValue(self.level)
        self.anim.setEndValue(target)
        self.anim.start()

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Enter and self.button.isEnabled():
            self._to(1.0)
        elif t in (QEvent.Leave, QEvent.EnabledChange):
            self._to(0.0)
        return False


class GlowInstaller(QObject):
    """App-wide button touches, including buttons in dialogs:

    * Primary / Play buttons get the hover glow.
    * Toggle buttons (filters, currency switches, tabs) redraw the moment they
      change, instead of waiting for the cursor to leave them.
    """

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Show and isinstance(obj, QPushButton) and not obj.property("_fx"):
            obj.setProperty("_fx", True)
            color = GLOW_COLORS.get(obj.objectName())
            if color and obj.graphicsEffect() is None:
                _Glow(obj, color)
            if obj.isCheckable():
                obj.toggled.connect(lambda _on, b=obj: repolish(b))
        return False


# --------------------------------------------------------------------------- #
# Top-bar link with an underline that glides in on hover / when active
# --------------------------------------------------------------------------- #
class NavButton(QPushButton):
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName("NavLink")
        self.setCursor(Qt.PointingHandCursor)
        self._line = 0.0
        self._hover = False
        self._active = False
        self.anim = QPropertyAnimation(self, b"line", self, duration=260, easingCurve=QEasingCurve.OutCubic)

    def get_line(self):
        return self._line

    def set_line(self, v):
        self._line = v
        self.update()

    line = Property(float, get_line, set_line)

    def set_active(self, on: bool):
        self._active = on
        self.setProperty("active", on)
        self.style().unpolish(self)
        self.style().polish(self)
        self._animate()

    def _animate(self):
        target = 1.0 if self._active else (0.55 if self._hover else 0.0)
        self.anim.stop()
        self.anim.setStartValue(self._line)
        self.anim.setEndValue(target)
        self.anim.start()

    def enterEvent(self, e):
        self._hover = True
        self._animate()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self._animate()
        super().leaveEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._line <= 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = (self.width() - 16) * self._line
        x = (self.width() - w) / 2
        c = QColor(style.ACCENT if self._active else style.TEXT)
        c.setAlphaF(1.0 if self._active else 0.6)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(x, self.height() - 3, w, 3), 1.5, 1.5)


# --------------------------------------------------------------------------- #
# Values that move instead of jumping
# --------------------------------------------------------------------------- #
def animate_progress(bar: QProgressBar, value: int, maximum: int | None = None, ms: int = 600):
    """Fill a progress bar smoothly up to its new value."""
    if maximum is not None:
        bar.setMaximum(maximum)
    anim = getattr(bar, "_fx_anim", None)
    if anim is None:
        anim = QPropertyAnimation(bar, b"value", bar)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        bar._fx_anim = anim
    anim.stop()
    anim.setDuration(ms)
    anim.setStartValue(min(bar.value(), value) if bar.value() >= 0 else 0)
    anim.setEndValue(value)
    anim.start()


def count_up(label, value: float, fmt, ms: int = 700, start: float | None = None):
    """Count a number up (or down) to ``value``; ``fmt(number) -> str``."""
    anim = getattr(label, "_fx_count", None)
    if anim is None:
        anim = QVariantAnimation(label)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        label._fx_count = anim
        anim.valueChanged.connect(lambda v: label.setText(label._fx_fmt(float(v))))
    label._fx_fmt = fmt
    anim.stop()
    begin = start if start is not None else getattr(label, "_fx_value", 0.0)
    label._fx_value = value
    if abs(begin - value) < 1e-9:
        label.setText(fmt(value))
        return
    anim.setDuration(ms)
    anim.setStartValue(float(begin))
    anim.setEndValue(float(value))
    anim.start()


def fade_in(widget: QWidget, ms: int = 220, rise: int = 14):
    """Fade a widget in while it slides up a little (used when pages change)."""
    eff = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(eff)
    fade = QPropertyAnimation(eff, b"opacity", widget, duration=ms, easingCurve=QEasingCurve.OutCubic)
    fade.setStartValue(0.0)
    fade.setEndValue(1.0)
    end = widget.pos()
    slide = QPropertyAnimation(widget, b"pos", widget, duration=ms + 60, easingCurve=QEasingCurve.OutCubic)
    slide.setStartValue(end + QPoint(0, rise))
    slide.setEndValue(end)

    def done():
        widget.setGraphicsEffect(None)      # effects slow down painting; remove when finished
        widget.move(end)
    fade.finished.connect(done)
    fade.start()
    slide.start()
    widget._fx_fade = (fade, slide)


class RowToggle(QObject):
    """Tick a checklist row by clicking anywhere on it, not just its little box.

    Installed once on the application. After a click on a checkable row of a list or
    tree, if Qt didn't flip the box itself (the click wasn't on it), the row is flipped.
    A double-click (e.g. to rename a row) puts it back.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pressed = None          # (view, item, column, state) of the last press
        self._flipped = None          # the row this flipped last (a double-click undoes it)

    def _hit(self, viewport, pos):
        from PySide6.QtWidgets import QListWidget, QTreeWidget
        view = viewport.parent()
        if isinstance(view, QListWidget):
            item = view.itemAt(pos)
            return (view, item, 0) if item is not None and item.flags() & Qt.ItemIsUserCheckable else None
        if isinstance(view, QTreeWidget):
            item = view.itemAt(pos)
            return (view, item, 0) if item is not None and item.flags() & Qt.ItemIsUserCheckable else None
        return None

    @staticmethod
    def _state(item, col):
        return item.checkState(col) if hasattr(item, "treeWidget") else item.checkState()

    @staticmethod
    def _set(item, col, state):
        if hasattr(item, "treeWidget"):
            item.setCheckState(col, state)
        else:
            item.setCheckState(state)

    def eventFilter(self, obj, event):
        t = event.type()
        if t in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick) \
                and event.button() == Qt.LeftButton and isinstance(obj, QWidget) and obj.parent() is not None:
            hit = self._hit(obj, event.position().toPoint())
            if t == QEvent.MouseButtonPress:
                self._pressed = (*hit, self._state(hit[1], hit[2])) if hit else None
            elif t == QEvent.MouseButtonRelease and hit and self._pressed and self._pressed[1] is hit[1]:
                view, item, col, before = self._pressed
                self._pressed = None
                QTimer.singleShot(0, lambda: self._flip(item, col, before))
            elif t == QEvent.MouseButtonDblClick and hit and self._flipped is hit[1]:
                item, col = hit[1], hit[2]
                self._flipped = None
                QTimer.singleShot(0, lambda: self._flip(item, col, None, undo=True))
        return False

    def _flip(self, item, col, before, undo: bool = False):
        try:
            now = self._state(item, col)
        except RuntimeError:      # the row is gone
            return
        if undo or now == before:
            self._set(item, col, Qt.Unchecked if now == Qt.Checked else Qt.Checked)
            self._flipped = None if undo else item
        else:
            self._flipped = None
