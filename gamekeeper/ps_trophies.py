"""Trophies earned in PlayStation emulators: RPCS3 (PS3) and shadPS4 (PS4).

Both keep each game's trophies on disk, so GameKeeper can read them:

RPCS3:   <rpcs3>/dev_hdd0/home/<user>/trophy/<NPWR...>/
           TROPCONF.SFM   XML: the trophies (id, grade, name, description)
           TROPUSR.DAT    binary: which are unlocked, and when
           TROP000.PNG... icons
shadPS4: <shadPS4>/user/home/<user>/trophy/<NPWR...>.xml
           XML: the trophies; unlocked ones have unlockstate="true" timestamp="<unix seconds>"
         <shadPS4>/user/trophy/<NPWR...>/Xml/TROP.XML and .../Icons/TROP000.PNG
         (older versions: <shadPS4>/user/game_data/<title>/TrophyFiles/trophy00/Xml/TROP.XML)

A game is linked to its trophy set by the title in the files (matched against the
game's name) or, failing that, by the set whose files change while the game is played.
Trophies are matched to the game's achievement list by name.
"""
from __future__ import annotations

import difflib
import re
import struct
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .storage import AchievementSet, Game

GRADES = {"P": "platinum", "G": "gold", "S": "silver", "B": "bronze"}
TROPUSR_MAGIC = 0x818F54AD
EPOCH_TICKS = 62135596800          # seconds from 0001-01-01 to 1970-01-01 (RPCS3 counts from year 1)


@dataclass
class Trophy:
    id: int
    name: str
    detail: str = ""
    grade: str = ""
    hidden: bool = False
    unlocked: bool = False
    time: int = 0
    icon: str = ""                 # path to its icon, if there is one


@dataclass
class TrophySet:
    emulator: str                  # "rpcs3" | "shadps4"
    id: str                        # NPWRxxxxx_00 (or the game's folder name for old shadPS4)
    title: str
    conf: Path                     # names and grades
    state: Path                    # unlocks (RPCS3: TROPUSR.DAT; shadPS4: the save XML)
    icons: Path
    trophies: list[Trophy] = field(default_factory=list)

    @property
    def mtime(self) -> float:
        try:
            return self.state.stat().st_mtime
        except OSError:
            return 0.0


# --------------------------------------------------------------------------- #
# which emulator
# --------------------------------------------------------------------------- #
def emulator_kind(exe: str | Path) -> str:
    name = Path(exe).stem.lower() if exe else ""
    if name.startswith("rpcs3"):
        return "rpcs3"
    if "shadps4" in name:
        return "shadps4"
    return ""


def emulator_dir(game: Game) -> tuple[str, Path] | None:
    """(kind, folder) of the PlayStation emulator this game is played in, if any."""
    candidates = []
    if game.trophy_dir:
        candidates.append(Path(game.trophy_dir))
    if game.platform in ("retro", "android") and game.emulator:
        from .platforms import Emulators
        emu = Emulators().get(game.emulator)
        if emu and emu.exe:
            candidates.append(Path(emu.exe))
    if game.exe:
        candidates.append(Path(game.exe))
    for c in candidates:
        folder = c if c.is_dir() else c.parent
        kind = emulator_kind(c) if c.suffix else ""
        if not kind:      # a folder: work out which by what's inside
            kind = ("rpcs3" if (folder / "dev_hdd0").is_dir() else
                    "shadps4" if (folder / "user" / "home").is_dir() or (folder / "user" / "game_data").is_dir()
                    else "")
        if kind:
            return kind, folder
    return None


# --------------------------------------------------------------------------- #
# reading
# --------------------------------------------------------------------------- #
def _xml_root(path: Path) -> ET.Element | None:
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return None
    start = text.find("<")
    if start < 0:
        return None
    try:
        root = ET.fromstring(text[start:].lstrip("\ufeff"))
    except ET.ParseError:
        return None
    return root if root.tag == "trophyconf" else root.find(".//trophyconf")


