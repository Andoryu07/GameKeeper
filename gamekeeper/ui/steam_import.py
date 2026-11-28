"""Choosing which games to import from your Steam library."""
from __future__ import annotations

import datetime as dt

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from .. import steam
from ..runner import format_playtime
from ..storage import Library, Settings
from . import style
from .workers import run_async

ROLE = Qt.UserRole + 1


class _Item(QTreeWidgetItem):
    """Sorts the hours and date columns by their real values, not their text."""

    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(col, ROLE), other.data(col, ROLE)
        if a is not None and b is not None:
            return a < b
        return self.text(col).lower() < other.text(col).lower()


class SteamImportDialog(QDialog):
    def __init__(self, library: Library, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import from Steam")
        self.resize(820, 680)
        self.library = library
        self.settings = settings
        self.owned: list[dict] = []
        self.chosen: list[dict] = []
        in_lib = {g.appid: g for g in library.games if g.appid}
        self.in_library = in_lib

        lay = QVBoxLayout(self)
        self.status = QLabel("Loading your Steam library...")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter games...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        bar.addWidget(self.search, 1)
        for label, how in (("All", "all"), ("None", "none"), ("Played", "played"), ("1+ hours", "hour"),
                           ("Not in library", "new")):
            b = QPushButton(label)
            b.setToolTip({"all": "Select every game shown", "none": "Clear the selection",
                          "played": "Select games you've played at all",
                          "hour": "Select games with at least an hour played",
                          "new": "Select games that aren't in GameKeeper yet"}[how])
            b.clicked.connect(lambda _=False, h=how: self._select(h))
            bar.addWidget(b)
        lay.addLayout(bar)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Game", "Played", "Last played", "In GameKeeper"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSortingEnabled(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3):
            self.tree.header().setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.tree.itemChanged.connect(lambda *_: self._update_count())
        lay.addWidget(self.tree, 1)

        opts = QHBoxLayout()
        self.opt_ach = QCheckBox("Import unlocked achievements")
        self.opt_time = QCheckBox("Import playtime")
        self.opt_art = QCheckBox("Download artwork and achievement lists")
        self.opt_rev = QCheckBox("Import my reviews (text)")
        self.opt_rev.setToolTip("Copies the text of your Steam reviews. Games that already have a review "
                                "in GameKeeper are left alone. Ratings stay yours to set.")
        for c in (self.opt_ach, self.opt_time, self.opt_art, self.opt_rev):
            c.setChecked(True)
            opts.addWidget(c)
        self.opt_art.setToolTip("Needed for achievements. Can take a while for many games.")
        self.opt_art.toggled.connect(lambda on: self.opt_ach.setEnabled(on))
        opts.addStretch()
        lay.addLayout(opts)

        crow = QHBoxLayout()
        crow.addWidget(QLabel("Add new games to collection:"))
        self.collection = QComboBox()
        self.collection.addItem("(none)", "")
        for c in library.categories:
            self.collection.addItem(c, c)
        if "Steam" not in library.categories:
            self.collection.addItem("Steam (new collection)", "Steam")
        crow.addWidget(self.collection)
        crow.addStretch()
        lay.addLayout(crow)

        hint = QLabel("New games are added without game files (shown as Files not found); add the files "
                      "later with Locate game. Games already in GameKeeper get their achievements and "
                      "playtime updated instead of being added twice.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {style.MUTED}; font-size: 12px;")
        lay.addWidget(hint)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = self.buttons.button(QDialogButtonBox.Ok)
        self.ok.setObjectName("Primary")
        self.ok.setEnabled(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

        settings_copy = settings
        run_async(lambda: steam.owned_games(settings_copy), self._loaded, self._failed)

    # ------------------------------------------------------------------ #
    def _failed(self, msg: str):
        self.status.setText(f"<span style='color:{style.DANGER}'>Couldn't load your Steam library:</span> {msg}"
                            "<br>Check your Web API key and Steam ID under Settings, and that your Steam "
                            "profile's 'Game details' are set to Public.")

    def _loaded(self, games: list[dict]):
        self.owned = games
        self.tree.setSortingEnabled(False)
        self.tree.blockSignals(True)
        for g in games:
            it = _Item()
            it.setText(0, g["name"])
            it.setText(1, format_playtime(g["playtime"]) if g["playtime"] else "-")
            it.setData(1, ROLE, g["playtime"])
            when = dt.datetime.fromtimestamp(g["last_played"]).strftime("%d %b %Y") if g["last_played"] else "-"
            it.setText(2, when)
            it.setData(2, ROLE, g["last_played"])
            existing = self.in_library.get(g["appid"])
            it.setText(3, "yes, will update" if existing else "")
            it.setData(0, Qt.UserRole, g)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Checked if g["playtime"] and not existing else Qt.Unchecked)
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(1, Qt.DescendingOrder)
        played = sum(1 for g in games if g["playtime"])
        self.status.setText(f"<b>{len(games)}</b> games on your Steam account, {played} of them played. "
                            "Games you've played that aren't in GameKeeper yet are selected.")
        self._update_count()

    def _items(self):
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def _filter(self, text: str):
        q = text.strip().lower()
        for it in self._items():
            it.setHidden(bool(q) and q not in it.text(0).lower())

    def _select(self, how: str):
        self.tree.blockSignals(True)
        for it in self._items():
            if it.isHidden():
                continue
            g = it.data(0, Qt.UserRole)
            on = {"all": True, "none": False, "played": g["playtime"] > 0,
                  "hour": g["playtime"] >= 3600, "new": g["appid"] not in self.in_library}[how]
            it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        self.tree.blockSignals(False)
        self._update_count()

    def _update_count(self):
        chosen = [it.data(0, Qt.UserRole) for it in self._items() if it.checkState(0) == Qt.Checked]
        new = sum(1 for g in chosen if g["appid"] not in self.in_library)
        self.ok.setEnabled(bool(chosen))
        self.ok.setText(f"Import {len(chosen)} game(s)" if chosen else "Import")
        self.ok.setToolTip(f"{new} new, {len(chosen) - new} already in GameKeeper")

    def accept(self):
        self.chosen = [it.data(0, Qt.UserRole) for it in self._items() if it.checkState(0) == Qt.Checked]
        super().accept()

    @property
    def options(self) -> dict:
        return {"achievements": self.opt_ach.isChecked() and self.opt_art.isChecked(),
                "playtime": self.opt_time.isChecked(), "artwork": self.opt_art.isChecked(),
                "reviews": self.opt_rev.isChecked(),
                "collection": self.collection.currentData() or ""}
