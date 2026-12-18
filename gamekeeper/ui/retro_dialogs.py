"""Adding retro (ROM) and Android games, and importing a whole ROM folder."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .. import android, retroach
from ..platforms import SYSTEMS, Emulators, clean_title, find_roms, guess_system, systems_for_file
from ..storage import Game, Library, Settings
from . import style
from .dialogs import CategoryPicker, _hint
from .workers import run_async


def _ra_ready(settings: Settings) -> bool:
    return bool(settings.ra_username and settings.ra_api_key)


def _system_combo(selected: str = "") -> QComboBox:
    box = QComboBox()
    for s in sorted(SYSTEMS.values(), key=lambda s: s.name):
        box.addItem(s.name, s.id)
    if selected:
        box.setCurrentIndex(max(0, box.findData(selected)))
    return box


class EmulatorPicker(QWidget):
    """A list of the emulators that run a system, with a shortcut to set one up."""

    def __init__(self, system: str = "", current: str = "", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.box = QComboBox()
        lay.addWidget(self.box, 1)
        manage = QPushButton("Emulators...")
        manage.clicked.connect(self._manage)
        lay.addWidget(manage)
        self.system, self._want = system, current
        self.reload()

    def set_system(self, system: str):
        self._want = self.emulator_id or self._want
        self.system = system
        self.reload()

    def reload(self):
        self.box.clear()
        emus = Emulators().for_system(self.system) if self.system else []
        for e in emus:
            self.box.addItem(e.name + ("" if e.ready else "  (program not set)"), e.id)
        if not emus:
            what = "Android games" if self.system == "android" else "this system"
            self.box.addItem(f"No emulator for {what} yet - click Emulators...", "")
        idx = self.box.findData(self._want) if self._want else -1
        if idx < 0:      # prefer one that's ready to go
            idx = next((i for i, e in enumerate(emus) if e.ready), 0)
        self.box.setCurrentIndex(idx)

    @property
    def emulator_id(self) -> str:
        return self.box.currentData() or ""

    def _manage(self):
        from .emulators_dialog import EmulatorsDialog
        if EmulatorsDialog(self).exec():
            self.reload()


class RALinker(QWidget):
    """Search RetroAchievements and pick which game a ROM is."""

    def __init__(self, settings: Settings, system: str = "", ra_id: int | None = None, parent=None):
        super().__init__(parent)
        self.settings, self.system, self.ra_id = settings, system, ra_id
        self.title = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("Search RetroAchievements...")
        self.query.returnPressed.connect(self.search)
        go = QPushButton("Search")
        go.clicked.connect(self.search)
        row.addWidget(self.query, 1)
        row.addWidget(go)
        lay.addLayout(row)
        self.results = QListWidget()
        self.results.setMinimumHeight(110)
        self.results.currentItemChanged.connect(self._picked)
        lay.addWidget(self.results, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet(f"color: {style.MUTED};")
        lay.addWidget(self.status)
        self._show_current()

    def _show_current(self):
        if not _ra_ready(self.settings):
            self.status.setText("Add your RetroAchievements username and Web API key in Settings to link games.")
        elif self.ra_id:
            self.status.setText(f"Linked to RetroAchievements game #{self.ra_id}" +
                                (f": {self.title}" if self.title else "."))
        else:
            self.status.setText("Not linked. Search above, or leave it unlinked.")

    def set_system(self, system: str):
        if system != self.system:
            self.system = system
            self.results.clear()

    def search(self):
        if not _ra_ready(self.settings):
            self._show_current()
            return
        sys = SYSTEMS.get(self.system)
        if not sys or not sys.ra_console:
            self.status.setText(f"RetroAchievements doesn't support {sys.name if sys else 'this system'}.")
            return
        text = self.query.text().strip()
        self.status.setText("Searching... (the first search on a system downloads its game list)")
        run_async(lambda: retroach.search(self.system, text, self.settings), self._show_results,
                  lambda e: self.status.setText(f"Search failed: {e}"))

    def _show_results(self, hits: list[dict]):
        self.results.blockSignals(True)
        self.results.clear()
        none = QListWidgetItem("(don't link)")
        none.setData(Qt.UserRole, None)
        self.results.addItem(none)
        for g in hits:
            it = QListWidgetItem(f"{g['title']}   ·   {g['achievements']} achievements")
            it.setData(Qt.UserRole, g)
            self.results.addItem(it)
            if g["id"] == self.ra_id:
                self.results.setCurrentItem(it)
        self.results.blockSignals(False)
        self.status.setText(f"{len(hits)} result(s)." if hits else "Nothing found. Try fewer words.")

    def set_match(self, match: dict | None):
        """Show an automatic match as the selection."""
        if not match:
            if self.system == "arcade":
                self.status.setText(
                    "RetroAchievements doesn't recognize this romset. Each arcade game supports only "
                    "certain sets (listed under \u201cSupported Game Files\u201d on its RetroAchievements "
                    "page), so with this one the emulator won't unlock anything. You can still link it "
                    "by hand above to see the achievements.")
            else:
                self.status.setText("No automatic match found. Search above to link it by hand.")
            return
        self._show_results([match])
        self.results.setCurrentRow(1)
        how = "its ROM fingerprint" if match.get("by") == "fingerprint" else "its name"
        self.status.setText(f"Matched by {how}: {match['title']} ({match['achievements']} achievements).")

    def _picked(self, item, _prev=None):
        g = item.data(Qt.UserRole) if item else None
        self.ra_id = g["id"] if g else None
        self.title = g["title"] if g else ""


# --------------------------------------------------------------------------- #
class AddRomDialog(QDialog):
    def __init__(self, library: Library, settings: Settings, preset_category: str | None = None,
                 rom: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add retro game")
        self.resize(640, 720)
        self.settings = settings
        self.game: Game | None = None
        self.fetch_now = False
        self._auto_name = ""
        lay = QVBoxLayout(self)

        box1 = QGroupBox("1. ROM")
        f1 = QFormLayout(box1)
        row = QHBoxLayout()
        self.rom = QLineEdit()
        self.rom.setReadOnly(True)
        self.rom.setPlaceholderText("Pick the game's ROM or disc image")
        browse = QPushButton("Browse...")
        browse.setObjectName("Primary")
        browse.clicked.connect(self.pick_rom)
        row.addWidget(self.rom, 1)
        row.addWidget(browse)
        f1.addRow("File", row)
        self.system = _system_combo()
        self.system.currentIndexChanged.connect(self._system_changed)
        f1.addRow("System", self.system)
        self.emu = EmulatorPicker(self.system.currentData())
        f1.addRow("Emulator", self.emu)
        lay.addWidget(box1)

        box2 = QGroupBox("2. Details")
        f2 = QFormLayout(box2)
        self.name = QLineEdit()
        self.args = QLineEdit()
        self.args.setPlaceholderText("Optional extra options for the emulator")
        self.cats = CategoryPicker(library, [preset_category] if preset_category else [])
        f2.addRow("Name", self.name)
        f2.addRow("Extra options", self.args)
        f2.addRow("Collections", self.cats)
        lay.addWidget(box2)

        box3 = QGroupBox("3. RetroAchievements (box art and achievements)")
        b3 = QVBoxLayout(box3)
        self.linker = RALinker(settings, self.system.currentData())
        self.linker.results.currentItemChanged.connect(self._ra_changed)
        b3.addWidget(self.linker)
        self.fetch = QCheckBox("Download box art and achievements now")
        self.fetch.setChecked(True)
        b3.addWidget(self.fetch)
        lay.addWidget(box3, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Add to library")
        buttons.button(QDialogButtonBox.Ok).setObjectName("Primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        if rom:
            self.set_rom(rom)

    def pick_rom(self):
        exts = sorted({e for s in SYSTEMS.values() for e in s.extensions} | {".zip"})
        path, _ = QFileDialog.getOpenFileName(self, "Choose the ROM", "",
                                              f"ROMs ({' '.join('*' + e for e in exts)});;All files (*)")
        if path:
            self.set_rom(path)

    def set_rom(self, path: str):
        self.rom.setText(path)
        options = systems_for_file(path)
        best = guess_system(path)
        if best:
            self.system.setCurrentIndex(self.system.findData(best.id))
        if len(options) > 1:
            self.system.setToolTip("This file type is used by: " + ", ".join(s.name for s in options))
        name = clean_title(Path(path).name)
        self.name.setText(name)
        self._auto_name = name
        self.linker.query.setText(name)
        if _ra_ready(self.settings):
            system = self.system.currentData()
            self.linker.status.setText("Looking the ROM up on RetroAchievements...")
            run_async(lambda: retroach.match_rom(path, system, self.settings),
                      lambda m: self.linker.set_match(m) if self.linker.system == system else None,
                      lambda e: self.linker.status.setText(f"Couldn't reach RetroAchievements: {e}"))

    def _system_changed(self, *_):
        self.emu.set_system(self.system.currentData())
        self.linker.set_system(self.system.currentData())

    def _ra_changed(self, *_):
        title = self.linker.title
        if title and self.name.text().strip() in ("", self._auto_name):
            self.name.setText(title)
            self._auto_name = title

    def accept(self):
        rom = self.rom.text().strip()
        if not rom:
            QMessageBox.warning(self, "Add retro game", "Choose the game's ROM first.")
            return
        self.game = Game(name=self.name.text().strip() or clean_title(Path(rom).name), exe="",
                         platform="retro", system=self.system.currentData(), rom_path=rom,
                         emulator=self.emu.emulator_id, args=self.args.text().strip(),
                         ra_game_id=self.linker.ra_id, categories=self.cats.selected())
        self.fetch_now = self.fetch.isChecked() and bool(self.game.ra_game_id)
        super().accept()


# --------------------------------------------------------------------------- #
class AddAndroidDialog(QDialog):
    def __init__(self, library: Library, preset_category: str | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Android game")
        self.resize(600, 420)
        self.game: Game | None = None
        self.info: dict | None = None
        self._info_pkg = ""
        lay = QVBoxLayout(self)
        lay.addWidget(_hint("Paste the game's Google Play link (or its package name, like com.supercell.clashroyale). "
                            "GameKeeper opens it in your Android emulator and tracks the time you play."))
        f = QFormLayout()
        row = QHBoxLayout()
        self.package = QLineEdit()
        self.package.setPlaceholderText("https://play.google.com/store/apps/details?id=...")
        self.package.returnPressed.connect(self.look_up)
        find = QPushButton("Look up")
        find.setObjectName("Primary")
        find.clicked.connect(self.look_up)
        row.addWidget(self.package, 1)
        row.addWidget(find)
        f.addRow("Google Play", row)
        self.found = QLabel()
        self.found.setWordWrap(True)
        f.addRow("", self.found)
        self.name = QLineEdit()
        f.addRow("Name", self.name)
        self.emu = EmulatorPicker("android")
        f.addRow("Emulator", self.emu)
        self.exo = QLineEdit()
        self.exo.setPlaceholderText("Optional: the game's Exophase achievements / trophies page")
        self.exo.setToolTip("Paste it to import the list straight away. Leave it empty to search Exophase "
                            "after adding.")
        f.addRow("Exophase link", self.exo)
        self.cats = CategoryPicker(library, [preset_category] if preset_category else [])
        f.addRow("Collections", self.cats)
        lay.addLayout(f)
        lay.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Add to library")
        buttons.button(QDialogButtonBox.Ok).setObjectName("Primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def look_up(self):
        pkg = android.package_from(self.package.text())
        if not pkg:
            self.found.setText(f"<span style='color:{style.DANGER}'>That isn't a Google Play link or "
                               "package name.</span>")
            return
        self.found.setText("Looking it up on Google Play...")

        def done(info):
            self.info, self._info_pkg = info, pkg
            self.found.setText(f"<span style='color:{style.GREEN}'>✔ {info['name']}</span>"
                               + (f" by {info['developer']}" if info.get("developer") else ""))
            if not self.name.text().strip():
                self.name.setText(info["name"])

        run_async(lambda: android.lookup(pkg), done,
                  lambda e: self.found.setText(f"<span style='color:{style.DANGER}'>{e}</span>"))

    def accept(self):
        pkg = android.package_from(self.package.text())
        if not pkg:
            QMessageBox.warning(self, "Add Android game", "Enter the game's Google Play link or package name.")
            return
        info = self.info if self._info_pkg == pkg else None
        name = self.name.text().strip() or (info or {}).get("name") or pkg
        self.game = Game(name=name, exe="", platform="android", package=pkg, emulator=self.emu.emulator_id,
                         categories=self.cats.selected(), exophase_url=self.exo.text().strip())
        if self._info_pkg != pkg:
            self.info = None
        super().accept()


# --------------------------------------------------------------------------- #
class RomScanDialog(QDialog):
    """Find every ROM in a folder, match them on RetroAchievements and pick which to add."""

    COL_NAME, COL_SYSTEM, COL_RA, COL_FILE = range(4)

    def __init__(self, library: Library, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import ROMs from a folder")
        self.resize(920, 680)
        self.library, self.settings = library, settings
        self.chosen: list[dict] = []
        self.options: dict = {}
        self._busy = False
        lay = QVBoxLayout(self)

        row = QHBoxLayout()
        self.folder = QLineEdit()
        self.folder.setReadOnly(True)
        self.folder.setPlaceholderText("Pick the folder with your ROMs (sub-folders are searched too)")
        browse = QPushButton("Choose folder...")
        browse.setObjectName("Primary")
        browse.clicked.connect(self.pick_folder)
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        lay.addLayout(row)
        self.status = QLabel()
        self.status.setStyleSheet(f"color: {style.MUTED};")
        lay.addWidget(self.status)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Game", "System", "RetroAchievements", "File"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        h = self.tree.header()
        h.setSectionResizeMode(self.COL_NAME, QHeaderView.Stretch)
        for c in (self.COL_SYSTEM, self.COL_RA, self.COL_FILE):
            h.setSectionResizeMode(c, QHeaderView.Interactive)
        self.tree.setColumnWidth(self.COL_SYSTEM, 190)
        self.tree.setColumnWidth(self.COL_RA, 220)
        self.tree.setColumnWidth(self.COL_FILE, 200)
        self.tree.itemChanged.connect(lambda *_: self._count())
        lay.addWidget(self.tree, 1)

        sel = QHBoxLayout()
        for text, state in (("Select all", Qt.Checked), ("Select none", Qt.Unchecked)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, s=state: self._check_all(s))
            sel.addWidget(b)
        sel.addStretch()
        lay.addLayout(sel)

        opts = QGroupBox("Options")
        of = QFormLayout(opts)
        self.collection = QComboBox()
        self.collection.setEditable(True)
        self.collection.addItem("")
        self.collection.addItems(library.categories)
        self.collection.setCurrentText("Retro")
        of.addRow("Add to collection", self.collection)
        self.fetch = QCheckBox("Download box art and achievements for matched games")
        self.fetch.setChecked(True)
        of.addRow("", self.fetch)
        of.addRow("", _hint("Each game uses the first emulator set up for its system (change it later under "
                            "Edit game). Names are filled in from RetroAchievements where a match is found."))
        lay.addWidget(opts)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.ok.setObjectName("Primary")
        self.ok.setEnabled(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    # ------------------------------------------------------------------ #
    def pick_folder(self):
        if self._busy:
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose your ROM folder")
        if folder:
            self.scan(folder)

    def scan(self, folder: str):
        self.folder.setText(folder)
        self.tree.clear()
        self._busy = True
        self.ok.setEnabled(False)
        self.status.setText("Looking for ROMs...")
        have = {str(Path(g.rom_path)).lower() for g in self.library.games if g.rom_path}
        settings = self.settings
        state = self._state = {"ra": _ra_ready(self.settings), "error": ""}

        def job(progress):
            found = []
            roms = find_roms(folder, have)
            for i, p in enumerate(roms):
                s = guess_system(p)
                if not s:
                    continue
                entry = {"path": str(p), "system": s.id, "guessed": s.id, "name": clean_title(p.name), "ra": None}
                if state["ra"] and s.ra_console:
                    try:
                        entry["ra"] = retroach.match_rom(str(p), s.id, settings)
                    except retroach.RAError as e:      # bad login, rate limit...: keep scanning without it
                        state["ra"], state["error"] = False, str(e)
                    except Exception:  # noqa: BLE001 - an unreadable file shouldn't stop the scan
                        pass
                found.append(entry)
                progress(i + 1, len(roms))
            return found

        run_async(job, self._show, self._failed,
                  lambda d, t: self.status.setText(f"Checking ROMs: {d}/{t}"))

    def _failed(self, msg: str):
        self._busy = False
        self.status.setText(f"Scan stopped: {msg}")

    def _show(self, found: list[dict]):
        self._busy = False
        self.tree.blockSignals(True)
        for e in found:
            name = e["ra"]["title"] if e["ra"] else e["name"]
            it = QTreeWidgetItem([name, "", "", Path(e["path"]).name])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEditable)
            it.setCheckState(self.COL_NAME, Qt.Checked)
            it.setData(self.COL_NAME, Qt.UserRole, e)
            it.setToolTip(self.COL_FILE, e["path"])
            it.setSizeHint(self.COL_NAME, QSize(0, 34))
            if e["ra"]:
                how = "fingerprint" if e["ra"].get("by") == "fingerprint" else "name"
                it.setText(self.COL_RA, f"✔ {e['ra']['achievements']} achievements ({how})")
                it.setForeground(self.COL_RA, QColor(style.GREEN))
            else:
                it.setText(self.COL_RA, "not matched")
            self.tree.addTopLevelItem(it)
            box = _system_combo(e["system"])
            options = [s.id for s in systems_for_file(e["path"])]
            for i in reversed(range(box.count())):
                if options and box.itemData(i) not in options:
                    box.removeItem(i)
            box.setCurrentIndex(max(0, box.findData(e["system"])))
            box.currentIndexChanged.connect(lambda _i, b=box, e=e: e.__setitem__("system", b.currentData()))
            self.tree.setItemWidget(it, self.COL_SYSTEM, box)
        self.tree.blockSignals(False)
        if not found:
            self.status.setText("No new ROMs found in that folder (games already in your library are skipped).")
        elif self._state["error"]:
            self.status.setText(f"Found {len(found)} ROM(s). RetroAchievements matching stopped: "
                                f"{self._state['error']}")
        elif not _ra_ready(self.settings):
            self.status.setText(f"Found {len(found)} ROM(s). Add your RetroAchievements login in Settings "
                                "to match them automatically.")
        else:
            matched = sum(1 for e in found if e["ra"])
            self.status.setText(f"Found {len(found)} ROM(s), {matched} matched on RetroAchievements.")
        self._count()

    def _check_all(self, state):
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setCheckState(self.COL_NAME, state)

    def _items(self):
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def _count(self):
        n = sum(1 for it in self._items() if it.checkState(self.COL_NAME) == Qt.Checked)
        self.ok.setText(f"Add {n} game(s)")
        self.ok.setEnabled(n > 0 and not self._busy)

    def accept(self):
        self.chosen = []
        for it in self._items():
            if it.checkState(self.COL_NAME) != Qt.Checked:
                continue
            e = dict(it.data(self.COL_NAME, Qt.UserRole))
            e["name"] = it.text(self.COL_NAME).strip() or e["name"]
            if e["system"] != e["guessed"]:      # the match was made for another system
                e["ra"] = None
            self.chosen.append(e)
        self.options = {"collection": self.collection.currentText().strip(), "fetch": self.fetch.isChecked()}
        super().accept()
