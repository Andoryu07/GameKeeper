"""Launching games, tracking playtime and watching for achievement unlocks."""
from __future__ import annotations

import time
from pathlib import Path

import psutil
from PySide6.QtCore import QThread, Signal

from . import androidlaunch, ps_trophies, retroach, scanner, tracking
from .snapshots import Snapshotter
from .storage import AchievementSet, Game
from .platforms import Emulators, launch_command
from .winlaunch import LaunchCancelled, NeedsAdmin, launch

POLL_SECONDS = 2
CHECKPOINT_SECONDS = 60
HANDOFF_GRACE = 10      # seconds to wait for a launcher to hand off to the real game


def _under(path: str, folder: Path) -> bool:
    try:
        return Path(path).resolve().is_relative_to(folder)
    except (OSError, ValueError):
        return False


class GameSession(QThread):
    """Runs one game and reports back to the UI thread through signals.

    Playtime counts while *any* process started from the game's folder is
    alive, so games whose .exe is just a small launcher (Unreal games,
    publisher launchers) are still timed correctly.
    """

    checkpoint = Signal(str, int)          # game id, seconds since last checkpoint
    unlocked = Signal(str, str, int)       # game id, achievement api name, unlock time
    old_unlock = Signal(str, str, int)     # the same, for an unlock found late (no popup)
    ended = Signal(str, int)               # game id, seconds since last checkpoint
    failed = Signal(str, str)              # game id, error message
    needs_admin = Signal(str)              # game id: exe requires administrator rights
    cancelled = Signal(str)                # game id: user declined the UAC prompt
    status = Signal(str, str)              # game id, progress message (emulator starting...)

    def __init__(self, game: Game, parent=None):
        super().__init__(parent)
        self.game = game
        self.started_at = 0.0
        self.last_checkpoint = 0.0
        self._stop = False
        self._android_emu = None

    def stop_tracking(self):
        self._stop = True

    def run(self):
        g = self.game
        argv: list[str] = []
        try:
            argv, cwd = launch_command(g)
            if g.platform == "android":
                # boot the emulator, wait for Android, then open the game
                emu = Emulators().get(g.emulator)
                if androidlaunch.kind(emu) != "other":
                    # known emulators: only their own window counts as playing (their adb
                    # server and updater keep running after the emulator is closed)
                    self._android_emu = emu
                proc = androidlaunch.start(emu, g.package, g.args, lambda msg: self.status.emit(g.id, msg),
                                           cancelled=lambda: self._stop)
            else:
                proc = launch(argv, cwd, as_admin=g.run_as_admin)
        except NeedsAdmin:
            self.needs_admin.emit(g.id)
            return
        except LaunchCancelled:
            self.cancelled.emit(g.id)
            return
        except OSError as e:
            self.failed.emit(g.id, f"Couldn't start {Path(argv[0]).name if argv else g.name}: {e}")
            return

        self.started_at = time.time()
        last_cp = self.last_checkpoint = self.started_at
        program = Path(argv[0])
        if g.platform == "pc":
            folders = {program.resolve().parent, g.game_dir.resolve()}
            # Names of the game's executables. An elevated game hides its path
            # from non-elevated programs, but its name is still visible.
            exe_names = {p.name.lower() for p in scanner.find_executables(g.game_dir)} | {program.name.lower()}
        else:
            # emulators: the game runs while anything from the emulator's folder does
            folders = {program.resolve().parent}
            exe_names = {p.name.lower() for p in scanner.find_executables(program.parent)} | {program.name.lower()}
        if g.platform == "retro":
            retroach.session_started(g)
        watcher = None
        if g.platform == "android" and AchievementSet(g.id).total:
            # experimental: look for unlocks in the emulator's Android log
            from .android_ach import LogcatWatcher
            watcher = LogcatWatcher(Emulators().get(g.emulator), g)
            watcher.start()
        # PlayStation emulators: if the game isn't linked to its trophy set yet, the set that
        # changes while it's played is the one
        ps_learn = g.platform != "android" and not g.trophy_set and ps_trophies.emulator_dir(g) is not None
        known = set(tracking.read_unlocks(g, force=True))   # unlocks that existed before launch
        snaps = Snapshotter(g)
        snaps.check()

        try:
            while not self._stop:
                time.sleep(POLL_SECONDS)
                now = time.time()

                snaps.check()
                if ps_learn and int(now - self.started_at) % 6 < POLL_SECONDS:
                    ps_learn = not self._learn_trophy_set(g, known)
                for name, when in tracking.read_unlocks(g).items():
                    if name not in known:
                        known.add(name)
                        self.unlocked.emit(g.id, name, int(now))
                for name, when in (watcher.new_unlocks() if watcher else {}).items():
                    if name not in known:
                        known.add(name)
                        self.unlocked.emit(g.id, name, when)

                if now - last_cp >= CHECKPOINT_SECONDS:
                    self.checkpoint.emit(g.id, int(now - last_cp))
                    last_cp = self.last_checkpoint = now

                if not self._game_alive(proc, folders, exe_names, now - self.started_at):
                    break

            # one last check, games often save right before exiting
            time.sleep(1)
            snaps.check()
            if ps_learn:
                self._learn_trophy_set(g, known)
            for name in tracking.read_unlocks(g, force=True):
                if name not in known:
                    self.unlocked.emit(g.id, name, int(time.time()))
        finally:
            if watcher:
                watcher.stop()
            proc.close()
        self.ended.emit(g.id, int(time.time() - last_cp))

    def _learn_trophy_set(self, g: Game, known: set) -> bool:
        """Link the game to the emulator trophy set that changed while it ran. Trophies in it that
        were earned before this session are recorded quietly (no popup), with their own date."""
        ts = ps_trophies.changed_since(g, self.started_at)
        if ts is None:
            return False
        g.trophy_set = ts.id
        for name, when in tracking.read_unlocks(g).items():
            if name not in known and when and when < self.started_at:
                known.add(name)
                self.old_unlock.emit(g.id, name, when)
        return True

    def _game_alive(self, proc, folders: set[Path], exe_names: set[str], elapsed: float) -> bool:
        if proc.alive():
            return True
        if self._android_emu is not None:
            return androidlaunch.emulator_running(self._android_emu) or elapsed < HANDOFF_GRACE
        for p in psutil.process_iter(["exe", "name"]):
            exe = p.info.get("exe")
            if exe:
                if any(_under(exe, f) for f in folders):
                    return True
            elif (p.info.get("name") or "").lower() in exe_names:
                return True
        # a launcher may exit a moment before the real game shows up
        return elapsed < HANDOFF_GRACE


def format_playtime(seconds: int) -> str:
    if seconds <= 0:
        return "Never played"
    minutes = seconds // 60
    if minutes < 60:
        return f"{max(minutes, 1)} min"
    hours = seconds / 3600
    return f"{hours:.1f} hours" if hours < 100 else f"{int(hours)} hours"
