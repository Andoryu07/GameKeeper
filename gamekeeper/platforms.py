"""Retro systems, emulator profiles and how games on them are launched.

* SYSTEMS: the consoles GameKeeper knows, with their ROM file types and their
  RetroAchievements console id.
* Emulator profiles (data/emulators.json): which program runs which systems,
  and its command line. ``{rom}`` is replaced by the ROM path and
  ``{package}`` by an Android app's package name.
* rom_hash(): the fingerprint RetroAchievements uses to recognise a ROM.
"""
from __future__ import annotations

import hashlib
import shlex
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .storage import DATA_DIR, _from_dict, read_json, write_json

EMULATORS_FILE = DATA_DIR / "emulators.json"


@dataclass(frozen=True)
class System:
    id: str
    name: str
    short: str                 # shown on covers
    ra_console: int | None     # RetroAchievements console id
    extensions: tuple[str, ...]
    hash: str = "md5"          # how RetroAchievements fingerprints its ROMs (see rom_hash)


SYSTEMS: dict[str, System] = {s.id: s for s in (
    System("nes", "Nintendo Entertainment System", "NES", 7, (".nes", ".unf", ".unif"), "nes"),
    System("fds", "Famicom Disk System", "FDS", 81, (".fds",), "fds"),
    System("snes", "Super Nintendo", "SNES", 3, (".sfc", ".smc", ".swc", ".fig"), "snes"),
    System("n64", "Nintendo 64", "N64", 2, (".z64", ".n64", ".v64"), "n64"),
    System("gb", "Game Boy", "GB", 4, (".gb",)),
    System("gbc", "Game Boy Color", "GBC", 6, (".gbc",)),
    System("gba", "Game Boy Advance", "GBA", 5, (".gba",)),
    System("nds", "Nintendo DS", "NDS", 18, (".nds",), "title"),
    System("3ds", "Nintendo 3DS", "3DS", None, (".3ds", ".cci", ".cia", ".3dsx"), "title"),
    System("gc", "GameCube", "GC", 16, (".gcm", ".rvz", ".gcz", ".ciso"), "title"),
    System("wii", "Wii", "Wii", 19, (".wbfs", ".wad"), "title"),
    System("wiiu", "Wii U", "Wii U", None, (".wua", ".wud", ".wux", ".rpx"), "title"),
    System("switch", "Nintendo Switch", "Switch", None, (".nsp", ".xci"), "title"),
    System("vb", "Virtual Boy", "VB", 28, (".vb", ".vboy")),
    System("ps1", "PlayStation", "PS1", 12, (".cue", ".chd", ".pbp", ".m3u", ".ecm"), "title"),
    System("ps2", "PlayStation 2", "PS2", 21, (".iso", ".cso", ".gz"), "title"),
    System("psp", "PlayStation Portable", "PSP", 41, (".iso", ".cso", ".pbp"), "title"),
    System("ps3", "PlayStation 3", "PS3", None, (".pkg", ".self", ".elf"), "title"),
    System("genesis", "Sega Genesis / Mega Drive", "MD", 1, (".md", ".gen", ".smd", ".bin"), "md5"),
    System("sms", "Sega Master System", "SMS", 11, (".sms",)),
    System("gg", "Sega Game Gear", "GG", 15, (".gg",)),
    System("32x", "Sega 32X", "32X", 10, (".32x",)),
    System("segacd", "Sega CD", "SCD", 9, (".cue", ".chd"), "title"),
    System("saturn", "Sega Saturn", "SAT", 39, (".cue", ".chd"), "title"),
    System("dreamcast", "Dreamcast", "DC", 40, (".gdi", ".cdi", ".chd"), "title"),
    System("pce", "PC Engine / TurboGrafx-16", "PCE", 8, (".pce",), "pce"),
    System("a2600", "Atari 2600", "2600", 25, (".a26",)),
    System("a7800", "Atari 7800", "7800", 51, (".a78",), "a7800"),
    System("lynx", "Atari Lynx", "Lynx", 13, (".lnx",), "lynx"),
    System("ngp", "Neo Geo Pocket", "NGP", 14, (".ngp", ".ngc")),
    System("ws", "WonderSwan", "WS", 53, (".ws", ".wsc")),
    System("coleco", "ColecoVision", "CV", 44, (".col",)),
    System("msx", "MSX", "MSX", 29, (".mx1", ".mx2", ".rom")),
    System("xbox", "Xbox", "Xbox", None, (".xiso",), "title"),
    # arcade romsets (MAME / FinalBurn Neo): a .zip of many chip dumps, named after the game
    # ("dkong.zip"). The name must stay as it is: emulators and RetroAchievements go by it.
    System("arcade", "Arcade", "ARC", 27, (".7z",), "arcade"),
)}

