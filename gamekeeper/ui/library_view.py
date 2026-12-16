"""The cover grid of games."""
from __future__ import annotations

import hashlib

from PySide6.QtCore import QEasingCurve, QRect, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import (
    QColor, QFont, QImageReader, QLinearGradient, QPainter, QPainterPath, QPixmap, QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import QListView, QStyledItemDelegate

from ..runner import format_playtime
from ..storage import Game
from . import style
from .rating import format_rating

ROLE_GAME = Qt.UserRole + 1
DEFAULT_COVER_W = 160

_cache: dict[str, QPixmap] = {}


def cover_pixmap(game: Game, w: int = DEFAULT_COVER_W, h: int | None = None) -> QPixmap:
    h = h or int(w * 1.5)
    path = game.cover_path
    try:
        stamp = path.stat().st_mtime if path.exists() else 0
    except OSError:
        stamp = 0
    key = f"{game.id}:{stamp}:{w}x{h}"
    if key in _cache:
        return _cache[key]
    pm = _load_scaled(str(path), w, h) if stamp else QPixmap()
    pm = _fit(pm, w, h) if not pm.isNull() else placeholder(game.name, w, h)
    _cache[key] = pm
    return pm


def icon_pixmap(game: Game, size: int = 24) -> QPixmap:
    """Small square icon: Steam's game icon, or a square crop of the cover."""
    path = game.icon_path
    try:
        stamp = path.stat().st_mtime if path.exists() else 0
    except OSError:
        stamp = 0
    key = f"icon:{game.id}:{stamp}:{size}"
    if key in _cache:
        return _cache[key]
    pm = QPixmap(str(path)) if stamp else QPixmap()
    if pm.isNull():
        cover = cover_pixmap(game, size * 2, size * 3)
        pm = cover.copy(0, 0, size * 2, size * 2)
    pm = pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    if pm.width() != size or pm.height() != size:      # not square: keep the middle
        pm = pm.copy((pm.width() - size) // 2, (pm.height() - size) // 2, size, size)
    _cache[key] = pm
    return pm


def _load_scaled(path: str, w: int, h: int) -> QPixmap:
    """Decode the image straight at (about) the size it's shown at. Much faster
    than loading the full image and shrinking it afterwards."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and size.width() > w * 2:
        size.scale(w * 2, h * 2, Qt.KeepAspectRatioByExpanding)   # 2x for sharp high-DPI screens
        reader.setScaledSize(size)
    img = reader.read()
    return QPixmap.fromImage(img) if not img.isNull() else QPixmap()


def _fit(pm: QPixmap, w: int, h: int) -> QPixmap:
    pm = pm.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x, y = (pm.width() - w) // 2, (pm.height() - h) // 2
    return pm.copy(x, y, w, h)


def placeholder(name: str, w: int, h: int) -> QPixmap:
    """Generated cover for games without artwork."""
    hue = 190 + int(hashlib.md5(name.encode()).hexdigest()[:4], 16) % 40   # stays in muted blues
    pm = QPixmap(w, h)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, QColor.fromHsl(hue, 45, 62))
    g.setColorAt(1, QColor.fromHsl(hue, 40, 24))
    p.fillRect(0, 0, w, h, g)
    p.setPen(QColor(255, 255, 255, 220))
    f = QFont()
    f.setPixelSize(max(14, w // 9))
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRect(10, 10, w - 20, h - 20), Qt.AlignCenter | Qt.TextWordWrap, name)
    p.end()
    return pm


class GameDelegate(QStyledItemDelegate):
    def __init__(self, view: "LibraryView"):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        return QSize(self.view.cover_w + 16, self.view.cover_h + 62)

    def paint(self, p: QPainter, option, index):
        game: Game = index.data(ROLE_GAME)
        if game is None:
            return
        COVER_W, COVER_H = self.view.cover_w, self.view.cover_h
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = option.rect
        x = r.x() + (r.width() - COVER_W) // 2
        cover = QRect(x, r.y() + 6, COVER_W, COVER_H)
        lift = self.view.hover_level(index.row())          # 0..1, animated
        hovered = lift > 0.5
        running = game.id in self.view.running
        missing = getattr(game, "missing", False)
        cover.translate(0, -round(4 * lift))               # covers rise a little on hover

        # soft shadow under every cover
        p.setPen(Qt.NoPen)
        for i, a in ((5, 22), (2, 45)):
            p.setBrush(QColor(0, 0, 0, a))
            p.drawRoundedRect(cover.adjusted(-i, -i + 4, i, i + 4), 4 + i, 4 + i)
        if lift > 0.01:   # glow like Steam's hovered capsules, growing with the hover
            for i, a in ((8, 16), (4, 34), (2, 50)):
                p.setBrush(QColor(102, 192, 244, int(a * lift)))
                p.drawRoundedRect(cover.adjusted(-i, -i, i, i), 4 + i, 4 + i)

        path = QPainterPath()
        path.addRoundedRect(cover, 3, 3)
        p.setClipPath(path)
        p.drawPixmap(cover, cover_pixmap(game, COVER_W, COVER_H))
        if missing:
            p.fillRect(cover, QColor(15, 18, 24, 170))
        if lift > 0.01:
            p.fillRect(cover, QColor(255, 255, 255, int(20 * lift)))

        # status strip along the top
        strip = None
        if running:
            strip = ("RUNNING", QColor(style.GREEN))
        elif missing:
            strip = (_missing_text(game), QColor(110, 30, 30, 235))
        if strip:
            band = QRect(cover.x(), cover.y(), COVER_W, 22)
            p.fillRect(band, strip[1])
            f = p.font()
            f.setPixelSize(10)
            f.setBold(True)
            f.setLetterSpacing(QFont.AbsoluteSpacing, 1)
            p.setFont(f)
            p.setPen(QColor("white"))
            p.drawText(band, Qt.AlignCenter, strip[0])

        # achievement progress along the bottom of the cover
        if game.achievements_total:
            frac = game.achievements_unlocked / game.achievements_total
            bar = QRect(cover.x(), cover.bottom() - 4, COVER_W, 5)
            p.fillRect(bar, QColor(0, 0, 0, 170))
            p.fillRect(QRect(bar.x(), bar.y(), int(COVER_W * frac), bar.height()),
                       QColor(style.GOLD if frac >= 1 else style.ACCENT_2))
        p.setClipping(False)

        if game.favorite:
            f = p.font()
            f.setPixelSize(15)
            p.setFont(f)
            top = cover.y() + (24 if strip else 4)
            p.setPen(QColor(0, 0, 0, 160))
            p.drawText(QRect(cover.x() + 7, top + 1, 22, 22), Qt.AlignCenter, "\u2605")
            p.setPen(QColor(style.GOLD))
            p.drawText(QRect(cover.x() + 6, top, 22, 22), Qt.AlignCenter, "\u2605")

        tag = platform_tag(game)
        if tag:      # which console / Android, top-right of the cover
            f = p.font()
            f.setPixelSize(10)
            f.setBold(True)
            f.setLetterSpacing(QFont.AbsoluteSpacing, 0.5)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(tag) + 12
            box = QRect(cover.right() - tw - 5, cover.y() + (27 if strip else 5), tw, 17)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(10, 14, 20, 200))
            p.drawRoundedRect(box, 3, 3)
            p.setPen(QColor(style.TEXT_BRIGHT))
            p.drawText(box, Qt.AlignCenter, tag)

        # title + details line
        f = p.font()
        f.setPixelSize(13)
        f.setBold(False)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 0)
        p.setFont(f)
        p.setPen(QColor(style.TEXT_BRIGHT if hovered else style.TEXT))
        title_r = QRect(cover.x(), cover.bottom() + 8, COVER_W, 18)
        p.drawText(title_r, Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(game.name, Qt.ElideRight, COVER_W))
        f.setPixelSize(11)
        p.setFont(f)
        line = QRect(cover.x(), title_r.bottom() + 2, COVER_W, 16)
        p.setPen(QColor(style.MUTED))
        p.drawText(line, Qt.AlignLeft | Qt.AlignVCenter, format_playtime(game.total_playtime))
        if game.rating:
            p.setPen(QColor(style.GOLD))
            p.drawText(line, Qt.AlignRight | Qt.AlignVCenter, f"\u2605 {format_rating(game.rating)}/10")
        p.restore()


def platform_tag(game: Game) -> str:
    if game.ps_kind:
        return game.ps_kind.upper()
    if game.platform == "android":
        return "ANDROID"
    if game.platform == "retro":
        from ..platforms import SYSTEMS
        s = SYSTEMS.get(game.system)
        return (s.short if s else game.system).upper()
    return ""


def _missing_text(game: Game) -> str:
    if game.platform == "retro":
        import os
        return "NO EMULATOR" if game.rom_path and os.path.exists(game.rom_path) else "ROM NOT FOUND"
    if game.platform == "android":
        return "NO EMULATOR"
    return "FILES NOT FOUND"


class LibraryView(QListView):
    open_game = Signal(str)
    context_requested = Signal(str, object)   # game id, global pos

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Grid")
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(10)
        self.setMouseTracking(True)
        self.setSelectionMode(QListView.SingleSelection)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.cover_w, self.cover_h = DEFAULT_COVER_W, int(DEFAULT_COVER_W * 1.5)
        self.running: set[str] = set()
        self._levels: dict[int, float] = {}
        self._anims: dict[int, QVariantAnimation] = {}
        self._hover_row = -1
        self.model_ = QStandardItemModel(self)
        self.setModel(self.model_)
        self.setItemDelegate(GameDelegate(self))
        self.doubleClicked.connect(lambda idx: self.open_game.emit(idx.data(ROLE_GAME).id))
        self.clicked.connect(lambda idx: self.open_game.emit(idx.data(ROLE_GAME).id))
        self.setCursor(Qt.PointingHandCursor)
        self.customContextMenuRequested.connect(self._ctx)

    # -- hover animation ----------------------------------------------------
    def hover_level(self, row: int) -> float:
        return self._levels.get(row, 0.0)

    def _hover_to(self, row: int, target: float):
        anim = self._anims.get(row)
        if anim is None:
            anim = QVariantAnimation(self, duration=200, easingCurve=QEasingCurve.OutCubic)
            anim.valueChanged.connect(lambda v, r=row: self._hover_step(r, float(v)))
            self._anims[row] = anim
        anim.stop()
        anim.setStartValue(self._levels.get(row, 0.0))
        anim.setEndValue(target)
        anim.start()

    def _hover_step(self, row: int, v: float):
        self._levels[row] = v
        idx = self.model_.index(row, 0)
        if idx.isValid():
            self.viewport().update(self.visualRect(idx).adjusted(-12, -12, 12, 12))

    def mouseMoveEvent(self, e):
        idx = self.indexAt(e.position().toPoint())
        row = idx.row() if idx.isValid() else -1
        if row != self._hover_row:
            if self._hover_row >= 0:
                self._hover_to(self._hover_row, 0.0)
            if row >= 0:
                self._hover_to(row, 1.0)
            self._hover_row = row
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        if self._hover_row >= 0:
            self._hover_to(self._hover_row, 0.0)
        self._hover_row = -1
        super().leaveEvent(e)

    def set_cover_size(self, w: int):
        self.cover_w, self.cover_h = w, int(w * 1.5)
        self.setGridSize(QSize())
        self.scheduleDelayedItemsLayout()
        self.viewport().update()

    def set_games(self, games: list[Game]):
        for anim in self._anims.values():
            anim.stop()
        self._levels.clear()
        self._hover_row = -1
        self.model_.clear()
        for g in games:
            it = QStandardItem()
            it.setData(g, ROLE_GAME)
            it.setEditable(False)
            self.model_.appendRow(it)

    def _ctx(self, pos):
        idx = self.indexAt(pos)
        if idx.isValid():
            self.context_requested.emit(idx.data(ROLE_GAME).id, self.viewport().mapToGlobal(pos))