def _conf_trophies(root: ET.Element, icons: Path) -> list[Trophy]:
    out = []
    for n in root.iter("trophy"):
        try:
            tid = int(n.get("id", "-1"))
        except ValueError:
            continue
        icon = icons / f"TROP{tid:03d}.PNG"
        out.append(Trophy(id=tid, name=(n.findtext("name") or "").strip(), detail=(n.findtext("detail") or "").strip(),
                          grade=GRADES.get((n.get("ttype") or " ")[0].upper(), ""),
                          hidden=(n.get("hidden") or "").lower() == "yes",
                          icon=str(icon) if icon.exists() else ""))
    return out


def _title(root: ET.Element | None) -> str:
    return (root.findtext("title-name") or "").strip() if root is not None else ""


def _rpcs3_unlocks(path: Path) -> dict[int, int]:
    """{trophy id: unix time} from RPCS3's TROPUSR.DAT."""
    try:
        data = path.read_bytes()
    except OSError:
        return {}
    if len(data) < 0x30 or struct.unpack_from(">I", data, 0)[0] != TROPUSR_MAGIC:
        return {}
    tables = struct.unpack_from(">I", data, 8)[0]
    found = {}
    for t in range(min(tables, 16)):
        pos = 0x30 + t * 32
        if pos + 32 > len(data):
            break
        ttype, _size, _unk, count, offset = struct.unpack_from(">IIIIQ", data, pos)
        if ttype != 6:
            continue
        for i in range(count):
            e = offset + i * 112                 # entry header (16) + contents (96)
            if e + 40 > len(data):
                break
            tid, state = struct.unpack_from(">II", data, e + 16)
            ts1, ts2 = struct.unpack_from(">QQ", data, e + 24)
            if state:
                unix = (ts2 or ts1) // 1_000_000 - EPOCH_TICKS
                found[tid] = unix if 946684800 < unix < 4102444800 else int(path.stat().st_mtime)
    return found


def _shadps4_unlocks(root: ET.Element | None) -> dict[int, int]:
    found = {}
    if root is None:
        return found
    for n in root.iter("trophy"):
        if (n.get("unlockstate") or "").lower() == "true":
            try:
                tid = int(n.get("id", "-1"))
                ts = int(n.get("timestamp") or 0)
            except ValueError:
                continue
            found[tid] = ts if 946684800 < ts < 4102444800 else int(time.time())
    return found


_sets_cache: dict[str, tuple[float, list[TrophySet]]] = {}
SETS_MAX_AGE = 30          # seconds; this is asked every couple of seconds while playing


def trophy_sets(kind: str, folder: Path, fresh: bool = False) -> list[TrophySet]:
    """Every game's trophy set the emulator has (without reading the unlocks yet)."""
    key = f"{kind}:{folder}"
    hit = _sets_cache.get(key)
    if hit and not fresh and time.time() - hit[0] < SETS_MAX_AGE:
        return [TrophySet(s.emulator, s.id, s.title, s.conf, s.state, s.icons) for s in hit[1]]
    sets = _scan(kind, folder)
    _sets_cache[key] = (time.time(), sets)
    return [TrophySet(s.emulator, s.id, s.title, s.conf, s.state, s.icons) for s in sets]


def _scan(kind: str, folder: Path) -> list[TrophySet]:
    sets = []
    if kind == "rpcs3":
        for conf in sorted(folder.glob("dev_hdd0/home/*/trophy/*/TROPCONF.SFM")):
            sets.append(TrophySet("rpcs3", conf.parent.name, _title(_xml_root(conf)), conf,
                                  conf.parent / "TROPUSR.DAT", conf.parent))
    elif kind == "shadps4":
        user = folder / "user"
        for save in sorted(user.glob("home/*/trophy/*.xml")):
            base = user / "trophy" / save.stem
            conf = next((p for p in (base / "Xml" / "TROP_01.XML", base / "Xml" / "TROP.XML") if p.exists()), save)
            sets.append(TrophySet("shadps4", save.stem, _title(_xml_root(conf)) or _title(_xml_root(save)), conf,
                                  save, base / "Icons"))
        for conf in sorted(user.glob("game_data/*/TrophyFiles/*/Xml/TROP.XML")):      # older shadPS4
            game_dir = conf.parents[3].name
            if not any(s.title and s.title == _title(_xml_root(conf)) for s in sets):
                sets.append(TrophySet("shadps4", game_dir, _title(_xml_root(conf)), conf, conf,
                                      conf.parent.parent / "Icons"))
    return sets