ARCHIVES = (".zip",)


IGNORED_IN_ZIPS = (".txt", ".nfo", ".diz", ".jpg", ".png", ".pdf", ".url", ".htm", ".html")


def is_arcade_set(path: str | Path) -> bool:
    """An arcade romset: a zip of several chip dumps, rather than one game file."""
    p = Path(path)
    if p.suffix.lower() == ".7z":
        return True
    if p.suffix.lower() not in ARCHIVES:
        return False
    try:
        with zipfile.ZipFile(p) as z:
            files = [i.filename for i in z.infolist()
                     if not i.is_dir() and Path(i.filename).suffix.lower() not in IGNORED_IN_ZIPS]
    except (zipfile.BadZipFile, OSError):
        return False
    return len(files) >= 3


def systems_for_file(path: str | Path) -> list[System]:
    """Systems a file could belong to, judged by its extension (zip: by the file inside)."""
    p = Path(path)
    ext = p.suffix.lower()
    if is_arcade_set(p):
        return [SYSTEMS["arcade"]]
    if ext in ARCHIVES:
        inner = _zip_member(p)
        ext = Path(inner).suffix.lower() if inner else ""
    return [s for s in SYSTEMS.values() if ext and ext in s.extensions]


# Folder names people commonly sort ROMs into, used when an extension fits several systems.
ALIASES: dict[str, tuple[str, ...]] = {
    "nes": ("nes", "famicom", "nintendo entertainment system"),
    "snes": ("snes", "super nintendo", "super famicom", "sfc"),
    "n64": ("n64", "nintendo 64"),
    "gb": ("gb", "game boy", "gameboy"),
    "gbc": ("gbc", "game boy color", "gameboy color"),
    "gba": ("gba", "game boy advance", "gameboy advance"),
    "nds": ("nds", "ds", "nintendo ds"),
    "3ds": ("3ds", "nintendo 3ds"),
    "gc": ("gc", "gcn", "ngc", "gamecube"),
    "wii": ("wii",),
    "wiiu": ("wiiu", "wii u"),
    "switch": ("switch", "nintendo switch"),
    "ps1": ("ps1", "psx", "psone", "playstation", "playstation 1"),
    "ps2": ("ps2", "playstation 2"),
    "psp": ("psp", "playstation portable"),
    "ps3": ("ps3", "playstation 3"),
    "genesis": ("genesis", "megadrive", "mega drive", "md"),
    "segacd": ("segacd", "sega cd", "mega cd", "megacd"),
    "saturn": ("saturn", "sega saturn"),
    "dreamcast": ("dreamcast", "dc"),
    "xbox": ("xbox",),
    "arcade": ("arcade", "mame", "fbneo", "fba", "finalburn"),
}


def guess_system(path: str | Path) -> System | None:
    """The most likely system for a ROM: by extension, then by the folders it's in."""
    options = systems_for_file(path)
    if len(options) <= 1:
        return options[0] if options else None
    import re
    for folder in Path(path).parents:
        words = re.sub(r"[_\-.]+", " ", folder.name.lower()).strip()
        for s in options:
            if any(words == a or re.search(rf"\b{re.escape(a)}\b", words) for a in ALIASES.get(s.id, (s.id,))):
                return s
    return options[0]


def find_roms(root: str | Path, skip: set[str] = frozenset()) -> list[Path]:
    """Every ROM under a folder. Track files belonging to a .cue/.gdi/.m3u are left out."""
    import re
    root = Path(root)
    known = {e for s in SYSTEMS.values() for e in s.extensions} | set(ARCHIVES)
    found, parts = [], set()
    for p in sorted(root.rglob("*")):
        ext = p.suffix.lower()
        if not p.is_file() or ext not in known:
            continue
        if ext in (".cue", ".gdi", ".m3u"):
            try:
                text = p.read_text(errors="ignore")[:20000]
            except OSError:
                text = ""
            for ref in re.findall(r'FILE\s+"([^"]+)"', text) + (
                    text.splitlines() if ext == ".m3u" else re.findall(r'\S+\.(?:bin|raw|iso)', text, re.I)):
                parts.add(str((p.parent / ref.strip()).resolve()).lower())
        if ext == ".zip" and not systems_for_file(p):
            continue
        found.append(p)
    return [p for p in found
            if str(p.resolve()).lower() not in parts and str(p).lower() not in skip
            and str(p.resolve()).lower() not in skip]


