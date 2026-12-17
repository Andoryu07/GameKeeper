"""The EXPENSES page: what the games you didn't buy would have cost."""
from __future__ import annotations

import datetime as dt

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QPushButton, QSizePolicy, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from ..expenses import Expenses
from ..prices import CURRENCIES, money
from ..storage import Library
from . import style
from .fx import count_up
from .library_view import icon_pixmap

ROLE = Qt.UserRole + 1


class _Item(QTreeWidgetItem):
    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(col, ROLE), other.data(col, ROLE)
        if a is not None and b is not None:
            return a < b
        return self.text(col).lower() < other.text(col).lower()


class ChooseDialog(QDialog):
    """Pick the collections and individual games that count toward expenses."""

    def __init__(self, library: Library, expenses: Expenses, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose what counts")
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        hint = QLabel("Every game in a ticked collection counts, including games you add to it later. "
                      "You can also tick individual games.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {style.MUTED};")
        lay.addWidget(hint)
        cols = QHBoxLayout()

        left = QVBoxLayout()
        left.addWidget(QLabel("COLLECTIONS"))
        self.colls = QListWidget()
        for c in library.categories:
            n = sum(1 for g in library.games if c in g.categories)
            it = QListWidgetItem(f"{c}  ({n})")
            it.setData(Qt.UserRole, c)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if c in expenses.collections else Qt.Unchecked)
            self.colls.addItem(it)
        if not library.categories:
            it = QListWidgetItem("No collections yet")
            it.setFlags(Qt.NoItemFlags)
            self.colls.addItem(it)
        left.addWidget(self.colls, 1)
        cols.addLayout(left, 2)

        right = QVBoxLayout()
        rt = QHBoxLayout()
        rt.addWidget(QLabel("GAMES"))
        rt.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        rt.addWidget(self.search)
        right.addLayout(rt)
        self.games = QListWidget()
        self.games.setIconSize(icon_pixmap(library.games[0], 20).size() if library.games else self.games.iconSize())
        for g in sorted(library.games, key=lambda g: g.name.lower()):
            it = QListWidgetItem(QIcon(icon_pixmap(g, 20)), g.name)
            it.setData(Qt.UserRole, g.id)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if g.id in expenses.game_ids else Qt.Unchecked)
            self.games.addItem(it)
        right.addWidget(self.games, 1)
        cols.addLayout(right, 3)
        lay.addLayout(cols, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setObjectName("Primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _filter(self, text: str):
        q = text.strip().lower()
        for i in range(self.games.count()):
            it = self.games.item(i)
            it.setHidden(bool(q) and q not in it.text().lower())

    def chosen(self) -> tuple[list[str], list[str]]:
        colls = [self.colls.item(i).data(Qt.UserRole) for i in range(self.colls.count())
                 if self.colls.item(i).flags() & Qt.ItemIsUserCheckable and self.colls.item(i).checkState() == Qt.Checked]
        games = [self.games.item(i).data(Qt.UserRole) for i in range(self.games.count())
                 if self.games.item(i).checkState() == Qt.Checked]
        return colls, games


class ExpensesPage(QWidget):
    choose_requested = Signal()
    fetch_requested = Signal(list)          # game ids to (re)price; empty = all missing
    changed = Signal()                       # selection/prices edited here; save & refresh

    def __init__(self, parent=None):
        super().__init__(parent)
        self.expenses = Expenses()
        self.library: Library | None = None
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 18, 16, 16)
        v.setSpacing(12)

        head = QWidget()
        head.setObjectName("Card")
        head.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        h = QHBoxLayout(head)
        h.setContentsMargins(22, 16, 22, 16)
        info = QVBoxLayout()
        info.setSpacing(4)
        cap = QLabel("SAVED BY NOT BUYING")
        cap.setObjectName("CardTitle")
        self.total = QLabel()
        self.total.setStyleSheet(f"color: {style.TEXT_BRIGHT}; font-size: 34px; font-weight: 800;")
        self.sub = QLabel()
        self.sub.setStyleSheet(f"color: {style.MUTED};")
        self.sub.setWordWrap(True)
        info.addWidget(cap)
        info.addWidget(self.total)
        info.addWidget(self.sub)
        h.addLayout(info, 1)
        side = QVBoxLayout()
        side.setSpacing(8)
        seg_box = QWidget()
        seg_box.setObjectName("Segmented")
        sbl = QHBoxLayout(seg_box)
        sbl.setContentsMargins(1, 1, 1, 1)      # the chosen part fills its slot, edge to edge
        sbl.setSpacing(0)
        self.seg = QButtonGroup(self)
        for i, cur in enumerate(CURRENCIES):
            b = QPushButton(cur)
            b.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)   # fill the switch's height
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.seg.addButton(b, i)
            sbl.addWidget(b)
        self.seg.idClicked.connect(self._currency)
        side.addWidget(seg_box, 0, Qt.AlignRight)
        brow = QHBoxLayout()
        choose = QPushButton("Choose games...")
        choose.clicked.connect(self.choose_requested)
        self.fetch_btn = QPushButton("Get missing prices")
        self.fetch_btn.setObjectName("Primary")
        self.fetch_btn.clicked.connect(lambda: self.fetch_requested.emit([]))
        brow.addWidget(choose)
        brow.addWidget(self.fetch_btn)
        side.addLayout(brow)
        h.addLayout(side)
        v.addWidget(head)

        self.old_box = QWidget()
        ob = QHBoxLayout(self.old_box)
        ob.setContentsMargins(0, 0, 0, 0)
        self.old_label = QLabel()
        self.old_label.setWordWrap(True)
        self.old_label.setStyleSheet(f"color: {style.GOLD};")
        self.old_btn = QPushButton("Re-check with Steam prices only")
        self.old_btn.clicked.connect(lambda: self.fetch_requested.emit(self._old_ids))
        ob.addWidget(self.old_label, 1)
        ob.addWidget(self.old_btn)
        v.addWidget(self.old_box)
        self._old_ids: list[str] = []

        self.colls_label = QLabel()
        self.colls_label.setTextFormat(Qt.RichText)
        self.colls_label.setWordWrap(True)
        v.addWidget(self.colls_label)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Game", "Counted via", "Price", "Priced on", "Source"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSortingEnabled(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3, 4):
            self.tree.header().setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        v.addWidget(self.tree, 1)
        self.empty = QLabel("Nothing counted yet. Click “Choose games...” to pick games or whole collections.")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet(f"color: {style.MUTED}; font-size: 15px;")
        v.addWidget(self.empty, 1)

    # ------------------------------------------------------------------ #
    def _currency(self, i: int):
        self.expenses.currency = CURRENCIES[i]
        self.expenses.save()
        self.refresh(self.library)

    def refresh(self, library: Library | None):
        if library is None:
            return
        self.library = library
        e = self.expenses
        cur = e.currency if e.currency in CURRENCIES else "EUR"
        self.seg.button(CURRENCIES.index(cur)).setChecked(True)
        games = e.counted(library)
        total, priced, unpriced = e.total(library, cur)
        # count up to the total; switching currency just swaps the number
        same_cur = getattr(self, "_shown_cur", cur) == cur
        count_up(self.total, total, lambda v, c=cur: money(v, c), start=None if same_cur else total)
        self._shown_cur = cur
        if games:
            self.sub.setText(f"{len(games)} game(s) counted at their key-shop historical low (Steam keys)"
                             + (f"  ·  {unpriced} without a price yet" if unpriced else ""))
        else:
            self.sub.setText("Choose the games or collections you didn't pay for.")
        counted_ids = {g.id for g in games}
        self._old_ids = [gid for gid in e.old_style() if gid in counted_ids]
        self.old_label.setText(f"{len(self._old_ids)} game(s) were priced from an official-store low, which may "
                               "come from Epic, GOG or other stores rather than Steam.")
        self.old_box.setVisible(bool(self._old_ids))
        self.fetch_btn.setVisible(unpriced > 0)
        self.fetch_btn.setText(f"Get {unpriced} missing price(s)")

        parts = []
        for c in e.collections:
            sub = sum(e.prices.get(g.id, {}).get(cur) or 0 for g in games if c in g.categories)
            parts.append(f"<b style='color:{style.TEXT}'>{c}</b> {money(sub, cur)}")
        self.colls_label.setText(f"<span style='color:{style.MUTED}'>By collection:&nbsp;&nbsp;</span>"
                                 + "&nbsp;&nbsp;·&nbsp;&nbsp;".join(parts) if parts else "")
        self.colls_label.setVisible(bool(parts))

        self.tree.setSortingEnabled(False)
        self.tree.clear()
        for g in games:
            p = e.prices.get(g.id, {})
            via = [c for c in g.categories if c in e.collections]
            if g.id in e.game_ids:
                via.append("picked")
            it = _Item()
            it.setIcon(0, QIcon(icon_pixmap(g, 20)))
            it.setText(0, g.name)
            it.setData(0, Qt.UserRole, g.id)
            it.setText(1, ", ".join(via))
            amount = p.get(cur)
            it.setText(2, money(amount, cur) if amount is not None else "no price")
            it.setData(2, ROLE, amount if amount is not None else -1.0)
            if amount is None:
                it.setForeground(2, QColor(style.MUTED))
            it.setText(3, dt.datetime.fromtimestamp(p["added"]).strftime("%d %b %Y") if p.get("added") else "-")
            it.setData(3, ROLE, p.get("added", 0))
            src = p.get("source", "")
            if not src:
                src = "add a price by hand (not on Steam)" if not g.appid else ""
            it.setText(4, src)
            self.tree.addTopLevelItem(it)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(2, Qt.DescendingOrder)
        self.tree.setVisible(bool(games))
        self.empty.setVisible(not games)

    def _menu(self, pos):
        it = self.tree.itemAt(pos)
        if not it or not self.library:
            return
        gid = it.data(0, Qt.UserRole)
        g = self.library.get(gid)
        if not g:
            return
        e = self.expenses
        m = QMenu(self)
        m.addAction("Set price by hand...", lambda: self._manual(g))
        a = m.addAction("Get the historical low again", lambda: self.fetch_requested.emit([gid]))
        a.setEnabled(bool(g.appid))
        a.setToolTip("Replaces the frozen price with today's historical low")
        m.addSeparator()
        if gid in e.game_ids:
            m.addAction("Stop counting this game", lambda: self._uncount(gid))
        else:
            dis = m.addAction("Counted through a collection")
            dis.setEnabled(False)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _manual(self, g):
        current = self.expenses.prices.get(g.id, {}).get("EUR", 0.0) or 0.0
        val, ok = QInputDialog.getDouble(self, "Set price by hand",
                                         f"What would {g.name} have cost (in EUR)?", current, 0, 100000, 2)
        if ok:
            self.expenses.set_manual(g, val)
            self.expenses.save()
            self.changed.emit()

    def _uncount(self, gid: str):
        self.expenses.game_ids = [x for x in self.expenses.game_ids if x != gid]
        self.expenses.save()
        self.changed.emit()
