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

BlueStacks Desktop (version 6 and up, e.g. 16 installed as BlueStacks_polar)
has a different HD-Player.exe: it only boots Android when started with
``--guest`` (``--instance`` opens an empty window that never boots), it keeps
each user's instances in %LOCALAPPDATA%\\<install folder>\\instances, and it
opens an app with ``--launch-package=<package>``, which also works when it's
already open (the new HD-Player hands the request to the running one). A
BlueStacks 5 command line is turned into the Desktop one when the game starts.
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
from .storage import DATA_DIR
from .winlaunch import Launched, launch

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
BOOT_TIMEOUT = 180          # never wait longer than this for Android to start
ADB_GRACE = 25              # give up on adb if it can't connect this long after start
LOG_FILE = DATA_DIR / "logs" / "android_launch.log"


class _Log:
    """What the last Android start found and did, for working out problems."""

    def __init__(self):
        self.lines: list[str] = []

    def __call__(self, msg: str):
        self.lines.append(time.strftime("%H:%M:%S ") + msg)

    def save(self):
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            LOG_FILE.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
        except OSError:
            pass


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


# BlueStacks Desktop: how its own shortcuts start it, and how its app shortcuts open an app
DESKTOP_BASE = "--guest --present=embed --chrome=windows"
DESKTOP_BOOT = DESKTOP_BASE + " --vm={instance}"
DESKTOP_PLAY = DESKTOP_BASE + " --vm={instance} --launch-package={package}"


def boot_args(emu: Emulator) -> str:
    """The command line that only starts the emulator."""
    if emu.boot_args.strip():
        return emu.boot_args
    if kind(emu) == "bluestacks" and bluestacks_desktop(emu.exe):
        return DESKTOP_BOOT
    return DEFAULT_BOOT.get(kind(emu), "")


def _desktop_args(play: str, boot: str) -> tuple[str, str]:
    """BlueStacks Desktop versions of a (game, start-up) command line pair.

    A BlueStacks 5 command line (--instance / --cmd launchApp) never boots
    Android in BlueStacks Desktop, so it's replaced by the Desktop one; a
    command line that already uses the Desktop options is kept.
    """
    if "--launch-package" not in play:
        play = DESKTOP_PLAY
    elif "--guest" not in play:
        play = f"{DESKTOP_BASE} {play}"
    if "--guest" not in boot:
        boot = DESKTOP_BOOT
    return play, boot


# --------------------------------------------------------------------------- #
# BlueStacks edition
# --------------------------------------------------------------------------- #
def _bluestacks_registry() -> list[dict[str, str]]:
    """The values of every HKLM\\SOFTWARE\\BlueStacks* key (InstallDir, DataDir, Version...)."""
    keys: list[dict[str, str]] = []
    if os.name != "nt":
        return keys
    try:
        import winreg
    except ImportError:
        return keys
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE") as root:
            i = 0
            while True:
                try:
                    name = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                if not name.lower().startswith("bluestacks"):
                    continue
                values: dict[str, str] = {}
                try:
                    with winreg.OpenKey(root, name) as k:
                        j = 0
                        while True:
                            try:
                                vname, value, _ = winreg.EnumValue(k, j)
                            except OSError:
                                break
                            j += 1
                            if isinstance(value, str):
                                values[vname] = value
                except OSError:
                    continue
                keys.append(values)
    except OSError:
        pass
    return keys


def _file_major_version(path: str) -> int | None:
    """The first number of a Windows program's file version, or None."""
    if os.name != "nt" or not path:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        ver = ctypes.WinDLL("version")
        size = ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(path, 0, size, buf):
            return None
        ptr, length = ctypes.c_void_p(), wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)) or not ptr.value:
            return None
        fixed = ctypes.cast(ptr, ctypes.POINTER(wintypes.DWORD * 4)).contents   # VS_FIXEDFILEINFO
        return fixed[2] >> 16 if fixed[0] == 0xFEEF04BD else None
    except (OSError, AttributeError, ValueError):
        return None


def _bluestacks_major_version(exe: str) -> int | None:
    folder = str(Path(exe).parent).rstrip("\\/").lower()
    for values in _bluestacks_registry():
        if values.get("InstallDir", "").rstrip("\\/").lower() == folder:
            m = re.match(r"\s*(\d+)", values.get("Version", ""))
            if m:
                return int(m.group(1))
    return _file_major_version(exe)


def _user_dir(exe: str) -> Path | None:
    """BlueStacks Desktop's per-user folder: %LOCALAPPDATA%\\<install folder name>."""
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / Path(exe).parent.name if base and exe else None


