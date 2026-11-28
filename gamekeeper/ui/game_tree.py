"""The sidebar's game list, grouped by collection like Steam's library.

Groups are FAVORITES, each collection, then UNCATEGORIZED. Each header has
a +/- to expand or collapse it; clicking the header's name shows that group
in the main grid. A game in several collections appears under each.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem

from ..storage import Game
from . import style
from .library_view import icon_pixmap

ROLE_KIND = Qt.UserRole + 10      # "group" or "game"
ROLE_KEY = Qt.UserRole + 11       # group key or game id
ROLE_COUNT = Qt.UserRole + 12
ROLE_GAME = Qt.UserRole + 13
ROW_H = 32
TOGGLE_W = 30


class _Delegate(QStyledItemDelegate):
    def __init__(self, tree: "GameTree"):
        super().__init__(tree)
        self.tree = tree

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), ROW_H)

    def paint(self, p: QPainter, option, index):
        kind = index.data(ROLE_KIND)
        r = option.rect
        hovered = option.state & QStyle.State_MouseOver
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if kind == "group":
            key = index.data(ROLE_KEY)
            active = key == self.tree.active_group
            if hovered:
                p.fillRect(r, QColor(style.PANEL))
            # +/- box
            expanded = self.tree.isExpanded(index)
            box = QRect(r.x() + 10, r.y() + (r.height() - 14) // 2, 14, 14)
            p.setPen(QPen(QColor(style.MUTED), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(box)
            p.drawLine(box.left() + 3, box.center().y(), box.right() - 3, box.center().y())
            if not expanded:
                p.drawLine(box.center().x(), box.top() + 3, box.center().x(), box.bottom() - 3)
            f = QFont(p.font())
            f.setPixelSize(11)
            f.setBold(True)
            f.setLetterSpacing(QFont.AbsoluteSpacing, 1)
            p.setFont(f)
            p.setPen(QColor(style.ACCENT if active else (style.TEXT_BRIGHT if hovered else style.MUTED)))
            text_r = QRect(r.x() + TOGGLE_W + 2, r.y(), r.width() - TOGGLE_W - 46, r.height())
            label = index.data(Qt.DisplayRole).upper()
            p.drawText(text_r, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(label, Qt.ElideRight, text_r.width()))
            p.setPen(QColor(style.MUTED))
            p.drawText(QRect(r.right() - 44, r.y(), 32, r.height()), Qt.AlignRight | Qt.AlignVCenter,
                       f"({index.data(ROLE_COUNT)})")
        else:
            game: Game = index.data(ROLE_GAME)
            selected = option.state & QStyle.State_Selected
            if selected:
                p.fillRect(r, QColor(style.ACCENT_2))
            elif hovered:
                p.fillRect(r, QColor(style.PANEL))
            x = r.x() + TOGGLE_W
            p.drawPixmap(x, r.y() + (r.height() - 22) // 2, icon_pixmap(game, 22))
            running = game.id in self.tree.running
            missing = getattr(game, "missing", False)
            color = "white" if selected else (style.GREEN if running else (style.MUTED if missing else style.TEXT))
            f = QFont(p.font())
            f.setPixelSize(13)
            p.setFont(f)
            p.setPen(QColor(color))
            name = game.name + ("  -  Running" if running else "")
            tr = QRect(x + 30, r.y(), r.right() - x - 38, r.height())
            p.drawText(tr, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(name, Qt.ElideRight, tr.width()))
        p.restore()


class GameTree(QTreeWidget):
    open_game = Signal(str)                  # game id
    show_group = Signal(str)                 # group key (filter the grid)
    game_menu = Signal(str, object)          # game id, global pos
    group_menu = Signal(str, object)         # group key, global pos
    collapsed_changed = Signal(list)         # keys of collapsed groups

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("GameTree")
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setUniformRowHeights(True)
        self.setMouseTracking(True)
        self.setExpandsOnDoubleClick(False)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.NoFocus)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context)
        self.setItemDelegate(_Delegate(self))
        self.setStyleSheet("QTreeWidget#GameTree { background: transparent; border: none; }"
                           "QTreeWidget#GameTree::item { padding: 0; }")
        self.running: set[str] = set()
        self.active_group = ""
        self.collapsed: set[str] = set()

    # ------------------------------------------------------------------ #
    def populate(self, groups: list[tuple[str, str, list[Game]]], query: str = "",
                 current_game: str | None = None):
        """groups: [(key, label, games)]. While searching, groups without a match are hidden."""
        q = query.strip().lower()
        scroll = self.verticalScrollBar().value()
        self.blockSignals(True)
        self.clear()
        for key, label, games in groups:
            shown = [g for g in games if not q or q in g.name.lower()]
            if q and not shown:
                continue
            head = QTreeWidgetItem([label])
            head.setData(0, ROLE_KIND, "group")
            head.setData(0, ROLE_KEY, key)
            head.setData(0, ROLE_COUNT, len(shown))
            head.setFlags(Qt.ItemIsEnabled)
            self.addTopLevelItem(head)
            for g in sorted(shown, key=lambda g: g.name.lower()):
                it = QTreeWidgetItem([g.name])
                it.setData(0, ROLE_KIND, "game")
                it.setData(0, ROLE_KEY, g.id)
                it.setData(0, ROLE_GAME, g)
                if getattr(g, "missing", False):
                    it.setToolTip(0, "Game files not found")
                head.addChild(it)
                if g.id == current_game:
                    it.setSelected(True)
            # searching opens every group with a match
            head.setExpanded(bool(q) or key not in self.collapsed)
        self.blockSignals(False)
        self.verticalScrollBar().setValue(scroll)

    def select_game(self, game_id: str | None):
        self.clearSelection()
        if not game_id:
            return
        for i in range(self.topLevelItemCount()):
            head = self.topLevelItem(i)
            for j in range(head.childCount()):
                it = head.child(j)
                if it.data(0, ROLE_KEY) == game_id:
                    it.setSelected(True)
                    return

    def _toggle(self, item: QTreeWidgetItem):
        item.setExpanded(not item.isExpanded())
        key = item.data(0, ROLE_KEY)
        if item.isExpanded():
            self.collapsed.discard(key)
        else:
            self.collapsed.add(key)
        self.collapsed_changed.emit(sorted(self.collapsed))
        self.viewport().update()

    def mousePressEvent(self, e):
        item = self.itemAt(e.position().toPoint())
        if item is None or e.button() != Qt.LeftButton:
            return super().mousePressEvent(e)
        if item.data(0, ROLE_KIND) == "group":
            if e.position().x() < TOGGLE_W:
                self._toggle(item)
            else:
                self.show_group.emit(item.data(0, ROLE_KEY))
            return
        super().mousePressEvent(e)
        self.open_game.emit(item.data(0, ROLE_KEY))

    def mouseDoubleClickEvent(self, e):
        item = self.itemAt(e.position().toPoint())
        if item is not None and item.data(0, ROLE_KIND) == "group":
            self._toggle(item)
            return
        super().mouseDoubleClickEvent(e)

    def _context(self, pos):
        item = self.itemAt(pos)
        if item is None:
            return
        gpos = self.viewport().mapToGlobal(pos)
        if item.data(0, ROLE_KIND) == "group":
            self.group_menu.emit(item.data(0, ROLE_KEY), gpos)
        else:
            self.game_menu.emit(item.data(0, ROLE_KEY), gpos)
