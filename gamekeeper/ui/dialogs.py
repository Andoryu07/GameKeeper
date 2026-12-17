"""Add game, edit game and settings dialogs."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QDoubleSpinBox, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

from .. import backup, scanner, shortcut, snapshots, steam
from ..storage import Game, Library, Settings
from . import icon, style
from .workers import run_async


def open_path(path) -> None:
    """Open a folder in Explorer (or the platform's file manager)."""
    import os
    import subprocess
    import sys
    path = str(path)
    os.makedirs(path, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def _hint(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet(f"color: {style.MUTED}; font-size: 11px;")
    lbl.setOpenExternalLinks(True)
    return lbl


class SteamLinker(QWidget):
    """Search Steam and pick which app a game is."""

    def __init__(self, appid: int | None = None, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("Game name or Steam app id")
        self.query.returnPressed.connect(self.search)
        self.btn = QPushButton("Search")
        self.btn.clicked.connect(self.search)
        row.addWidget(self.query, 1)
        row.addWidget(self.btn)
        lay.addLayout(row)
        self.results = QListWidget()
        self.results.setMinimumHeight(130)
        lay.addWidget(self.results)
        self.status = _hint("")
        lay.addWidget(self.status)
        self._reset(appid)

    def _reset(self, appid: int | None):
        self.results.clear()
        none = QListWidgetItem("Not a Steam game (no achievements / emulated / retro)")
        none.setData(Qt.UserRole, None)
        self.results.addItem(none)
        if appid:
            cur = QListWidgetItem(f"Current link - app {appid}")
            cur.setData(Qt.UserRole, appid)
            self.results.addItem(cur)
            self.results.setCurrentItem(cur)
        else:
            self.results.setCurrentItem(none)

    def search(self):
        term = self.query.text().strip()
        if not term:
            return
        self.btn.setEnabled(False)
        self.status.setText("Searching Steam...")
        run_async(lambda: steam.search(term), self._show, self._error)

    def _show(self, items):
        self.btn.setEnabled(True)
        keep = self.appid
        self._reset(None)
        for it in items:
            li = QListWidgetItem(f"{it['name']}   (app {it['appid']})")
            li.setData(Qt.UserRole, it["appid"])
            self.results.addItem(li)
        self.status.setText(f"{len(items)} result(s)." if items else "No results. Try a shorter name or the app id.")
        if items:
            self.results.setCurrentRow(1)
        elif keep:
            self._reset(keep)

    def _error(self, msg):
        self.btn.setEnabled(True)
        self.status.setText(msg)

    @property
    def appid(self) -> int | None:
        item = self.results.currentItem()
        return item.data(Qt.UserRole) if item else None

    @property
    def app_name(self) -> str:
        item = self.results.currentItem()
        if not item or item.data(Qt.UserRole) is None:
            return ""
        return item.text().rsplit("   (app", 1)[0]


class CategoryPicker(QListWidget):
    def __init__(self, library: Library, selected: list[str], parent=None):
        super().__init__(parent)
        self.setMaximumHeight(110)
        for c in library.categories:
            it = QListWidgetItem(c)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if c in selected else Qt.Unchecked)
            self.addItem(it)
        if not library.categories:
            it = QListWidgetItem("No collections yet - create them with + in the sidebar")
            it.setFlags(Qt.NoItemFlags)
            self.addItem(it)

    def selected(self) -> list[str]:
        return [self.item(i).text() for i in range(self.count())
                if self.item(i).flags() & Qt.ItemIsUserCheckable and self.item(i).checkState() == Qt.Checked]


# --------------------------------------------------------------------------- #
PS_KINDS = ("PS5", "PS4", "PS3", "PS2", "PS1", "PS Vita", "PSP")


def _kind_combo(current: str = "") -> QComboBox:
    box = QComboBox()
    box.addItem("PC game", "")
    for k in PS_KINDS:
        box.addItem(f"PlayStation: {k}", k)
    box.setCurrentIndex(max(0, box.findData(current)))
    box.setToolTip("A PlayStation game you play on PC (a port or through an emulator): shown with its own tag, "
                   "and its trophy list comes from Exophase instead of Steam.")
    return box


class AddGameDialog(QDialog):
    def __init__(self, library: Library, preset_category: str | None = None, parent=None, ps_kind: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Add PlayStation game" if ps_kind else "Add game")
        self.resize(660, 800)
        self.library = library
        self.game: Game | None = None
        self.fetch_now = True

        lay = QVBoxLayout(self)

        # 1. folder + exe
        box1 = QGroupBox("1. Game folder")
        b1 = QVBoxLayout(box1)
        row = QHBoxLayout()
        self.folder = QLineEdit()
        self.folder.setPlaceholderText("Pick the folder the game is installed in")
        self.folder.setReadOnly(True)
        browse = QPushButton("Browse...")
        browse.setObjectName("Primary")
        browse.clicked.connect(self.pick_folder)
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        b1.addLayout(row)
        b1.addWidget(QLabel("Which file starts the game?"))
        self.exes = QListWidget()
        self.exes.setMinimumHeight(110)
        b1.addWidget(self.exes)
        other = QPushButton("Pick a different file...")
        other.clicked.connect(self.pick_exe)
        b1.addWidget(other, 0, Qt.AlignLeft)
        self.no_files = QCheckBox("I don't have the game files - add it without them")
        self.no_files.setToolTip("Useful for keeping records of games you don't have installed, "
                                 "e.g. importing your Steam progress. Add the files later with Locate game.")
        self.no_files.toggled.connect(self._toggle_no_files)
        self._auto_name = ""
        b1.addWidget(self.no_files)
        self._file_widgets = (self.folder, browse, self.exes, other)
        lay.addWidget(box1)

        # 2. details
        box2 = QGroupBox("2. Details")
        form = QFormLayout(box2)
        self.name = QLineEdit()
        self.args = QLineEdit()
        self.args.setPlaceholderText("Optional, e.g. -windowed  (for retro emulators: the ROM path)")
        self.cats = CategoryPicker(library, [preset_category] if preset_category else [])
        form.addRow("Name", self.name)
        self.kind = _kind_combo(ps_kind)
        form.addRow("Kind", self.kind)
        self.exo = QLineEdit()
        self.exo.setPlaceholderText("Optional: the game's Exophase achievements / trophies page")
        self.exo.setToolTip("Paste it to import the list straight away. Leave it empty to search Exophase "
                            "after adding.")
        form.addRow("Exophase link", self.exo)
        self._exo_form = form
        form.addRow("Launch options", self.args)
        self.admin = QCheckBox("Run as administrator")
        self.admin.setToolTip("Windows will ask for permission each time the game starts.")
        form.addRow("", self.admin)
        form.addRow("Collections", self.cats)
        lay.addWidget(box2)

        # 3. steam
        box3 = QGroupBox("3. Link to Steam (for cover art and achievements)")
        b3 = QVBoxLayout(box3)
        self.linker = SteamLinker()
        self.linker.results.currentItemChanged.connect(self._steam_pick_changed)
        b3.addWidget(self.linker)
        self.fetch = QCheckBox("Download cover art and achievements now")
        self.fetch.setChecked(True)
        b3.addWidget(self.fetch)
        b3.addWidget(_hint("You can also leave this off and pull the data later from the game's page, "
                           "e.g. when you're about to start a new playthrough."))
        lay.addWidget(box3, 1)
        self.ps_hint = _hint("PlayStation games get their trophy list from Exophase: after adding, Exophase opens "
                             "(on the link above, if you pasted one) and the trophies come in with their icons, "
                             "grades and rarity, along with the game's artwork.")
        lay.addWidget(self.ps_hint)
        self._steam_box = box3
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self._kind_changed()

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Add to library")
        buttons.button(QDialogButtonBox.Ok).setObjectName("Primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose the game's folder")
        if folder:
            self.set_folder(folder)

    def set_folder(self, folder: str):
        self.folder.setText(folder)
        self.exes.clear()
        root = Path(folder)
        for p in scanner.find_executables(root)[:40]:
            it = QListWidgetItem(str(p.relative_to(root)))
            it.setData(Qt.UserRole, str(p))
            self.exes.addItem(it)
        if self.exes.count():
            self.exes.setCurrentRow(0)
        else:
            it = QListWidgetItem("No .exe found here - use 'Pick a different file'")
            it.setFlags(Qt.NoItemFlags)
            self.exes.addItem(it)
        name = scanner.guess_name(folder)
        self.name.setText(name)
        self.linker.query.setText(name)
        self.linker.search()

    def pick_exe(self):
        start = self.folder.text() or ""
        path, _ = QFileDialog.getOpenFileName(self, "Choose the game's executable", start,
                                              "Programs (*.exe *.bat *.cmd *.lnk);;All files (*)")
        if not path:
            return
        if not self.folder.text():
            self.folder.setText(str(Path(path).parent))
            self.name.setText(scanner.guess_name(Path(path).parent))
        it = QListWidgetItem(path)
        it.setData(Qt.UserRole, path)
        self.exes.insertItem(0, it)
        self.exes.setCurrentItem(it)

    def _steam_pick_changed(self, *_):
        """Use the Steam name when the name box is empty (or still holds the last Steam name)."""
        name = self.linker.app_name
        if name and self.name.text().strip() in ("", self._auto_name):
            self.name.setText(name)
            self._auto_name = name

    def _kind_changed(self, *_):
        ps = bool(self.kind.currentData())
        self._steam_box.setVisible(not ps)
        self.ps_hint.setVisible(ps)
        self._exo_form.setRowVisible(self.exo, ps)

    def _toggle_no_files(self, on: bool):
        for w in self._file_widgets:
            w.setEnabled(not on)

    def accept(self):
        if self.no_files.isChecked():
            exe, folder = "", ""
            name = self.name.text().strip() or self.linker.app_name
            if not name:
                QMessageBox.warning(self, "Add game", "Enter the game's name, or pick it from the Steam search.")
                return
        else:
            item = self.exes.currentItem()
            exe = item.data(Qt.UserRole) if item else None
            if not exe:
                QMessageBox.warning(self, "Add game",
                                    "Choose the game's folder and executable first, or tick "
                                    "\u201cI don't have the game files\u201d.")
                return
            folder = self.folder.text()
            name = self.name.text().strip() or self.linker.app_name or Path(exe).stem
        ps_kind = self.kind.currentData() or ""
        self.game = Game(name=name, exe=exe, args=self.args.text().strip(),
                         install_dir=folder, appid=None if ps_kind else self.linker.appid,
                         categories=self.cats.selected(), run_as_admin=self.admin.isChecked(), ps_kind=ps_kind,
                         exophase_url=self.exo.text().strip() if ps_kind else "")
        self.fetch_now = self.fetch.isChecked() and self.game.appid is not None
        super().accept()


# --------------------------------------------------------------------------- #
class EditGameDialog(QDialog):
    def __init__(self, game: Game, library: Library, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Edit - {game.name}")
        self.resize(640, 780)
        self.game = game
        self.appid_changed = False

        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(game.name)
        self.exe = QLineEdit(game.exe)
        exe_btn = QPushButton("...")
        exe_btn.setFixedWidth(36)
        exe_btn.clicked.connect(self._pick_exe)
        exe_row = QHBoxLayout()
        exe_row.addWidget(self.exe, 1)
        exe_row.addWidget(exe_btn)
        self.install = QLineEdit(game.install_dir)
        self.args = QLineEdit(game.args)
        self.workdir = QLineEdit(game.working_dir)
        self.workdir.setPlaceholderText("Default: the executable's folder")
        self.cats = CategoryPicker(library, game.categories)
        self.notes = QPlainTextEdit(game.notes)
        self.notes.setMaximumHeight(70)
        form.addRow("Name", self.name)
        self.kind = _kind_combo(game.ps_kind)
        if game.platform == "pc":
            form.addRow("Kind", self.kind)
        form.addRow("Executable", exe_row)
        form.addRow("Game folder", self.install)
        form.addRow("Launch options", self.args)
        self.admin = QCheckBox("Run as administrator")
        self.admin.setChecked(game.run_as_admin)
        self.admin.setToolTip("Windows will ask for permission each time the game starts.")
        form.addRow("", self.admin)
        self.hours = QDoubleSpinBox()
        self.hours.setRange(0, 100000)
        self.hours.setDecimals(1)
        self.hours.setSingleStep(0.5)
        self.hours.setSuffix(" hours")
        self.hours.setValue(round(game.playtime / 3600, 1))
        self.hours.setToolTip("Time played through GameKeeper. Change it to correct the record, "
                              "e.g. after losing data.")
        self._hours_start = self.hours.value()
        form.addRow("Play time", self.hours)
        form.addRow("Start in", self.workdir)
        self.save_file = QLineEdit(game.save_path)
        self.save_file.setPlaceholderText("Only needed for some games' automatic achievements")
        save_btn = QPushButton("...")
        save_btn.setFixedWidth(36)
        save_btn.clicked.connect(self._pick_save)
        save_row = QHBoxLayout()
        save_row.addWidget(self.save_file, 1)
        save_row.addWidget(save_btn)
        form.addRow("Save file", save_row)
        self.keep_copies = QCheckBox("Keep a copy of every save while playing")
        self.keep_copies.setChecked(game.keep_save_copies)
        self.keep_copies.setToolTip("Helps work out automatic achievements for new games. "
                                    "Copies go to data/save_copies.")
        copies_row = QHBoxLayout()
        copies_row.addWidget(self.keep_copies)
        open_copies = QPushButton("Open copies folder")
        open_copies.clicked.connect(lambda: open_path(snapshots.folder(game)))
        copies_row.addWidget(open_copies)
        copies_row.addStretch()
        form.addRow("", copies_row)
        form.addRow("Collections", self.cats)
        form.addRow("Notes", self.notes)
        lay.addLayout(form)

        self.ra_changed = False
        self.ra_linker = None
        if game.platform in ("retro", "android"):
            self._platform_rows(form, exe_row, save_row, copies_row)
        if game.platform == "pc":
            box = QGroupBox("Steam link")
            b = QVBoxLayout(box)
            self.linker = SteamLinker(game.appid)
            self.linker.query.setText(game.name)
            b.addWidget(self.linker)
            lay.addWidget(box, 1)
        elif game.platform == "retro":
            from .retro_dialogs import RALinker
            box = QGroupBox("RetroAchievements link")
            b = QVBoxLayout(box)
            self.ra_linker = RALinker(Settings.load(), game.system, game.ra_game_id)
            self.ra_linker.query.setText(game.name)
            self.system.currentIndexChanged.connect(lambda *_: self.ra_linker.set_system(self.system.currentData()))
            b.addWidget(self.ra_linker)
            lay.addWidget(box, 1)
        else:
            lay.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setObjectName("Primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _platform_rows(self, form: QFormLayout, exe_row, save_row, copies_row):
        """Retro and Android games are started through an emulator instead of their own .exe."""
        from .retro_dialogs import EmulatorPicker, _system_combo
        g = self.game
        for row in (exe_row, self.install, self.workdir, self.admin, save_row, copies_row):
            form.setRowVisible(row, False)
        self.args.setPlaceholderText("Optional extra options for the emulator")
        if g.platform == "retro":
            rom_row = QHBoxLayout()
            self.rom = QLineEdit(g.rom_path)
            pick = QPushButton("...")
            pick.setFixedWidth(36)
            pick.clicked.connect(self._pick_rom)
            rom_row.addWidget(self.rom, 1)
            rom_row.addWidget(pick)
            self.system = _system_combo(g.system)
            self.emu = EmulatorPicker(g.system, g.emulator)
            self.system.currentIndexChanged.connect(lambda *_: self.emu.set_system(self.system.currentData()))
            form.insertRow(1, "ROM", rom_row)
            form.insertRow(2, "System", self.system)
            form.insertRow(3, "Emulator", self.emu)
        else:
            self.package = QLineEdit(g.package)
            self.emu = EmulatorPicker("android", g.emulator)
            form.insertRow(1, "Package", self.package)
            form.insertRow(2, "Emulator", self.emu)

    def _pick_rom(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose the ROM", self.rom.text())
        if path:
            self.rom.setText(path)

    def _pick_save(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose the game's save file", self.save_file.text())
        if path:
            self.save_file.setText(path)

    def _pick_exe(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose the game's executable", self.exe.text())
        if path:
            self.exe.setText(path)

    def accept(self):
        g = self.game
        g.name = self.name.text().strip() or g.name
        g.exe = self.exe.text().strip()
        g.install_dir = self.install.text().strip()
        g.args = self.args.text().strip()
        g.run_as_admin = self.admin.isChecked()
        if self.hours.value() != self._hours_start:      # only touch it if it was changed
            g.playtime = int(round(self.hours.value() * 3600))
        g.working_dir = self.workdir.text().strip()
        g.save_path = self.save_file.text().strip()
        g.keep_save_copies = self.keep_copies.isChecked()
        g.categories = self.cats.selected()
        g.notes = self.notes.toPlainText()
        if g.platform == "retro":
            g.rom_path = self.rom.text().strip()
            g.system = self.system.currentData()
            g.emulator = self.emu.emulator_id or g.emulator
            if self.ra_linker.ra_id != g.ra_game_id:
                g.ra_game_id = self.ra_linker.ra_id
                self.ra_changed = True
        elif g.platform == "android":
            from ..android import package_from
            g.package = package_from(self.package.text()) or g.package
            g.emulator = self.emu.emulator_id or g.emulator
        else:
            g.ps_kind = self.kind.currentData() or ""
            if self.linker.appid != g.appid:
                g.appid = self.linker.appid
                self.appid_changed = True
        super().accept()


# --------------------------------------------------------------------------- #
class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None, test_popup=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(640, 760)
        self.settings = settings
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        lay = QVBoxLayout(body)

        box = QGroupBox("Steam account (optional)")
        f = QFormLayout(box)
        self.key = QLineEdit(settings.steam_api_key)
        self.key.setEchoMode(QLineEdit.Password)
        self.sid = QLineEdit(settings.steam_id)
        self.sid.setPlaceholderText("SteamID64, profile name or profile URL")
        self.lang = QLineEdit(settings.language)
        f.addRow("Web API key", self.key)
        f.addRow("", _hint('Not needed for cover art or achievement lists. Only for importing '
                           'your existing unlocks and playtime from Steam. Free key from '
                           '<a href="https://steamcommunity.com/dev/apikey">steamcommunity.com/dev/apikey</a>.'))
        f.addRow("Steam ID", self.sid)
        f.addRow("", _hint("Also only for importing. Your profile's 'Game details' must be public."))
        f.addRow("Language", self.lang)
        f.addRow("", _hint("Language for achievement names, e.g. english, german, czech."))
        lay.addWidget(box)

        box2 = QGroupBox("Achievement popups")
        f2 = QFormLayout(box2)
        self.sound = QCheckBox("Play a sound on unlock")
        self.sound.setChecked(settings.toast_sound)
        self.secs = QSpinBox()
        self.secs.setRange(2, 30)
        self.secs.setValue(settings.toast_seconds)
        self.secs.setSuffix(" s")
        from ..sounds import STYLES
        from ..sounds import custom_file
        self.sound_style = QComboBox()
        for key, label in STYLES.items():
            self.sound_style.addItem(label, key)
        mine = custom_file()
        self.sound_style.addItem(f"My sound: {mine.name}" if mine else "My own sound file...", "custom")
        self.sound_style.addItem("Choose a sound file...", "pick")
        self.sound_style.setCurrentIndex(max(0, self.sound_style.findData(settings.toast_sound_style)))
        self._style_before = self.sound_style.currentIndex()
        self.sound_style.activated.connect(self._sound_choice)
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(settings.toast_volume)
        self.vol_label = QLabel(f"{settings.toast_volume}%")
        self.volume.valueChanged.connect(lambda v: self.vol_label.setText(f"{v}%"))
        vol_row = QHBoxLayout()
        vol_row.addWidget(self.volume, 1)
        vol_row.addWidget(self.vol_label)
        for w in (self.sound_style, self.volume):
            self.sound.toggled.connect(w.setEnabled)
            w.setEnabled(settings.toast_sound)
        f2.addRow("", self.sound)
        f2.addRow("Sound", self.sound_style)
        f2.addRow("Volume", vol_row)
        f2.addRow("Popup duration", self.secs)
        if test_popup:
            test = QPushButton("Show a test popup")
            test.clicked.connect(lambda: test_popup(self.sound.isChecked(), self.secs.value(),
                                                    self.sound_style.currentData(), self.volume.value()))
            f2.addRow("", test)
        lay.addWidget(box2)

        boxr = QGroupBox("Retro and Android games")
        fr = QFormLayout(boxr)
        self.ra_user = QLineEdit(settings.ra_username)
        self.ra_user.setPlaceholderText("Your RetroAchievements username")
        self.ra_key = QLineEdit(settings.ra_api_key)
        self.ra_key.setEchoMode(QLineEdit.Password)
        self.ra_key.setPlaceholderText("Web API key")
        fr.addRow("RetroAchievements", self.ra_user)
        fr.addRow("Web API key", self.ra_key)
        fr.addRow("", _hint('Find it on <a href="https://retroachievements.org/settings">retroachievements.org '
                            '\u2192 Settings</a> under Keys. Used for retro game names, box art, achievements '
                            'and your unlocks. Keep it private.'))
        emu_btn = QPushButton("Manage emulators...")
        emu_btn.clicked.connect(self._emulators)
        fr.addRow("Emulators", emu_btn)
        lay.addWidget(boxr)

        boxp = QGroupBox("Prices (Expenses)")
        fp = QFormLayout(boxp)
        self.gg_key = QLineEdit(settings.ggdeals_api_key)
        self.gg_key.setEchoMode(QLineEdit.Password)
        self.gg_key.setPlaceholderText("Your gg.deals API key")
        fp.addRow("gg.deals API key", self.gg_key)
        fp.addRow("", _hint('Used to look up historical low prices, key shops included, for the Expenses page. '
                            'Get a free key with a gg.deals account at '
                            '<a href="https://gg.deals/api/">gg.deals/api</a>. Keep it private.'))
        lay.addWidget(boxp)

        boxb = QGroupBox("Backups")
        fb = QFormLayout(boxb)
        brow = QHBoxLayout()
        self.backup_dir = QLineEdit(settings.backup_dir)
        self.backup_dir.setPlaceholderText(str(backup.backup_dir(Settings())))
        bpick = QPushButton("Browse...")
        bpick.clicked.connect(self._pick_backup_dir)
        brow.addWidget(self.backup_dir, 1)
        brow.addWidget(bpick)
        fb.addRow("Folder", brow)
        brow2 = QHBoxLayout()
        now = QPushButton("Back up now")
        now.clicked.connect(self._backup_now)
        openb = QPushButton("Open folder")
        openb.clicked.connect(lambda: open_path(backup.backup_dir(self._current_backup_settings())))
        brow2.addWidget(now)
        brow2.addWidget(openb)
        brow2.addStretch()
        fb.addRow("", brow2)
        fb.addRow("", _hint("GameKeeper backs up playtime, achievements, ratings and reviews once a day "
                            "and keeps the last 30. Pick a folder on another drive or a cloud-synced "
                            "folder for extra safety."))
        lay.addWidget(boxb)

        boxt = QGroupBox("Window")
        ft = QVBoxLayout(boxt)
        self.tray = QCheckBox("Closing the window keeps GameKeeper running in the system tray")
        self.tray.setChecked(settings.close_to_tray)
        ft.addWidget(self.tray)
        ft.addWidget(_hint("Games keep being tracked while GameKeeper is in the tray. "
                           "Right-click the tray icon to quit."))
        lay.addWidget(boxt)

        box3 = QGroupBox("Shortcuts")
        b3 = QVBoxLayout(box3)
        row = QHBoxLayout()
        for label, where in (("Create desktop shortcut", "desktop"), ("Add to Start menu", "startmenu")):
            btn = QPushButton(label)
            btn.setEnabled(shortcut.supported())
            btn.clicked.connect(lambda _=False, w=where: self._make_shortcut(w))
            row.addWidget(btn)
        row.addStretch()
        b3.addLayout(row)
        b3.addWidget(_hint("Starts GameKeeper with a double-click, without a console window."
                           if shortcut.supported() else "Shortcuts can only be created on Windows."))
        lay.addWidget(box3)
        lay.addStretch()

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setObjectName("Primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def _sound_choice(self, index: int):
        """'Choose a sound file...': copy it into data/sounds and use it."""
        from ..sounds import AUDIO_FILES, custom_file, set_custom_file
        key = self.sound_style.itemData(index)
        if key == "custom" and custom_file() is None:
            key = "pick"
        if key != "pick":
            self._style_before = index
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose an unlock sound", "", AUDIO_FILES + ";;All files (*)")
        custom = self.sound_style.findData("custom")
        if path:
            try:
                dest = set_custom_file(path)
            except OSError as e:
                QMessageBox.warning(self, "Unlock sound", f"Couldn't copy that file: {e}")
                self.sound_style.setCurrentIndex(self._style_before)
                return
            self.sound_style.setItemText(custom, f"My sound: {dest.name}")
            self.sound_style.setCurrentIndex(custom)
            self._style_before = custom
        else:
            self.sound_style.setCurrentIndex(self._style_before)

    def _emulators(self):
        from .emulators_dialog import EmulatorsDialog
        EmulatorsDialog(self).exec()

    def _current_backup_settings(self) -> Settings:
        s = Settings(**{**self.settings.__dict__})
        s.backup_dir = self.backup_dir.text().strip()
        return s

    def _pick_backup_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Backup folder", self.backup_dir.text())
        if d:
            self.backup_dir.setText(d)

    def _backup_now(self):
        self.settings.backup_dir = self.backup_dir.text().strip()
        try:
            path = backup.make_backup(self.settings)
        except OSError as e:
            QMessageBox.warning(self, "Backup", f"Backup failed: {e}")
            return
        QMessageBox.information(self, "Backup", f"Saved:\n{path}")

    def _make_shortcut(self, where: str):
        try:
            path = shortcut.create(where, icon.ico_file())
        except shortcut.ShortcutError as e:
            QMessageBox.warning(self, "Shortcut", str(e))
            return
        QMessageBox.information(self, "Shortcut", f"Created:\n{path}")

    def accept(self):
        s = self.settings
        s.steam_api_key = self.key.text().strip()
        s.steam_id = self.sid.text().strip()
        s.language = self.lang.text().strip() or "english"
        s.toast_sound = self.sound.isChecked()
        s.toast_seconds = self.secs.value()
        s.toast_sound_style = self.sound_style.currentData()
        s.toast_volume = self.volume.value()
        s.backup_dir = self.backup_dir.text().strip()
        s.close_to_tray = self.tray.isChecked()
        s.ggdeals_api_key = self.gg_key.text().strip()
        s.ra_username = self.ra_user.text().strip()
        s.ra_api_key = self.ra_key.text().strip()
        s.save()
        super().accept()


# --------------------------------------------------------------------------- #
class ArchiveDialog(QDialog):
    """Games removed from the library, with everything they had recorded."""

    def __init__(self, library: Library, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Archived games")
        self.resize(560, 440)
        self.library = library
        self.restored: list[str] = []
        lay = QVBoxLayout(self)
        lay.addWidget(_hint("Games you remove from the library are kept here with their playtime, "
                            "achievements, rating and review. Restore one to put it back exactly as it was."))
        self.list = QListWidget()
        self.list.setObjectName("ArchiveList")
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.restore_btn = QPushButton("Restore to library")
        self.restore_btn.setObjectName("Primary")
        self.restore_btn.clicked.connect(self.restore)
        self.delete_btn = QPushButton("Delete permanently")
        self.delete_btn.setObjectName("Danger")
        self.delete_btn.clicked.connect(self.delete)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(self.restore_btn)
        row.addWidget(self.delete_btn)
        row.addStretch()
        row.addWidget(close)
        lay.addLayout(row)
        self.reload()

    def reload(self):
        from ..runner import format_playtime
        import datetime as dt
        self.list.clear()
        for e in Library.archived():
            g = e["game"]
            when = dt.datetime.fromtimestamp(e["archived_at"]).strftime("%d %b %Y") if e["archived_at"] else "?"
            parts = [format_playtime(g.total_playtime)]
            if e["total"]:
                parts.append(f"{e['unlocked']}/{e['total']} achievements")
            if g.rating:
                parts.append(f"rated {g.rating:g}/10")
            parts.append(f"removed {when}")
            it = QListWidgetItem(g.name + "\n" + "  \u00b7  ".join(parts))
            it.setData(Qt.UserRole, g.id)
            self.list.addItem(it)
        empty = self.list.count() == 0
        if empty:
            it = QListWidgetItem("No archived games.")
            it.setFlags(Qt.NoItemFlags)
            self.list.addItem(it)
        else:
            self.list.setCurrentRow(0)
        self.restore_btn.setEnabled(not empty)
        self.delete_btn.setEnabled(not empty)

    def _selected(self) -> str | None:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def restore(self):
        gid = self._selected()
        if gid and self.library.restore(gid):
            self.restored.append(gid)
        self.reload()

    def delete(self):
        gid = self._selected()
        if not gid:
            return
        name = self.list.currentItem().text().split("\n")[0]
        if QMessageBox.question(self, "Delete permanently",
                                f"Permanently delete everything recorded for '{name}'?\n\n"
                                "Older copies stay in your backups.") == QMessageBox.Yes:
            Library.delete_archived(gid)
            self.reload()
