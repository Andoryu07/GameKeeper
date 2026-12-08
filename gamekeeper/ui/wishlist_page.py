"""The WISHLIST page."""
from __future__ import annotations

import datetime as dt
import webbrowser

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListView, QMenu, QPushButton,
    QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from ..prices import CURRENCIES, money
from ..wishlist import WishItem, Wishlist
from . import style
from .dialogs import SteamLinker

ROLE = Qt.UserRole + 1
ROW_H = 64
SORTS = ["Newest first", "Oldest first", "Name A - Z", "Price: low to high", "Price: high to low", "Biggest discount"]


class _Delegate(QStyledItemDelegate):
    def __init__(self, page: "WishlistPage"):
        super().__init__(page)
        self.page = page
        self._icons: dict[int, QPixmap] = {}

    def icon(self, item: WishItem) -> QPixmap | None:
        if item.appid not in self._icons:
            pm = QPixmap(str(item.icon_path)) if item.icon_path.exists() else QPixmap()
            self._icons[item.appid] = pm.scaled(40, 40, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation) \
                if not pm.isNull() else pm
        return self._icons[item.appid]

    def forget(self, appid: int):
        self._icons.pop(appid, None)

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), ROW_H)

    def paint(self, p: QPainter, option, index):
        item: WishItem = index.data(ROLE)
        if item is None:
            return
        cur = self.page.currency
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = option.rect.adjusted(0, 2, -6, -2)
        hovered = option.state & QStyle.State_MouseOver
        p.fillRect(r, QColor(style.PANEL_2 if hovered else style.PANEL))
        ir = QRect(r.x() + 12, r.y() + (r.height() - 40) // 2, 40, 40)
        pm = self.icon(item)
        if pm and not pm.isNull():
            p.drawPixmap(ir, pm)
        else:
            p.fillRect(ir, QColor(style.BG_DEEP))

        # price column
        pr = QRect(r.right() - 230, r.y(), 216, r.height())
        f = QFont(p.font())
        if item.free:
            f.setPixelSize(14)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(style.TEXT))
            p.drawText(pr, Qt.AlignRight | Qt.AlignVCenter, "Free to play")
        elif item.regular.get(cur) is None:
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(QColor(style.MUTED))
            p.drawText(pr, Qt.AlignRight | Qt.AlignVCenter, "No price yet" if item.priced_at else "Getting price...")
        else:
            regular = money(item.regular.get(cur), cur)
            if item.discount:
                f.setPixelSize(15)
                f.setBold(True)
                p.setFont(f)
                p.setPen(QColor(style.TEXT_BRIGHT))
                p.drawText(QRect(pr.x(), r.y() + 9, pr.width(), 22), Qt.AlignRight | Qt.AlignVCenter, regular)
                f.setPixelSize(11)
                f.setBold(False)
                p.setFont(f)
                p.setPen(QColor("#a4d007"))
                p.drawText(QRect(pr.x(), r.y() + 33, pr.width(), 18), Qt.AlignRight | Qt.AlignVCenter,
                           f"on sale now: -{item.discount}%  {money(item.current.get(cur), cur)}")
            else:
                f.setPixelSize(15)
                f.setBold(True)
                p.setFont(f)
                p.setPen(QColor(style.TEXT_BRIGHT))
                p.drawText(pr, Qt.AlignRight | Qt.AlignVCenter, regular)

        # name + date
        tx = ir.right() + 14
        tw = pr.x() - tx - 10
        f = QFont(p.font())
        f.setPixelSize(15)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(style.TEXT_BRIGHT))
        p.drawText(QRect(tx, r.y() + 10, tw, 22), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(item.name, Qt.ElideRight, tw))
        f.setPixelSize(12)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(style.MUTED))
        added = dt.datetime.fromtimestamp(item.added).strftime("%d %b %Y")
        p.drawText(QRect(tx, r.y() + 34, tw, 18), Qt.AlignLeft | Qt.AlignVCenter, f"Added {added}")
        p.restore()


class AddWishDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add to wishlist")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Search Steam for the game you'd like:"))
        self.linker = SteamLinker()
        self.linker.results.item(0).setHidden(True)        # no "Not a Steam game" here
        lay.addWidget(self.linker, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Add to wishlist")
        buttons.button(QDialogButtonBox.Ok).setObjectName("Primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.linker.query.setFocus()


class WishlistPage(QWidget):
    add_requested = Signal()
    refresh_requested = Signal(list)          # app ids to re-price
    to_library = Signal(int)                  # app id
    removed = Signal(int)
    currency_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.wishlist = Wishlist()
        self.currency = "EUR"
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 18, 16, 0)
        v.setSpacing(12)

        top = QHBoxLayout()
        self.heading = QLabel("WISHLIST")
        self.heading.setStyleSheet(f"font-size: 14px; font-weight: 700; letter-spacing: 1px; color: {style.TEXT_BRIGHT};")
        top.addWidget(self.heading)
        top.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search wishlist...")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(220)
        self.search.textChanged.connect(self.refresh)
        self.sort = QComboBox()
        self.sort.addItems(SORTS)
        self.sort.currentIndexChanged.connect(self.refresh)
        self.cur = QComboBox()
        self.cur.addItems(CURRENCIES)
        self.cur.currentTextChanged.connect(self._currency)
        refresh = QPushButton("Refresh prices")
        refresh.setToolTip("Get current Steam prices for every game on the wishlist")
        refresh.clicked.connect(lambda: self.refresh_requested.emit([i.appid for i in self.wishlist.items]))
        add = QPushButton("+  ADD TO WISHLIST")
        add.setObjectName("Primary")
        add.setCursor(Qt.PointingHandCursor)
        add.clicked.connect(self.add_requested)
        for w in (self.search, self.sort, self.cur, refresh, add):
            top.addWidget(w)
        v.addLayout(top)
        line = QWidget()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {style.BORDER};")
        v.addWidget(line)
        self.summary = QLabel()
        self.summary.setStyleSheet(f"color: {style.MUTED};")
        v.addWidget(self.summary)

        self.list = QListView()
        self.list.setObjectName("AchList")
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.list.setSelectionMode(QListView.NoSelection)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.doubleClicked.connect(lambda idx: webbrowser.open(idx.data(ROLE).store_url))
        self.model = QStandardItemModel(self)
        self.list.setModel(self.model)
        self.delegate = _Delegate(self)
        self.list.setItemDelegate(self.delegate)
        v.addWidget(self.list, 1)
        self.empty = QLabel("Your wishlist is empty.\nClick “+ ADD TO WISHLIST” and search for a game.")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet(f"color: {style.MUTED}; font-size: 15px;")
        v.addWidget(self.empty, 1)

    def set_currency(self, cur: str):
        self.cur.blockSignals(True)
        self.cur.setCurrentText(cur)
        self.cur.blockSignals(False)
        self.currency = cur

    def _currency(self, cur: str):
        self.currency = cur
        self.currency_changed.emit(cur)
        self.refresh()

    def reload(self):
        self.wishlist = Wishlist()
        self.refresh()

    def refresh(self, *_):
        q = self.search.text().strip().lower()
        items = [i for i in self.wishlist.items if not q or q in i.name.lower()]
        cur = self.currency
        big = 10 ** 9
        key = {
            "Newest first": lambda i: -i.added,
            "Oldest first": lambda i: i.added,
            "Name A - Z": lambda i: i.name.lower(),
            "Price: low to high": lambda i: i.regular.get(cur) if i.regular.get(cur) is not None else big,
            "Price: high to low": lambda i: -(i.regular.get(cur) or 0),
            "Biggest discount": lambda i: (-i.discount, i.name.lower()),
        }[self.sort.currentText()]
        items.sort(key=key)
        self.model.clear()
        for i in items:
            it = QStandardItem()
            it.setData(i, ROLE)
            it.setEditable(False)
            self.model.appendRow(it)
        total = sum(i.regular.get(cur) or 0 for i in self.wishlist.items if not i.free)
        n = len(self.wishlist.items)
        self.heading.setText(f"WISHLIST ({n})")
        on_sale = sum(1 for i in self.wishlist.items if i.discount)
        self.summary.setText(f"{n} game(s)  ·  regular price total {money(total, cur)}"
                             + (f"  ·  {on_sale} on sale now" if on_sale else "") if n else "")
        self.list.setVisible(bool(items))
        self.empty.setVisible(not items)
        if n and not items:
            self.empty.setText(f"Nothing on your wishlist matches “{q}”.")
            self.empty.show()
        elif not n:
            self.empty.setText("Your wishlist is empty.\nClick “+ ADD TO WISHLIST” and search for a game.")

    def _menu(self, pos):
        idx = self.list.indexAt(pos)
        if not idx.isValid():
            return
        item: WishItem = idx.data(ROLE)
        m = QMenu(self)
        m.addAction("Open in Steam store", lambda: webbrowser.open(item.store_url))
        m.addAction("Refresh price", lambda: self.refresh_requested.emit([item.appid]))
        m.addSeparator()
        m.addAction("Move to library (got it!)", lambda: self.to_library.emit(item.appid))
        m.addAction("Remove from wishlist", lambda: self.removed.emit(item.appid))
        m.exec(self.list.viewport().mapToGlobal(pos))