# --------------------------------------------------------------------------- #
# Emulator profiles
# --------------------------------------------------------------------------- #
@dataclass
class Emulator:
    name: str
    exe: str = ""
    args: str = '"{rom}"'
    systems: list[str] = field(default_factory=list)       # system ids, or ["android"]
    boot_args: str = ""        # Android: command line that only starts the emulator (blank = preset's)
    boot_wait: int = 40        # Android: seconds to wait for start-up when adb isn't available
    ra_warning_off: bool = False   # don't warn that this emulator can't earn RetroAchievements
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    @property
    def is_android(self) -> bool:
        return "android" in self.systems

    @property
    def ready(self) -> bool:
        return bool(self.exe) and Path(self.exe).exists()


# Ready-made command lines for common emulators. The exe path is picked by the user.
PRESETS: list[dict] = [
    {"name": "Dolphin", "exe_hint": "Dolphin.exe", "args": '-b -e "{rom}"', "systems": ["gc", "wii"]},
    {"name": "PCSX2", "exe_hint": "pcsx2-qt.exe", "args": '-batch -- "{rom}"', "systems": ["ps2"]},
    {"name": "DuckStation", "exe_hint": "duckstation-qt-x64-ReleaseLTCG.exe", "args": '-batch -- "{rom}"', "systems": ["ps1"]},
    {"name": "PPSSPP", "exe_hint": "PPSSPPWindows64.exe", "args": '"{rom}"', "systems": ["psp"]},
    {"name": "RPCS3", "exe_hint": "rpcs3.exe", "args": '--no-gui "{rom}"', "systems": ["ps3"]},
    {"name": "mGBA", "exe_hint": "mGBA.exe", "args": '"{rom}"', "systems": ["gb", "gbc", "gba"]},
    {"name": "Snes9x", "exe_hint": "snes9x-x64.exe", "args": '"{rom}"', "systems": ["snes"]},
    {"name": "Mesen", "exe_hint": "Mesen.exe", "args": '"{rom}"', "systems": ["nes", "fds", "snes", "gb", "gbc", "gba", "pce", "sms", "gg", "ws"]},
    {"name": "Project64", "exe_hint": "Project64.exe", "args": '"{rom}"', "systems": ["n64"]},
    {"name": "simple64", "exe_hint": "simple64-gui.exe", "args": '"{rom}"', "systems": ["n64"]},
    {"name": "melonDS", "exe_hint": "melonDS.exe", "args": '"{rom}"', "systems": ["nds"]},
    {"name": "Azahar / Citra", "exe_hint": "azahar.exe", "args": '"{rom}"', "systems": ["3ds"]},
    {"name": "Cemu", "exe_hint": "Cemu.exe", "args": '-g "{rom}"', "systems": ["wiiu"]},
    {"name": "Ryujinx", "exe_hint": "Ryujinx.exe", "args": '"{rom}"', "systems": ["switch"]},
    {"name": "Flycast", "exe_hint": "flycast.exe", "args": '"{rom}"', "systems": ["dreamcast"]},
    {"name": "BizHawk", "exe_hint": "EmuHawk.exe", "args": '"{rom}"',
     "systems": ["nes", "snes", "n64", "gb", "gbc", "gba", "nds", "vb", "ps1", "genesis", "sms", "gg", "32x",
                 "segacd", "saturn", "pce", "a2600", "a7800", "lynx", "ngp", "ws", "coleco", "msx"]},
    {"name": "RetroArch (Genesis Plus GX)", "exe_hint": "retroarch.exe",
     "args": '-L "cores\\genesis_plus_gx_libretro.dll" "{rom}"', "systems": ["genesis", "sms", "gg", "segacd"]},
    {"name": "BlastEm", "exe_hint": "blastem.exe", "args": '"{rom}"', "systems": ["genesis", "sms"]},
    {"name": "RALibretro (Arcade - FinalBurn Neo)", "exe_hint": "RALibretro.exe",
     "args": '--core fbneo_libretro --system 27 --game "{rom}"', "systems": ["arcade"]},
    {"name": "RetroArch (Arcade - FinalBurn Neo)", "exe_hint": "retroarch.exe",
     "args": '-L "cores\\fbneo_libretro.dll" "{rom}"', "systems": ["arcade"]},
    {"name": "Kega Fusion", "exe_hint": "Fusion.exe", "args": '"{rom}"', "systems": ["genesis", "sms", "gg", "32x", "segacd"]},
    {"name": "xemu", "exe_hint": "xemu.exe", "args": '-dvd_path "{rom}"', "systems": ["xbox"]},
    {"name": "BlueStacks", "exe_hint": "HD-Player.exe", "args": '--instance {instance} --cmd launchApp --package "{package}"', "systems": ["android"]},
    {"name": "LDPlayer", "exe_hint": "ldconsole.exe", "args": 'launchex --index 0 --packagename "{package}"', "systems": ["android"]},
    {"name": "MuMu Player", "exe_hint": "MuMuManager.exe", "args": 'control -v 0 app launch -pkg "{package}"', "systems": ["android"]},
    {"name": "Other emulator", "exe_hint": "", "args": '"{rom}"', "systems": []},
]