def bluestacks_desktop(exe: str) -> bool:
    """Is this HD-Player.exe BlueStacks Desktop (6 and up) rather than BlueStacks 5 or older?"""
    if not exe:
        return False
    major = _bluestacks_major_version(exe)
    if major is not None:
        return major >= 6
    user = _user_dir(exe)       # version unknown: Desktop is the one with per-user instances
    return bool(user and glob.glob(str(user / "instances" / "*.conf")))


# --------------------------------------------------------------------------- #
# BlueStacks instances
# --------------------------------------------------------------------------- #
def _bluestacks_confs(exe: str = "") -> list[Path]:
    """Every bluestacks.conf on this PC, the one belonging to ``exe``'s install first.

    BlueStacks keeps it in a data folder named like its install folder
    (BlueStacks_nxt, BlueStacks_polar, ...), usually under ProgramData; the
    registry says where when it's somewhere else.
    """
    install = Path(exe).parent if exe else None
    places: list[Path] = []
    for values in _bluestacks_registry():
        for value in ("UserDefinedDir", "DataDir", "LogDir"):
            if values.get(value):
                d = Path(values[value])
                places += [d / "bluestacks.conf", d.parent / "bluestacks.conf"]
    for env in ("ProgramData", "LOCALAPPDATA", "APPDATA"):
        base = os.environ.get(env) or (r"C:\ProgramData" if env == "ProgramData" else "")
        if not base:
            continue
        if install:
            places.append(Path(base) / install.name / "bluestacks.conf")
        places += [Path(p) for p in sorted(glob.glob(os.path.join(base, "*BlueStacks*", "bluestacks.conf")))]
        places += [Path(p) for p in sorted(glob.glob(os.path.join(base, "*BlueStacks*", "*", "bluestacks.conf")))]
    if install:
        places += [install / "bluestacks.conf", install.parent / "bluestacks.conf"]
    seen, found = set(), []
    for p in places:
        key = str(p).lower()
        if key not in seen and p.exists():
            seen.add(key)
            found.append(p)
    if install:      # the data folder named like the install folder wins
        found.sort(key=lambda p: install.name.lower() not in str(p).lower())
    return found


def _read_instances(conf: Path, found: dict[str, dict[str, str]]):
    try:
        text = conf.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return
    for m in re.finditer(r'^bst\.instance\.([^.\s]+)\.(\S+?)\s*=\s*"(.*)"\s*$', text, re.M):
        found.setdefault(m.group(1), {})[m.group(2)] = m.group(3)


def bluestacks_instances(exe: str = "") -> dict[str, dict[str, str]]:
    """{instance name: {setting: value}} read from BlueStacks' own settings.

    BlueStacks Desktop keeps this user's instances in %LOCALAPPDATA%\\<install
    folder>\\instances\\<name>.conf; BlueStacks 5 keeps them in bluestacks.conf.
    When neither has instances, the folders in its Engine folder are used.
    """
    user = _user_dir(exe) if exe else None
    pattern = (str(user / "instances" / "*.conf") if user else
               os.path.join(os.environ.get("LOCALAPPDATA", ""), "*BlueStacks*", "instances", "*.conf"))
    found: dict[str, dict[str, str]] = {}
    if os.environ.get("LOCALAPPDATA"):
        for conf in sorted(glob.glob(pattern)):
            _read_instances(Path(conf), found)
    if found:
        return found
    confs = _bluestacks_confs(exe)
    for conf in confs:
        _read_instances(conf, found)
        if found:
            return found
    for conf in confs:
        engine = conf.parent / "Engine"
        if engine.is_dir():
            names = [d.name for d in engine.iterdir() if d.is_dir() and d.name.lower() not in ("manager", "userdata")]
            if names:
                return {n: {} for n in names}
    return {}


def _instance_in(args: str) -> str:
    m = re.search(r'--instance\s+"?([^"\s]+)"?', args) or re.search(r'--vm="?([^"\s]+)"?', args)
    return m.group(1) if m else ""


def pick_instance(wanted: str, instances: dict) -> str:
    """The instance to use: the one asked for if it exists, else the main one.

    "" when BlueStacks' instance list couldn't be read: then no instance is
    named at all and BlueStacks opens its default one.
    """
    if wanted in instances:
        return wanted
    if not instances:
        return wanted if wanted not in ("", "{instance}", "Pie64") else ""
    # clones are called e.g. Pie64_1; the one without a number is the main instance
    main = [n for n in instances if not re.search(r"_\d+$", n)]
    return (main or sorted(instances))[0]


