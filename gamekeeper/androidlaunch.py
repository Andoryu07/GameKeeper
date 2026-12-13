"""Starting an Android game: boot the emulator first, then open the game in it.

Android emulators show garbage (or nothing) when they're told to open an app
while they're still starting, so this runs in two steps:

1. Start the emulator on its own, unless it's already running.
2. Wait until Android has finished booting, then open the game.

Waiting uses the emulator's own adb (Android Debug Bridge) when it's turned on
in the emulator's settings, which is exact. Otherwise it waits a set number of
seconds (per emulator, see ``Emulator.boot_wait``) after the emulator window
has started.

For BlueStacks the instance name in the command line is checked against the
instances BlueStacks really has (they're named after the Android version, so
a new BlueStacks may not have e.g. "Pie64"), and fixed if it doesn't exist.
"""
from __future__ import annotations

import glob
import os
import re
import subprocess
import time
from pathlib import Path

import psutil

from .platforms import Emulator, build_command, split_args
from .winlaunch import Launched, launch

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
BOOT_TIMEOUT = 180          # never wait longer than this for Android to start
ADB_GRACE = 25              # give up on adb if it can't connect this long after start


# --------------------------------------------------------------------------- #
# which emulator is it
# --------------------------------------------------------------------------- #
def kind(emu: Emulator) -> str:
    exe = Path(emu.exe).name.lower()
    if exe.startswith("hd-player"):
        return "bluestacks"
    if exe in ("ldconsole.exe", "dnconsole.exe"):
        return "ldplayer"
    if exe.startswith("mumumanager"):
        return "mumu"
    return "other"


DEFAULT_BOOT = {
    "bluestacks": '--instance {instance}',
    "ldplayer": 'launch --index 0',
    "mumu": 'control -v 0 launch',
}


def boot_args(emu: Emulator) -> str:
    """The command line that only starts the emulator."""
    if emu.boot_args.strip():
        return emu.boot_args
    return DEFAULT_BOOT.get(kind(emu), "")


# --------------------------------------------------------------------------- #
# BlueStacks instances
# --------------------------------------------------------------------------- #
def _bluestacks_conf() -> Path | None:
    places = []
    if os.name == "nt":
        try:
            import winreg
            for name in ("BlueStacks_nxt", "BlueStacks_msi5", "BlueStacks_nxt_cn"):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{name}") as k:
                        places.append(Path(winreg.QueryValueEx(k, "UserDefinedDir")[0]) / "bluestacks.conf")
                except OSError:
                    pass
        except ImportError:
            pass
    root = os.environ.get("ProgramData", r"C:\ProgramData")
    places += [Path(p) for p in sorted(glob.glob(os.path.join(root, "BlueStacks*", "bluestacks.conf")))]
    return next((p for p in places if p.exists()), None)


def bluestacks_instances() -> dict[str, dict[str, str]]:
    """{instance name: {setting: value}} read from BlueStacks' bluestacks.conf."""
    conf = _bluestacks_conf()
    if not conf:
        return {}
    found: dict[str, dict[str, str]] = {}
    try:
        text = conf.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {}
    for m in re.finditer(r'^bst\.instance\.([^.\s]+)\.(\S+?)="(.*)"\s*$', text, re.M):
        found.setdefault(m.group(1), {})[m.group(2)] = m.group(3)
    return found


def _instance_in(args: str) -> str:
    m = re.search(r'--instance\s+"?([^"\s]+)"?', args)
    return m.group(1) if m else ""


def pick_instance(wanted: str, instances: dict) -> str:
    """The instance to use: the one asked for if it exists, else the main one."""
    if not instances or wanted in instances:
        return wanted
    # clones are called e.g. Pie64_1; the one without a number is the main instance
    main = [n for n in instances if not re.search(r"_\d+$", n)]
    return (main or sorted(instances))[0]


def _fix_instance(args: str, instance: str) -> str:
    if "{instance}" in args:
        return args.replace("{instance}", instance)
    return re.sub(r'(--instance\s+)"?[^"\s]+"?', lambda m: m.group(1) + instance, args)


# --------------------------------------------------------------------------- #
# adb
# --------------------------------------------------------------------------- #
def _find_adb(emu: Emulator) -> str | None:
    folder = Path(emu.exe).parent
    for name in ("HD-Adb.exe", "adb.exe", "shell/adb.exe", "../shell/adb.exe", "../vmonitor/bin/adb_server.exe"):
        p = (folder / name).resolve()
        if p.exists():
            return str(p)
    return None