# Emulators with RetroAchievements built in (matched against the program's file name).
# Achievements are earned by the emulator; GameKeeper only reads them from your account.
RA_EMULATORS = ("dolphin", "pcsx2", "duckstation", "ppsspp", "emuhawk", "bizhawk", "retroarch",
                "ralibretro", "flycast", "rasnes9x", "ranes", "ravba", "rap64", "project64-ra")
NO_RA_EMULATORS = ("blastem", "fusion", "mgba", "snes9x", "mesen", "project64", "simple64", "melonds",
                   "azahar", "citra", "cemu", "ryujinx", "rpcs3", "xemu", "bsnes", "higan", "ares", "fceux",
                   "nestopia", "visualboyadvance", "no$gba", "desmume", "epsxe", "mednafen")


def supports_ra(emu: "Emulator") -> bool | None:
    """Can this emulator earn RetroAchievements? None when GameKeeper doesn't know it."""
    name = Path(emu.exe or emu.name).stem.lower().replace(" ", "")
    if any(n in name for n in RA_EMULATORS):
        return True
    if any(n in name for n in NO_RA_EMULATORS):
        return False
    return None


class Emulators:
    def __init__(self):
        self.items: list[Emulator] = [_from_dict(Emulator, e) for e in read_json(EMULATORS_FILE, [])]

    def save(self):
        write_json(EMULATORS_FILE, [asdict(e) for e in self.items])

    def get(self, emu_id: str) -> Emulator | None:
        return next((e for e in self.items if e.id == emu_id), None)

    def for_system(self, system: str) -> list[Emulator]:
        return [e for e in self.items if system in e.systems]


def split_args(text: str) -> list[str]:
    """Split a command line like a shell would, but keep Windows backslashes.

    shlex's own Windows mode leaves quote marks inside the pieces, which broke
    quoted paths; this treats quotes as grouping and backslashes literally.
    """
    lex = shlex.shlex(text, posix=True)
    lex.whitespace_split = True
    lex.escape = ""
    lex.commenters = ""
    return list(lex)


def build_command(emu: Emulator, rom: str = "", package: str = "", extra: str = "") -> list[str]:
    """The full command to run: [exe, arg, ...] with {rom}/{package} filled in."""
    argv = [emu.exe]
    for token in split_args(emu.args or ""):
        argv.append(token.replace("{rom}", rom).replace("{package}", package))
    argv += split_args(extra) if extra else []
    return argv


# --------------------------------------------------------------------------- #
# RetroAchievements ROM fingerprints
# --------------------------------------------------------------------------- #
def _zip_member(path: Path) -> str | None:
    try:
        with zipfile.ZipFile(path) as z:
            files = [i for i in z.infolist() if not i.is_dir()]
            return max(files, key=lambda i: i.file_size).filename if files else None
    except (zipfile.BadZipFile, OSError):
        return None


def _read_rom(path: Path) -> bytes | None:
    if path.suffix.lower() in ARCHIVES:
        inner = _zip_member(path)
        if not inner:
            return None
        with zipfile.ZipFile(path) as z:
            return z.read(inner)
    if path.stat().st_size > 128 * 1024 * 1024:      # cartridge ROMs are small; skip huge files
        return None
    return path.read_bytes()


