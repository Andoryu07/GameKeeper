"""Experimental: spotting Android achievement unlocks in the emulator's system log.

Google Play Games doesn't let other programs read your achievements, but while
a game runs, Android's log (``adb logcat``) sometimes mentions an achievement
being unlocked, with its Play Games id (``CgkI...``) or its name. While an
Android game is played this watches that log over the emulator's adb:

* every line mentioning an achievement is written to
  data/logs/android_achievements.log, so you can see what your games log and
  copy Play Games ids into your achievement list;
* a line containing an achievement's Play Games id, or its name together with
  the word "unlock", unlocks it.

It needs Android Debug Bridge (ADB) turned on in the emulator's settings.
"""
from __future__ import annotations

import re
import subprocess
import threading
import time

from . import androidlaunch
from .custom_ach import PLAY_ID
from .platforms import Emulator
from .storage import DATA_DIR, AchievementSet, Game

LOG_FILE = DATA_DIR / "logs" / "android_achievements.log"
INTERESTING = re.compile(r"achiev|\bCgk[A-Za-z0-9_-]{6,}", re.I)
MAX_LOG = 2_000_000


class LogcatWatcher(threading.Thread):
    def __init__(self, emu: Emulator, game: Game):
        super().__init__(daemon=True)
        self.emu, self.game = emu, game
        self.found: dict[str, int] = {}          # api name -> unlock time
        self.ids_seen: set[str] = set()
        self._proc: subprocess.Popen | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    def _write(self, text: str):
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            if LOG_FILE.exists() and LOG_FILE.stat().st_size > MAX_LOG:
                LOG_FILE.write_text("", encoding="utf-8")
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass

    def _device(self, adb: str) -> str | None:
        addresses = androidlaunch._adb_addresses(self.emu, "")
        for addr in addresses:
            androidlaunch._adb(adb, "connect", addr, timeout=3)
        devices = androidlaunch._devices(adb)
        return next((a for a in addresses if a in devices), devices[0] if devices else None)

    def run(self):
        g = self.game
        self._write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} {g.name} ({g.package})")
        adb = androidlaunch._find_adb(self.emu)
        if not adb:
            self._write("No adb found next to the emulator, so unlocks can't be watched.")
            return
        addr = None
        for _ in range(20):                    # the emulator may still be settling
            if self._stop.is_set():
                return
            addr = self._device(adb)
            if addr:
                break
            time.sleep(3)
        if not addr:
            self._write("adb sees no emulator: turn on Android Debug Bridge (ADB) in the emulator's settings "
                        "to let GameKeeper watch for unlocks.")
            return
        self._write(f"watching {addr}")
        try:
            self._proc = subprocess.Popen([adb, "-s", addr, "logcat", "-v", "time", "-T", "1"],
                                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                          encoding="utf-8", errors="replace", creationflags=androidlaunch.NO_WINDOW)
        except OSError as e:
            self._write(f"couldn't start adb logcat: {e}")
            return
        for line in self._proc.stdout:
            if self._stop.is_set():
                break
            if INTERESTING.search(line):
                self._line(line.rstrip())
        self._write("stopped watching")

    def _line(self, line: str):
        self._write(line)
        for pid in PLAY_ID.findall(line):
            if pid not in self.ids_seen:
                self.ids_seen.add(pid)
        low = line.lower()
        achset = AchievementSet(self.game.id)       # re-read: the list may have been edited meanwhile
        for a in achset.items:
            if a.unlocked or a.api_name in self.found:
                continue
            hit = bool(a.ext_id) and a.ext_id in line
            if not hit and len(a.name) >= 4 and "unlock" in low:
                hit = re.search(rf"(?<!\w){re.escape(a.name.lower())}(?!\w)", low) is not None
            if hit:
                with self._lock:
                    self.found[a.api_name] = int(time.time())
                self._write(f">>> matched: {a.name}")

    def new_unlocks(self) -> dict[str, int]:
        with self._lock:
            return dict(self.found)

    def stop(self):
        self._stop.set()
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass
        if self.ids_seen:
            self._write("Play Games ids seen this session: " + ", ".join(sorted(self.ids_seen)))