def _adb(adb: str, *args: str, timeout: float = 8) -> str:
    try:
        out = subprocess.run([adb, *args], capture_output=True, text=True, timeout=timeout,
                             creationflags=NO_WINDOW)
        return (out.stdout or "") + (out.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return ""


def _adb_addresses(emu: Emulator, instance: str) -> list[str]:
    ports = []
    if kind(emu) == "bluestacks":
        port = bluestacks_instances().get(instance, {}).get("status.adb_port")
        if port:
            ports.append(port)
        ports += ["5555", "5556", "5565"]
    elif kind(emu) == "mumu":
        ports += ["16384", "7555"]
    else:
        ports += ["5555", "5557"]
    return [f"127.0.0.1:{p}" for p in dict.fromkeys(ports)]


def _booted(adb: str, addresses: list[str]) -> str | None:
    """The adb address of an emulator that has finished starting Android, if any."""
    for addr in addresses:
        _adb(adb, "connect", addr, timeout=4)
        if _adb(adb, "-s", addr, "shell", "getprop", "sys.boot_completed").strip() == "1":
            return addr
    return None


# --------------------------------------------------------------------------- #
def emulator_running(emu: Emulator) -> bool:
    folder = str(Path(emu.exe).parent.resolve()).lower()
    names = {"hd-player.exe", "dnplayer.exe", "ldplayer.exe", "mumuplayer.exe", "mumunxdevice.exe"}
    for p in psutil.process_iter(["exe", "name"]):
        exe, name = (p.info.get("exe") or "").lower(), (p.info.get("name") or "").lower()
        if name in names and (not exe or exe.startswith(folder) or kind(emu) == "other"):
            return True
    return False


def start(emu: Emulator, package: str, extra: str = "", status=None, cancelled=lambda: False) -> Launched:
    """Boot the emulator (if needed), wait for Android, open the game.

    Returns the emulator process to follow for play time. ``status`` gets short
    progress messages for the UI.
    """
    say = status or (lambda _msg: None)
    cwd = str(Path(emu.exe).parent)
    play_args = emu.args
    boot = boot_args(emu)
    instance = ""
    if kind(emu) == "bluestacks":
        instances = bluestacks_instances()
        instance = pick_instance(_instance_in(play_args) or _instance_in(boot) or "Pie64", instances)
        play_args, boot = _fix_instance(play_args, instance), _fix_instance(boot, instance)
        if instance and not _instance_in(play_args):
            play_args = f"--instance {instance} {play_args}"

    adb = _find_adb(emu)
    addresses = _adb_addresses(emu, instance)
    proc = None
    if not emulator_running(emu) and boot:
        say(f"Starting {emu.name}...")
        proc = launch([emu.exe, *split_args(boot)], cwd)
        began = time.time()
        addr, adb_ok = None, bool(adb)
        while time.time() - began < BOOT_TIMEOUT and not cancelled():
            time.sleep(2)
            if adb_ok:
                addr = _booted(adb, addresses)
                if addr:
                    break
                # adb never answered (it's off in the emulator's settings): wait the set time instead
                if time.time() - began > ADB_GRACE and not _adb(adb, "devices").count("\tdevice"):
                    adb_ok = False
            if not adb_ok and time.time() - began >= max(emu.boot_wait, 5):
                break
            if not proc.alive() and not emulator_running(emu):
                raise OSError(f"{emu.name} closed while starting.")
        if cancelled():
            return proc
        time.sleep(3 if addr else 1)        # let the home screen settle
    else:
        addr = _booted(adb, addresses) if adb else None

    say(f"Opening the game in {emu.name}...")
    if addr:
        out = _adb(adb, "-s", addr, "shell", "monkey", "-p", package, "-c",
                   "android.intent.category.LAUNCHER", "1", timeout=15)
        if "No activities found" in out or "monkey aborted" in out.lower():
            raise OSError(f"The game ({package}) isn't installed in {emu.name}. Install it from the "
                          "Play Store inside the emulator first.")
        if proc is None:
            proc = _follow(emu)
        return proc
    argv = build_command(Emulator(name=emu.name, exe=emu.exe, args=play_args), package=package, extra=extra)
    started = launch(argv, cwd)
    return proc or started


def _follow(emu: Emulator) -> Launched:
    """A handle on the already running emulator, for play time."""
    for p in psutil.process_iter(["exe", "name"]):
        if (p.info.get("name") or "").lower() in ("hd-player.exe", "dnplayer.exe", "mumuplayer.exe",
                                                    "mumunxdevice.exe", "ldplayer.exe"):
            return _PidHandle(p.pid)
    return _PidHandle(-1)


class _PidHandle(Launched):
    def __init__(self, pid: int):
        super().__init__(pid)

    def alive(self) -> bool:
        return self.pid > 0 and psutil.pid_exists(self.pid)