def rom_hash(path: str | Path, system: str) -> str | None:
    """The MD5 fingerprint RetroAchievements uses for a ROM, or None.

    Follows RetroAchievements' rules for cartridge systems (copier headers are
    removed, N64 dumps are put in big-endian order first). Disc-based and some
    other systems use more involved fingerprints; for those this returns None
    and the game is matched by its name instead.
    """
    sys = SYSTEMS.get(system)
    if not sys or sys.hash == "title":
        return None
    if sys.hash == "arcade":
        # arcade: RetroAchievements hashes the romset's name ("dkongj"), not its contents
        return hashlib.md5(Path(path).stem.encode()).hexdigest()
    try:
        data = _read_rom(Path(path))
    except OSError:
        return None
    if data is None:
        return None
    method = sys.hash
    if method == "nes" and data[:4] == b"NES\x1a":
        data = data[16:]
    elif method == "fds" and data[:4] == b"FDS\x1a":
        data = data[16:]
    elif method == "snes" and len(data) % 1024 == 512:
        data = data[512:]
    elif method == "pce" and len(data) % 1024 == 512:
        data = data[512:]
    elif method == "lynx" and data[:4] == b"LYNX":
        data = data[64:]
    elif method == "a7800" and data[1:10] == b"ATARI7800":
        data = data[128:]
    elif method == "n64":
        if data[:4] == b"\x37\x80\x40\x12":            # .v64: byte-swapped pairs
            b = bytearray(data)
            b[0::2], b[1::2] = data[1::2], data[0::2]
            data = bytes(b)
        elif data[:4] == b"\x40\x12\x37\x80":          # .n64: little-endian words
            b = bytearray(len(data))
            for i in range(0, len(data) - 3, 4):
                b[i:i + 4] = data[i:i + 4][::-1]
            data = bytes(b)
    return hashlib.md5(data).hexdigest()


def clean_title(filename: str) -> str:
    """'Super Mario World (USA) [!].sfc' -> 'Super Mario World'."""
    import re
    name = Path(filename).stem
    name = re.sub(r"[\(\[][^\)\]]*[\)\]]", "", name)     # (USA), [!], (Rev 1)...
    name = re.sub(r"[_\.]+", " ", name)
    return re.sub(r"\s+", " ", name).strip(" -")


# --------------------------------------------------------------------------- #
# Launching
# --------------------------------------------------------------------------- #
def launch_problem(game, emus: "Emulators | None" = None) -> str | None:
    """Why the game can't be started right now, or None if it can."""
    if game.platform in ("retro", "android"):
        emus = emus or Emulators()
        emu = emus.get(game.emulator)
        what = "ROM" if game.platform == "retro" else "app"
        if game.platform == "retro" and not game.rom_path:
            return "No ROM has been chosen for this game."
        if game.platform == "retro" and not Path(game.rom_path).exists():
            return f"The {what} wasn't found:\n{game.rom_path}"
        if game.platform == "android" and not game.package:
            return "No Android package name is set for this game."
        if emu is None:
            return "No emulator is chosen for this game. Pick one under Edit game."
        if not emu.ready:
            return f"The emulator {emu.name} wasn't found:\n{emu.exe or '(no program chosen)'}"
        return None
    if not game.exe:
        return "This game was added without game files. Use Locate game to point GameKeeper at it."
    if not Path(game.exe).exists():
        return f"The executable wasn't found:\n{game.exe}"
    return None


def launch_command(game, emus: "Emulators | None" = None) -> tuple[list[str], str]:
    """(argv, working folder) to start the game. Call launch_problem() first."""
    if game.platform in ("retro", "android"):
        emu = (emus or Emulators()).get(game.emulator)
        rom = game.rom_path
        if rom and game.system == "arcade":
            # FinalBurn Neo finds the romset's folder by splitting the path at backslashes only;
            # given "C:/Games/dkong.zip" it looks in the emulator's own folders and reports it missing
            rom = str(Path(rom))
        argv = build_command(emu, rom=rom, package=game.package, extra=game.args)
        return argv, str(Path(emu.exe).parent)
    return [game.exe, *split_args(game.args)] if game.args else [game.exe], game.run_dir