def _fix_instance(args: str, instance: str) -> str:
    if not instance:      # unknown: leave --instance / --vm out
        args = re.sub(r'--instance\s+"?[^"\s]+"?\s*', "", args)
        return re.sub(r'--vm="?[^"\s]+"?\s*', "", args).strip()
    if "{instance}" in args:
        return args.replace("{instance}", instance)
    args = re.sub(r'(--instance\s+)"?[^"\s]+"?', lambda m: m.group(1) + instance, args)
    return re.sub(r'(--vm=)"?[^"\s]+"?', lambda m: m.group(1) + instance, args)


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
        info = bluestacks_instances(emu.exe)

        def port_of(v: dict) -> str | None:
            return v.get("status.adb_port") or v.get("adb_port")
        if port_of(info.get(instance, {})):
            ports.append(port_of(info[instance]))
        ports += [port_of(v) for v in info.values() if port_of(v)]
        ports += ["5555", "5556", "5565", "5575", "5585", "5595"]
    elif kind(emu) == "mumu":
        ports += ["16384", "7555"]
    else:
        ports += ["5555", "5557"]
    return [f"127.0.0.1:{p}" for p in dict.fromkeys(ports)]


def _devices(adb: str) -> list[str]:
    out = _adb(adb, "devices")
    return [line.split("\t")[0] for line in out.splitlines() if line.endswith("\tdevice")]


def _booted(adb: str, addresses: list[str]) -> str | None:
    """The adb address of an emulator that has finished starting Android, if any."""
    for addr in addresses:
        _adb(adb, "connect", addr, timeout=3)
    # anything adb can see counts, whatever port the emulator picked
    for addr in dict.fromkeys([a for a in addresses if a in _devices(adb)] + _devices(adb)):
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
    log = _Log()
    try:
        return _start(emu, package, extra, status or (lambda _msg: None), cancelled, log)
    except Exception as e:
        log(f"failed: {e}")
        raise
    finally:
        log.save()


def _player_log_ready(exe: str, pid: int) -> bool:
    """BlueStacks Desktop writes "guest ready" to its own log once Android is up."""
    user = _user_dir(exe)
    if not user:
        return False
    for path in glob.glob(str(user / "logs" / f"player-*-{pid}.log")):
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                if "guest ready" in f.read():
                    return True
        except OSError:
            pass
    return False


def _player_log_sizes(exe: str, pid: int) -> dict[str, int]:
    """{log file: current size} of the BlueStacks Desktop window process ``pid``."""
    user = _user_dir(exe)
    sizes = {}
    if user and pid > 0:
        for path in glob.glob(str(user / "logs" / f"player-*-{pid}.log")):
            try:
                sizes[path] = os.path.getsize(path)
            except OSError:
                pass
    return sizes


def _catalog_has(exe: str, instance: str, package: str) -> bool | None:
    """Is ``package`` in BlueStacks Desktop's list of installed apps? None if the list can't be read.

    BlueStacks refreshes AppCache\\bst-polaris-catalog.json from Android each time it starts.
    """
    import json
    user = _user_dir(exe)
    if not user:
        return None
    paths = glob.glob(str(user / "instances" / (instance or "*") / "AppCache" / "bst-polaris-catalog.json"))
    answer = None
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                apps = json.load(f).get("apps")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(apps, dict):
            if package in apps:
                return True
            answer = False
    return answer


def _desktop_opened(exe: str, instance: str, package: str, logs: dict[str, int], log,
                    timeout: float = 10) -> bool:
    """Did BlueStacks Desktop open ``package``? False when it isn't installed.

    BlueStacks writes "play <package>: not in the catalog" to its log when it
    ignores an app that isn't installed, and "LaunchActivity(<package>/..."
    when it opens it. If neither shows up, its list of installed apps decides.
    """
    missing, opened = f"play {package}: not in the catalog", f"LaunchActivity({package}/"
    began = time.time()
    while logs and time.time() - began < timeout:
        time.sleep(0.5)
        for path, start in logs.items():
            try:
                with open(path, encoding="utf-8", errors="ignore") as f:
                    f.seek(start)
                    text = f.read()
            except OSError:
                continue
            if missing in text:
                log("BlueStacks: not in its list of installed apps")
                return False
            if opened in text:
                log("BlueStacks opened the game")
                return True
    has = _catalog_has(exe, instance, package)
    log(f"BlueStacks' log didn't say; installed-apps list: {'unreadable' if has is None else has}")
    return has is not False


