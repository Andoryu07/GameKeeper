"""Settings -> Emulators: which programs run retro and Android games."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .. import androidlaunch
from ..platforms import PRESETS, SYSTEMS, Emulator, Emulators, supports_ra
from . import style


def _hint(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet(f"color: {style.MUTED}; font-size: 11px;")
    return lbl


class EmulatorsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Emulators")
        self.resize(820, 600)
        self.emus = Emulators()
        lay = QVBoxLayout(self)
        lay.addWidget(_hint("Tell GameKeeper which program runs which systems. Add one from a preset, then "
                            "pick its .exe. {rom} in the command line is replaced by the ROM file, and "
                            "{package} by an Android game's package name."))
        body = QHBoxLayout()

        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._show)
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        add = QPushButton("+ Add emulator")
        add.setObjectName("Primary")
        add.clicked.connect(self._add)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.setObjectName("Danger")
        self.remove_btn.clicked.connect(self._remove)
        row.addWidget(add)
        row.addWidget(self.remove_btn)
        left.addLayout(row)
        body.addLayout(left, 2)

        self.form_box = QWidget()
        f = QFormLayout(self.form_box)
        self.name = QLineEdit()
        self.exe = QLineEdit()
        pick = QPushButton("...")
        pick.setFixedWidth(36)
        pick.clicked.connect(self._pick_exe)
        exe_row = QHBoxLayout()
        exe_row.addWidget(self.exe, 1)
        exe_row.addWidget(pick)
        self.args = QLineEdit()
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.systems = QListWidget()
        it = QListWidgetItem("Android games")
        it.setData(Qt.UserRole, "android")
        it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
        it.setCheckState(Qt.Unchecked)
        self.systems.addItem(it)
        for s in sorted(SYSTEMS.values(), key=lambda s: s.name):
            it = QListWidgetItem(f"{s.name}  ({', '.join(s.extensions)})")
            it.setData(Qt.UserRole, s.id)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.systems.addItem(it)
        f.addRow("Name", self.name)
        f.addRow("Program", exe_row)
        f.addRow("", self.status)
        f.addRow("Command line", self.args)
        f.addRow("", _hint("e.g. -b -e \"{rom}\" for Dolphin, or \"{rom}\" for most emulators."))
        self.boot = QLineEdit()
        self.wait = QSpinBox()
        self.wait.setRange(5, 300)
        self.wait.setSuffix(" seconds")
        self.boot_hint = _hint("")
        self.boot_hint.setOpenExternalLinks(False)
        self._android_rows = (self.boot, self.wait, self.boot_hint)
        f.addRow("Start emulator", self.boot)
        f.addRow("Start-up time", self.wait)
        f.addRow("", self.boot_hint)
        f.addRow("Runs", self.systems)
        self.form = f
        body.addWidget(self.form_box, 3)
        lay.addLayout(body, 1)

        for w in (self.name, self.exe, self.args, self.boot):
            w.textChanged.connect(self._store)
        self.wait.valueChanged.connect(self._store)
        self.systems.itemChanged.connect(lambda *_: self._store())

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setObjectName("Primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._loading = False
        self._reload_list()

    # ------------------------------------------------------------------ #
    def _reload_list(self, select: int = 0):
        self.list.blockSignals(True)
        self.list.clear()
        for e in self.emus.items:
            self.list.addItem(self._label(e))
        self.list.blockSignals(False)
        has = bool(self.emus.items)
        self.form_box.setEnabled(has)
        self.remove_btn.setEnabled(has)
        if has:
            self.list.setCurrentRow(min(select, len(self.emus.items) - 1))
        else:
            self._show(-1)

    @staticmethod
    def _label(e: Emulator) -> str:
        what = "Android" if e.is_android else ", ".join(SYSTEMS[s].short for s in e.systems if s in SYSTEMS)
        mark = "" if e.ready else "   (program not set)"
        return f"{e.name}  —  {what or 'no systems'}{mark}"

    def _current(self) -> Emulator | None:
        i = self.list.currentRow()
        return self.emus.items[i] if 0 <= i < len(self.emus.items) else None

    def _show(self, _row):
        e = self._current()
        self._loading = True
        self.name.setText(e.name if e else "")
        self.exe.setText(e.exe if e else "")
        self.args.setText(e.args if e else "")
        self.boot.setText(e.boot_args if e else "")
        self.wait.setValue(e.boot_wait if e else 40)
        for i in range(self.systems.count()):
            it = self.systems.item(i)
            it.setCheckState(Qt.Checked if e and it.data(Qt.UserRole) in e.systems else Qt.Unchecked)
        self._loading = False
        self._update_status()

    def _store(self):
        e = self._current()
        if self._loading or not e:
            return
        e.name = self.name.text().strip() or "Emulator"
        e.exe = self.exe.text().strip()
        e.args = self.args.text().strip()
        e.boot_args = self.boot.text().strip()
        e.boot_wait = self.wait.value()
        e.systems = [self.systems.item(i).data(Qt.UserRole) for i in range(self.systems.count())
                     if self.systems.item(i).checkState() == Qt.Checked]
        self.list.item(self.list.currentRow()).setText(self._label(e))
        self._update_status()

    def _update_status(self):
        e = self._current()
        android = bool(e and e.is_android)
        for w in self._android_rows:
            self.form.setRowVisible(w, android)
        if android:
            self.boot.setPlaceholderText(androidlaunch.boot_args(Emulator(name="", exe=e.exe)) or
                                         "Command line that only starts the emulator")
            text = ("GameKeeper starts the emulator first and opens the game once Android has finished "
                    "starting. For an exact wait, turn on <b>Android Debug Bridge (ADB)</b> in the emulator's "
                    "settings; otherwise it waits the start-up time above.")
            if androidlaunch.kind(e) == "bluestacks":
                found = androidlaunch.bluestacks_instances(e.exe)
                if androidlaunch.bluestacks_desktop(e.exe):
                    text = ("GameKeeper starts the emulator first and opens the game once Android has finished "
                            "starting. This is <b>BlueStacks Desktop</b>: GameKeeper reads BlueStacks' own log to "
                            "know when Android is up, so ADB doesn't have to be turned on. Games open with "
                            "--launch-package={package}, and a BlueStacks 5 command line (--instance, "
                            "--cmd launchApp) is converted when a game starts.")
                if found:
                    text += ("<br>BlueStacks instances on this PC: <b>" + ", ".join(sorted(found)) + "</b>. "
                             "{instance} uses the main one; write a name instead to pick another.")
                else:
                    text += ("<br>BlueStacks' instance list wasn't found, so BlueStacks will open its default "
                             "instance. Each start is written to data/logs/android_launch.log.")
            self.boot_hint.setText(text)
        if not e:
            self.status.setText("")
        elif not e.exe:
            self.status.setText(f"<span style='color:{style.GOLD}'>Choose the emulator's program (.exe).</span>")
        elif not Path(e.exe).exists():
            self.status.setText(f"<span style='color:{style.DANGER}'>That file doesn't exist.</span>")
        else:
            self.status.setText(f"<span style='color:{style.GREEN}'>✔ Found.</span>")
        if e and not e.is_android:
            note = {True: f"<span style='color:{style.GREEN}'>✔ Supports RetroAchievements</span> "
                          "(log in to RetroAchievements inside the emulator to earn them).",
                    False: f"<span style='color:{style.GOLD}'>Doesn't support RetroAchievements</span>: "
                           "games run, but achievements can't be earned in it.",
                    None: "GameKeeper doesn't know whether this emulator supports RetroAchievements."}[supports_ra(e)]
            self.status.setText(self.status.text() + "<br>" + note)

    def _pick_exe(self):
        e = self._current()
        hint = next((p["exe_hint"] for p in PRESETS if p["name"] == (e.name if e else "")), "")
        path, _ = QFileDialog.getOpenFileName(self, f"Choose the emulator program{f' ({hint})' if hint else ''}",
                                              self.exe.text(), "Programs (*.exe);;All files (*)")
        if path:
            self.exe.setText(path)
            e = self._current()
            if (e and e.is_android and androidlaunch.kind(e) == "bluestacks"
                    and androidlaunch.bluestacks_desktop(path) and "--launch-package" not in e.args):
                self.args.setText(androidlaunch.DESKTOP_PLAY)

    def _add(self):
        names = [p["name"] for p in PRESETS]
        name, ok = QInputDialog.getItem(self, "Add emulator", "Which emulator?", names, 0, False)
        if not ok:
            return
        preset = next(p for p in PRESETS if p["name"] == name)
        e = Emulator(name=name if name != "Other emulator" else "My emulator", args=preset["args"],
                     systems=list(preset["systems"]))
        self.emus.items.append(e)
        self._reload_list(len(self.emus.items) - 1)
        self._pick_exe()

    def _remove(self):
        e = self._current()
        if e and QMessageBox.question(self, "Remove emulator", f"Remove {e.name}? Games using it will need "
                                      "another emulator chosen.") == QMessageBox.Yes:
            self.emus.items.remove(e)
            self._reload_list(max(0, self.list.currentRow() - 1))

    def accept(self):
        self.emus.save()
        super().accept()
