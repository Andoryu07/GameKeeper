"""Pick several Android / PlayStation games to import their lists from Exophase in one go."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout,
)

from ..storage import AchievementSet, Library
from . import style
from .dialogs import _hint


class ExophaseBatchDialog(QDialog):
    """``chosen``: the ids of the ticked games, in list order."""

    def __init__(self, library: Library, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import lists from Exophase")
        self.resize(760, 560)
        self.chosen: list[str] = []
        lay = QVBoxLayout(self)
        lay.addWidget(_hint("Tick the games to import. They open one after another in the Exophase window: games "
                            "with a saved Exophase link are imported by themselves; for the others, click the "
                            "right search result and the page is imported as soon as it opens. Lists you already "
                            "have are updated (new ones added, rarity refreshed) and your unlocks are kept. "
                            "Artwork is used where a game has none."))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Game", "Kind", "Now", "Exophase link"])
        self.tree.setRootIsDecorated(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 80), (2, 110), (3, 140)):
            self.tree.setColumnWidth(c, w)
        games = sorted((g for g in library.games if g.platform == "android" or g.ps_kind),
                       key=lambda g: g.name.lower())
        for g in games:
            total = AchievementSet(g.id).total
            what = "trophies" if g.ps_kind else "achievements"
            it = QTreeWidgetItem([g.name, g.ps_kind or "Android", f"{total} {what}" if total else "empty",
                                  "saved" if g.exophase_url else "search"])
            it.setData(0, Qt.UserRole, g.id)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Unchecked if total else Qt.Checked)     # empty lists ticked to start with
            if g.exophase_url:
                it.setToolTip(3, g.exophase_url)
            self.tree.addTopLevelItem(it)
        self.tree.itemChanged.connect(lambda *_: self._count())
        lay.addWidget(self.tree, 1)
        if not games:
            note = QLabel("No Android or PlayStation games in your library yet.")
            note.setStyleSheet(f"color: {style.MUTED};")
            lay.addWidget(note)

        sel = QHBoxLayout()
        for text, fn in (("Select all", lambda: self._tick(lambda _it: True)),
                         ("Only empty lists", lambda: self._tick(lambda it: it.text(2) == "empty")),
                         ("Select none", lambda: self._tick(lambda _it: False))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            sel.addWidget(b)
        sel.addStretch()
        lay.addLayout(sel)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.ok.setObjectName("Primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._count()

    def _items(self) -> list[QTreeWidgetItem]:
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def _tick(self, want):
        for it in self._items():
            it.setCheckState(0, Qt.Checked if want(it) else Qt.Unchecked)

    def _count(self):
        n = sum(1 for it in self._items() if it.checkState(0) == Qt.Checked)
        self.ok.setText(f"Import {n} game(s)")
        self.ok.setEnabled(n > 0)

    def accept(self):
        self.chosen = [it.data(0, Qt.UserRole) for it in self._items() if it.checkState(0) == Qt.Checked]
        super().accept()