def _start(emu, package, extra, say, cancelled, log) -> Launched:
    cwd = str(Path(emu.exe).parent)
    play_args = emu.args
    boot = boot_args(emu)
    instance = ""
    desktop = False
    if kind(emu) == "bluestacks":
        desktop = bluestacks_desktop(emu.exe)
        log(f"BlueStacks edition: {'BlueStacks Desktop (6+)' if desktop else 'BlueStacks 5 or older'}"
            f" (version {_bluestacks_major_version(emu.exe) or 'unknown'})")
        if desktop:
            new_play, new_boot = _desktop_args(play_args, boot)
            if (new_play, new_boot) != (play_args, boot):
                log(f"Desktop command lines used instead of: {play_args!r} / {boot!r}")
            play_args, boot = new_play, new_boot
        log("bluestacks.conf found: " + (", ".join(map(str, _bluestacks_confs(emu.exe))) or "none"))
        instances = bluestacks_instances(emu.exe)
        log("instances: " + (", ".join(instances) or "none found"))
        instance = pick_instance(_instance_in(play_args) or _instance_in(boot) or "{instance}", instances)
        if desktop and not instances.get(instance):
            # only a folder name (e.g. the base image in Engine), not this user's instance: let BlueStacks pick
            instance = ""
        log(f"using instance: {instance or '(default, none named)'}")
        play_args, boot = _fix_instance(play_args, instance), _fix_instance(boot, instance)
        if instance and not desktop and not _instance_in(play_args):
            play_args = f"--instance {instance} {play_args}"

    adb = _find_adb(emu)
    addresses = _adb_addresses(emu, instance)
    own = bluestacks_instances(emu.exe).get(instance, {}) if desktop and instance else {}
    own_port = own.get("status.adb_port") or own.get("adb_port")
    if own_port:
        # Desktop names this instance's own port; trying every usual port only slows each check
        addresses = [f"127.0.0.1:{own_port}"]
    log(f"emulator: {emu.exe}")
    log(f"adb: {adb or 'not found'}; trying {', '.join(addresses)}")
    proc = None
    running = emulator_running(emu)
    log(f"already running: {running}")
    if not running and (boot or kind(emu) == "bluestacks"):
        say(f"Starting {emu.name}...")
        log(f"start: {[emu.exe, *split_args(boot)]}")
        proc = launch([emu.exe, *split_args(boot)], cwd)
        began = time.time()
        addr, adb_ok, how = None, bool(adb), "timed"
        while time.time() - began < BOOT_TIMEOUT and not cancelled():
            time.sleep(2)
            if desktop and _player_log_ready(emu.exe, proc.pid):
                addr = _booted(adb, addresses) if adb_ok else None
                how = f"adb {addr}" if addr else "BlueStacks log"
                break
            if adb_ok:
                addr = _booted(adb, addresses)
                if addr:
                    how = f"adb {addr}"
                    break
                # adb never answered (it's off in the emulator's settings): wait the set time instead
                if time.time() - began > ADB_GRACE and not _devices(adb):
                    log("adb sees no emulator, waiting the start-up time instead")
                    adb_ok = False
            if not adb_ok and time.time() - began >= max(emu.boot_wait, 5):
                break
            if not proc.alive() and not emulator_running(emu):
                raise OSError(f"{emu.name} closed while starting.")
        log(f"ready after {time.time() - began:.0f}s ({how})")
        if cancelled():
            return proc
        time.sleep(1 if how == "timed" else 3)        # let the home screen settle
    else:
        # Desktop opens the game through HD-Player, so it doesn't need adb here
        addr = _booted(adb, addresses) if adb and not desktop else None

    say(f"Opening the game in {emu.name}...")
    if desktop:
        # HD-Player opens the app itself (and hands it to the open BlueStacks, then exits);
        # adb can't, unless ADB is turned on in BlueStacks' settings
        argv = build_command(Emulator(name=emu.name, exe=emu.exe, args=play_args), package=package, extra=extra)
        log(f"open game: {argv}")
        follow = proc or _follow(emu)       # before the helper starts, so it isn't the one followed
        logs = _player_log_sizes(emu.exe, follow.pid)
        launch(argv, cwd)
        if not _desktop_opened(emu.exe, instance, package, logs, log):
            raise OSError(_not_installed(package, emu))
        return follow
    if addr:
        out = _adb(adb, "-s", addr, "shell", "monkey", "-p", package, "-c",
                   "android.intent.category.LAUNCHER", "1", timeout=15)
        log(f"adb open game: {out.strip()[-300:]}")
        if "No activities found" in out or "monkey aborted" in out.lower():
            raise OSError(_not_installed(package, emu))
        if proc is None:
            proc = _follow(emu)
        return proc
    argv = build_command(Emulator(name=emu.name, exe=emu.exe, args=play_args), package=package, extra=extra)
    log(f"open game: {argv}")
    started = launch(argv, cwd)
    return proc or started


def _not_installed(package: str, emu: Emulator) -> str:
    return (f"The game ({package}) isn't installed in {emu.name}. Install it from the "
            "Play Store inside the emulator first.")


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
