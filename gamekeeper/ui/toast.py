"""The "Achievement unlocked" popup shown over the game."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import sounds
from . import style

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
except ImportError:  # multimedia module missing on some installs
    QMediaPlayer = None

WIDTH, HEIGHT = 340, 84       # like Steam's: flush in the bottom-right corner, stacked without gaps


class _Toast(QWidget):
    done = Signal(object)

    def __init__(self, title: str, subtitle: str, icon: QPixmap | None, seconds: int,
                 label: str = "ACHIEVEMENT UNLOCKED"):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setFixedSize(WIDTH, HEIGHT)

        card = QWidget(self)
        card.setObjectName("ToastCard")
        card.setGeometry(0, 0, WIDTH, HEIGHT)
        card.setStyleSheet(f"""
            #ToastCard {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2a3f5a, stop:1 {style.BG_DEEP});
                          border: 1px solid #3d5a78; }}
            QLabel {{ background: transparent; }}
        """)

        lay = QHBoxLayout(card)
        lay.setContentsMargins(1, 1, 14, 1)       # the icon fills the whole left side, edge to edge
        lay.setSpacing(14)
        side = HEIGHT - 2
        ic = QLabel()
        ic.setFixedSize(side, side)
        ic.setPixmap(_square(icon, side) if icon and not icon.isNull() else _trophy(side))
        lay.addWidget(ic)
        text = QVBoxLayout()
        text.setSpacing(2)
        head = QLabel(label)
        head.setStyleSheet(f"color: {style.GOLD}; font-size: 10px; font-weight: 700; letter-spacing: 1px;")
        name = QLabel(title)
        name.setStyleSheet(f"color: {style.TEXT_BRIGHT}; font-size: 14px; font-weight: 600;")
        sub = QLabel(subtitle)
        sub.setStyleSheet(f"color: {style.MUTED}; font-size: 11px;")
        for w in (name, sub):
            w.setWordWrap(False)
            w.setText(w.fontMetrics().elidedText(w.text(), Qt.ElideRight, WIDTH - 110))
        text.addStretch()
        text.addWidget(head)
        text.addWidget(name)
        text.addWidget(sub)
        text.addStretch()
        lay.addLayout(text, 1)

        self._anim = None
        self._seconds = seconds
        self._closing = False

    def slide_in(self, target: QRect, screen: QRect):
        """Rise from below the bottom edge of the screen into place."""
        start = QRect(target.x(), screen.bottom() + 8, target.width(), target.height())
        self.setGeometry(start)
        self.show()
        self._animate(target, 380)
        QTimer.singleShot(self._seconds * 1000, self.fade_out)

    def move_to(self, target: QRect):
        """Slide to a new slot (when a popup below it goes away)."""
        if not self._closing:
            self._animate(target, 240)

    def _animate(self, target: QRect, ms: int):
        self._anim = QPropertyAnimation(self, b"geometry", self)
        self._anim.setDuration(ms)
        self._anim.setStartValue(self.geometry())
        self._anim.setEndValue(target)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.start()

    def fade_out(self):
        if self._closing:
            return
        self._closing = True
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(350)
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        self._fade.finished.connect(self._finish)
        self._fade.start()

    def _finish(self):
        self.done.emit(self)
        self.close()

    def mousePressEvent(self, e):   # click to dismiss
        self.fade_out()


def _square(pm: QPixmap, size: int) -> QPixmap:
    """The icon scaled to fill the square (cropped to its middle if it isn't square)."""
    pm = pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    return pm.copy((pm.width() - size) // 2, (pm.height() - size) // 2, size, size)


def _trophy(size: int) -> QPixmap:
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    p.fillRect(out.rect(), QColor(style.PANEL))
    p.setPen(QColor(style.GOLD))
    f = p.font()
    f.setPixelSize(int(size * 0.55))
    p.setFont(f)
    p.drawText(out.rect(), Qt.AlignCenter, "\U0001F3C6")
    p.end()
    return out


class ToastManager:
    """Steam-style popups in the bottom-right corner.

    Each popup rises from the bottom edge of the screen. At most MAX_VISIBLE
    are shown at once, each new one stacked above the previous; the rest
    wait their turn. When one goes away, the ones above slide down.
    """

    MAX_VISIBLE = 3

    def __init__(self):
        self.active: list[_Toast] = []           # index 0 = lowest slot
        self.pending: list[tuple] = []
        self.sound = None
        self.enabled_sound = True
        self.sound_style = "trophy"
        self.volume = 70
        self._loaded = None
        self.seconds = 6

    def _play(self):
        """Play the unlock sound (a built-in one, or your own mp3 / m4a / wav)."""
        if not (self.enabled_sound and QMediaPlayer) or self.sound is False:
            return
        try:
            path = sounds.file_for(self.sound_style)
            if self.sound is None:
                self.sound = QMediaPlayer()
                self._out = QAudioOutput()
                self.sound.setAudioOutput(self._out)
            self._out.setVolume(max(0, min(100, self.volume)) / 100)
            if self._loaded != path:
                self.sound.setSource(QUrl.fromLocalFile(str(path)))
                self._loaded = path
            self.sound.stop()
            self.sound.setPosition(0)
            self.sound.play()
        except Exception:  # noqa: BLE001 - sound is optional
            self.sound = False

    @staticmethod
    def _screens() -> tuple[QRect, QRect]:
        scr = QGuiApplication.primaryScreen()
        return scr.availableGeometry(), scr.geometry()

    def _slot(self, i: int) -> QRect:
        """Slot i counted from the bottom: right in the corner above the taskbar, no gaps."""
        avail, _ = self._screens()
        y = avail.y() + avail.height() - (i + 1) * HEIGHT
        return QRect(avail.x() + avail.width() - WIDTH, y, WIDTH, HEIGHT)

    def show(self, title: str, subtitle: str = "", icon_path: Path | None = None,
             label: str = "ACHIEVEMENT UNLOCKED"):
        self.pending.append((title, subtitle, icon_path, label))
        self._pump()

    def _pump(self):
        while len(self.active) < self.MAX_VISIBLE and self.pending:
            title, subtitle, icon_path, label = self.pending.pop(0)
            icon = QPixmap(str(icon_path)) if icon_path else None
            t = _Toast(title, subtitle, icon, self.seconds, label)
            t.done.connect(self._on_done)
            self.active.append(t)
            t.slide_in(self._slot(len(self.active) - 1), self._screens()[1])
            self._play()

    def _on_done(self, toast: _Toast):
        if toast in self.active:
            self.active.remove(toast)
        for i, t in enumerate(self.active):
            t.move_to(self._slot(i))
        QTimer.singleShot(250, self._pump)