def read_set(ts: TrophySet) -> TrophySet:
    """Fill in the set's trophies, with what's unlocked."""
    root = _xml_root(ts.conf)
    ts.trophies = _conf_trophies(root, ts.icons) if root is not None else []
    unlocked = _rpcs3_unlocks(ts.state) if ts.emulator == "rpcs3" else _shadps4_unlocks(_xml_root(ts.state))
    if not ts.trophies and ts.emulator == "shadps4":      # names only in the save file
        save_root = _xml_root(ts.state)
        ts.trophies = _conf_trophies(save_root, ts.icons) if save_root is not None else []
    for t in ts.trophies:
        if t.id in unlocked:
            t.unlocked, t.time = True, unlocked[t.id]
    return ts


# --------------------------------------------------------------------------- #
# linking a game to its set, and its trophies to the game's list
# --------------------------------------------------------------------------- #
def _norm(text: str) -> str:
    text = text.lower().replace("\u2019", "'").replace("&", "and")
    text = re.sub(r"[\u2122\u00ae\u00a9]", "", text)                 # (TM) (R) (C)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def find_set(game: Game, sets: list[TrophySet]) -> TrophySet | None:
    if game.trophy_set:
        return next((s for s in sets if s.id == game.trophy_set), None)
    want = _norm(game.name)
    best, score = None, 0.0
    for s in sets:
        if not s.title:
            continue
        have = _norm(s.title)
        r = 1.0 if have == want else difflib.SequenceMatcher(None, want, have).ratio()
        if r > score:
            best, score = s, r
    return best if score >= 0.85 else None


def changed_since(game: Game, since: float) -> TrophySet | None:
    """The set whose unlocks changed after ``since`` (the game that was just played)."""
    where = emulator_dir(game)
    if not where:
        return None
    sets = [s for s in trophy_sets(*where, fresh=True) if s.mtime >= since]
    return max(sets, key=lambda s: s.mtime, default=None)


_cache: dict[str, tuple[float, dict[str, int]]] = {}


def game_set(game: Game) -> TrophySet | None:
    where = emulator_dir(game)
    if not where:
        return None
    return find_set(game, trophy_sets(*where))


def unlocks(game: Game) -> dict[str, int]:
    """{api name in the game's list: unlock time} for trophies unlocked in the emulator."""
    ts = game_set(game)
    if ts is None:
        return {}
    key = f"{game.id}:{ts.state}"
    hit = _cache.get(key)
    if hit and hit[0] == ts.mtime:
        return dict(hit[1])
    read_set(ts)
    achset = AchievementSet(game.id)
    by_ext = {a.ext_id: a for a in achset.items if a.ext_id}
    by_name = {_norm(a.name): a for a in achset.items}
    found = {}
    for t in ts.trophies:
        if not t.unlocked:
            continue
        a = by_ext.get(f"trophy:{ts.id}:{t.id}") or by_name.get(_norm(t.name))
        if a is not None:
            found[a.api_name] = t.time
    _cache[key] = (ts.mtime, found)
    return found


def entries(ts: TrophySet) -> list[dict]:
    """The set as an importable list (the same shape as an Exophase import)."""
    read_set(ts)
    return [{"name": t.name, "description": t.detail, "percent": None, "grade": t.grade,
             "ext_id": f"trophy:{ts.id}:{t.id}", "icon_file": t.icon, "hidden": t.hidden}
            for t in ts.trophies if t.name]


def describe(game: Game) -> str:
    where = emulator_dir(game)
    if not where:
        return ""
    return {"rpcs3": "RPCS3 trophies", "shadps4": "shadPS4 trophies"}[where[0]]
