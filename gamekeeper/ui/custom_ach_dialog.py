"""Edit your own achievement list for a game (Android games, non-Steam PC games...)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox,
    QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from .. import custom_ach
from ..storage import Achievement, AchievementSet, Game
from . import style
from .dialogs import _hint

COL_ICON, COL_NAME, COL_DESC, COL_PCT, COL_GRADE, COL_ID = range(6)
GRADES = ("platinum", "gold", "silver", "bronze")


class PasteDialog(QDialog):
    """Paste a list (e.g. copied from an achievements website) and preview what it becomes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Paste achievement list")
        self.resize(820, 620)
        self.entries: list[dict] = []
        lay = QVBoxLayout(self)
        lay.addWidget(_hint("Paste the list here, e.g. select a game's achievements on a website in your browser and "
                            "copy them. Accepted: one per line (<i>Name - Description</i>), blocks separated by "
                            "empty lines (name, then description), or website text where each achievement ends "
                            "with its percentage (that becomes its rarity)."))
        body = QHBoxLayout()
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("First Blood\nWin your first battle\n85.2%\n\nCollector\nUnlock 10 cards\n12.5%")
        self.text.textChanged.connect(self._preview)
        body.addWidget(self.text, 1)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Name", "Description", "%"])
        self.list.setRootIsDecorated(False)
        self.list.header().setSectionResizeMode(1, QHeaderView.Stretch)
        body.addWidget(self.list, 1)
        lay.addLayout(body, 1)
        self.count = QLabel()
        self.count.setStyleSheet(f"color: {style.MUTED};")
        lay.addWidget(self.count)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.ok.setObjectName("Primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._preview()

    def _preview(self):
        self.entries = custom_ach.parse_list(self.text.toPlainText())
        self.list.clear()
        for e in self.entries:
            self.list.addTopLevelItem(QTreeWidgetItem(
                [e["name"], e["description"], "" if e["percent"] is None else f"{e['percent']:g}"]))
        self.list.resizeColumnToContents(0)
        self.count.setText(f"{len(self.entries)} achievement(s) found." if self.entries else
                           "Nothing recognised yet.")
        self.ok.setText(f"Add {len(self.entries)}")
        self.ok.setEnabled(bool(self.entries))


class CustomAchievementsDialog(QDialog):
    def __init__(self, game: Game, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Achievements - {game.name}")
        self.resize(980, 640)
        self.game = game
        self.achset = AchievementSet(game.id)
        self._icons: dict[str, str] = {}          # api name -> new icon file picked here
        self.artwork: dict[str, str] = {}         # the game's artwork from an Exophase page, used on Save
        self.page_url = game.exophase_url         # the Exophase page the list comes from
        self.trophy_set, self.trophy_dir = game.trophy_set, game.trophy_dir     # PS emulators
        lay = QVBoxLayout(self)
        what = "trophies" if game.ps_kind else "achievements"
        hint = (f"Add this game's {what}: import them from Exophase, one by one, or paste a whole list. "
                "Double-click a cell to edit it. Rarity (% of players) is optional and gives rarer ones more points.")
        if game.platform == "android":
            hint += (" The Play Games id is optional too: it helps automatic unlocks recognise the achievement "
                     "(they're shown in data/logs/android_achievements.log).")
        lay.addWidget(_hint(hint))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["", "Name", "Description", "Rarity %", "Trophy", "Play Games id"])
        self.tree.setRootIsDecorated(False)
        self.tree.setIconSize(QSize(32, 32))
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setDragDropMode(QAbstractItemView.InternalMove)
        self.tree.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        h = self.tree.header()
        h.setSectionResizeMode(COL_DESC, QHeaderView.Stretch)
        self.tree.setColumnWidth(COL_ICON, 44)
        self.tree.setColumnWidth(COL_NAME, 230)
        self.tree.setColumnWidth(COL_PCT, 80)
        self.tree.setColumnWidth(COL_GRADE, 80)
        self.tree.setColumnWidth(COL_ID, 170)
        lay.addWidget(self.tree, 1)
        for a in self.achset.items:
            self._add_row(a)
        if not game.ps_kind and not any(a.grade for a in self.achset.items):
            self.tree.setColumnHidden(COL_GRADE, True)
        if game.platform != "android":
            self.tree.setColumnHidden(COL_ID, True)

        link_row = QHBoxLayout()
        self.link = QLineEdit(game.exophase_url)
        self.link.setPlaceholderText("Exophase link (optional): paste the game's achievements / trophies page")
        self.link.returnPressed.connect(self._import)
        link_row.addWidget(QLabel("Exophase page"))
        link_row.addWidget(self.link, 1)
        lay.addLayout(link_row)

        row = QHBoxLayout()
        from .. import ps_trophies
        emu_button = (game.ps_kind in ("PS3", "PS4") or (game.platform == "retro" and game.system == "ps3")
                      or ps_trophies.emulator_dir(game) is not None)
        for text, fn in (("+ Add", self._new), ("Import from Exophase...", self._import),
                         *((("Import from emulator...", self._import_emulator),) if emu_button else ()),
                         ("Paste list...", self._paste), ("Set icon...", self._set_icon), ("Remove", self._remove)):
            b = QPushButton(text)
            if text == "Import from emulator...":
                b.setToolTip("Read the trophy list from RPCS3 (PS3) or shadPS4 (PS4): names, descriptions, "
                             "grades and icons. Trophies you earn there then unlock here by themselves.")
            b.clicked.connect(fn)
            if text == "Import from Exophase...":
                b.setObjectName("Primary")
            if text == "Remove":
                b.setObjectName("Danger")
            row.addWidget(b)
        row.addStretch()
        self.count = QLabel()
        self.count.setStyleSheet(f"color: {style.MUTED};")
        row.addWidget(self.count)
        lay.addLayout(row)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setObjectName("Primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._count()

    # ------------------------------------------------------------------ #
    def _add_row(self, a: Achievement) -> QTreeWidgetItem:
        it = QTreeWidgetItem(["", a.name, a.description,
                              "" if a.global_percent is None else f"{a.global_percent:g}", a.grade, a.ext_id])
        it.setData(COL_NAME, Qt.UserRole, a.api_name)
        it.setFlags(it.flags() | Qt.ItemIsEditable | Qt.ItemIsDragEnabled)
        it.setFlags(it.flags() & ~Qt.ItemIsDropEnabled)
        path = self.achset.icons_dir / a.icon if a.icon else None
        if path and path.exists():
            it.setIcon(COL_ICON, QIcon(str(path)))
        if a.unlocked:
            it.setToolTip(COL_NAME, "Unlocked")
            it.setForeground(COL_NAME, Qt.white)
        it.setSizeHint(COL_NAME, QSize(0, 36))
        self.tree.addTopLevelItem(it)
        return it

    def _items(self) -> list[QTreeWidgetItem]:
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def _count(self):
        self.count.setText(f"{self.tree.topLevelItemCount()} achievement(s)")

    def _new(self):
        it = self._add_row(Achievement(api_name=custom_ach.new_id(), name="New achievement"))
        self.tree.setCurrentItem(it)
        self.tree.editItem(it, COL_NAME)
        self._count()

    def _paste(self):
        dlg = PasteDialog(self)
        if not dlg.exec():
            return
        have = {it.text(COL_NAME).strip().lower() for it in self._items()}
        added = skipped = 0
        for a in custom_ach.to_achievements(dlg.entries):
            if a.name.strip().lower() in have:
                skipped += 1
                continue
            self._add_row(a)
            have.add(a.name.strip().lower())
            added += 1
        self._count()
        if skipped:
            QMessageBox.information(self, "Paste achievement list",
                                    f"Added {added}. {skipped} were already in the list and were skipped.")

    def _import(self):
        from .exophase_import import exophase_link, open_import
        trophies = bool(self.game.ps_kind)
        typed = self.link.text().strip()
        if typed and not exophase_link(typed):
            QMessageBox.warning(self, "Import from Exophase", "That isn't an exophase.com address.")
            return
        result = open_import(self.game.name, self, self.game.ps_kind or "android", url=typed)
        if not result.entries:
            return
        entries, art = result.entries, result.art
        self.page_url = result.page_url or self.page_url
        self.link.setText(self.page_url)
        added, updated = self._merge(entries)
        what = "trophies" if trophies else "achievements"
        graded = sum(1 for e in entries if e.get("grade"))
        note = (f"\n\nExophase showed no grade (platinum, gold...) for {len(entries) - graded} of them: set it "
                "in the Trophy column if you'd like." if trophies and graded < len(entries) else "")
        QMessageBox.information(self, "Import from Exophase",
                                f"Added {added} {what}" + (f", updated {updated}" if updated else "")
                                + ". Click Save to keep them." + note)
        self._offer_art(art)

    def _merge(self, entries: list[dict]) -> tuple[int, int]:
        """Add imported entries to the list: same name = update that row, else a new row."""
        rows = {it.text(COL_NAME).strip().lower(): it for it in self._items()}
        added = updated = 0
        for e in entries:
            it = rows.get(e["name"].strip().lower())
            if it is None:
                a = custom_ach.to_achievements([e])[0]
                it = self._add_row(a)
                rows[e["name"].strip().lower()] = it
                added += 1
            else:
                if e["description"]:
                    it.setText(COL_DESC, e["description"])
                updated += 1
            if e["percent"] is not None:
                it.setText(COL_PCT, f"{e['percent']:g}")
            if e.get("grade"):
                it.setText(COL_GRADE, e["grade"])
                self.tree.setColumnHidden(COL_GRADE, False)
            if e.get("icon_file"):
                self._icons[it.data(COL_NAME, Qt.UserRole)] = e["icon_file"]
                it.setIcon(COL_ICON, QIcon(QPixmap(e["icon_file"])))
            if e.get("ext_id"):
                it.setText(COL_ID, e["ext_id"])
        self._count()
        return added, updated

    def _import_emulator(self):
        """The trophy list straight from RPCS3's / shadPS4's files."""
        from PySide6.QtWidgets import QInputDialog
        from .. import ps_trophies
        where = ps_trophies.emulator_dir(self.game)
        if where is None:
            folder = QFileDialog.getExistingDirectory(self, "Choose your RPCS3 or shadPS4 folder (where its .exe is)")
            if not folder:
                return
            self.game.trophy_dir = folder           # only to look; kept on Save
            where = ps_trophies.emulator_dir(self.game)
            self.game.trophy_dir = self.trophy_dir
            if where is None:
                QMessageBox.warning(self, "Import from emulator", "That folder doesn't look like RPCS3 or shadPS4 "
                                    "(no dev_hdd0 or user folder in it).")
                return
            self.trophy_dir = folder
        kind, folder = where
        name = {"rpcs3": "RPCS3", "shadps4": "shadPS4"}[kind]
        sets = ps_trophies.trophy_sets(kind, folder, fresh=True)
        if not sets:
            QMessageBox.information(self, "Import from emulator", f"{name} has no trophy files yet. Start the game "
                                    f"once in {name}: it creates them the first time the game runs.")
            return
        guess = ps_trophies.find_set(self.game, sets)
        labels = [f"{s.title or '(no title)'}  -  {s.id}" for s in sets]
        pick, ok = QInputDialog.getItem(self, f"Import from {name}", f"Which game's trophies? ({len(sets)} in {name})",
                                        labels, sets.index(guess) if guess in sets else 0, False)
        if not ok:
            return
        ts = sets[labels.index(pick)]
        entries = ps_trophies.entries(ts)
        if not entries:
            QMessageBox.warning(self, f"Import from {name}", "No trophies could be read from that game's files.")
            return
        self.trophy_set = ts.id
        added, updated = self._merge(entries)
        self.tree.setColumnHidden(COL_GRADE, False)
        earned = sum(1 for t in ts.trophies if t.unlocked)
        QMessageBox.information(self, f"Import from {name}",
                                f"Added {added} trophies" + (f", updated {updated}" if updated else "")
                                + ". Click Save to keep them." + (f"\n\nThe {earned} you've earned in {name} are "
                                f"unlocked here once you save." if earned else "")
                                + f"\n\nFrom now on, trophies you earn in {name} unlock here by themselves.")

    def _offer_art(self, art: dict):
        if art:
            kinds = (["icon", "cover"] if "icon" in art else []) + (["background"] if "background" in art else [])
            kept = [k for k in kinds if {"background": "hero"}.get(k, k) in self.game.custom_art]
            if QMessageBox.question(
                    self, "Import from Exophase",
                    f"Use the game's artwork from this page too ({', '.join(kinds)})?"
                    + (f"\n\nYour own {', '.join(kept)} will be kept." if kept else "")) == QMessageBox.Yes:
                self.artwork = art

    def _set_icon(self):
        chosen = self.tree.selectedItems()
        if not chosen:
            QMessageBox.information(self, "Set icon", "Select the achievement(s) first.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose an icon", "",
                                              "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
        if not path:
            return
        if QImage(path).isNull():
            QMessageBox.warning(self, "Set icon", "That file couldn't be opened as an image.")
            return
        for it in chosen:
            self._icons[it.data(COL_NAME, Qt.UserRole)] = path
            it.setIcon(COL_ICON, QIcon(QPixmap(path)))

    def _remove(self):
        chosen = self.tree.selectedItems()
        if not chosen:
            return
        unlocked = sum(1 for it in chosen if it.toolTip(COL_NAME) == "Unlocked")
        if QMessageBox.question(self, "Remove achievements",
                                f"Remove {len(chosen)} achievement(s)?"
                                + (f" {unlocked} of them are unlocked." if unlocked else "")) != QMessageBox.Yes:
            return
        for it in chosen:
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(it))
        self._count()

    def _save_icon(self, api: str, src: str) -> tuple[str, str]:
        from .exophase_import import save_icon
        return save_icon(self.achset, api, src)

    def accept(self):
        old = self.achset.by_name()
        items = []
        for it in self._items():
            name = it.text(COL_NAME).strip()
            if not name:
                continue
            api = it.data(COL_NAME, Qt.UserRole)
            a = old.get(api) or Achievement(api_name=api)
            a.name, a.description = name, it.text(COL_DESC).strip()
            pct = it.text(COL_PCT).strip().rstrip("%").replace(",", ".")
            try:
                a.global_percent = max(0.0, min(100.0, float(pct))) if pct else None
            except ValueError:
                a.global_percent = None
            a.ext_id = it.text(COL_ID).strip()
            grade = it.text(COL_GRADE).strip().lower()
            a.grade = grade if grade in GRADES else ""
            if api in self._icons:
                a.icon, a.icon_gray = self._save_icon(api, self._icons[api])
            items.append(a)
        self.achset.items = items
        self.achset.save()
        super().accept()
