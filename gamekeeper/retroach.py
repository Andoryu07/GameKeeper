"""RetroAchievements (retroachievements.org): retro game data and your unlocks.

Uses the official web API, which needs your RA username and web API key
(retroachievements.org -> Settings -> Keys). Gives GameKeeper:

* recognising ROMs: each console's game list includes the ROM fingerprints
  RA supports (see platforms.rom_hash); disc games are matched by name,
* names, box art, title/in-game screenshots and icons,
* achievement lists with icons, points and how many players have each,
* your unlocks: emulators with RetroAchievements built in (Dolphin, PCSX2,
  DuckStation, PPSSPP...) report them to RA while you play, and GameKeeper
  picks them up from there.
"""
from __future__ import annotations

import datetime as dt
import difflib
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from .platforms import SYSTEMS, clean_title, rom_hash
from .storage import DATA_DIR, Achievement, AchievementSet, Game, Settings, read_json, write_json

API = "https://retroachievements.org/API"
MEDIA = "https://media.retroachievements.org"
CACHE = DATA_DIR / "ra"
LIST_MAX_AGE = 7 * 24 * 3600
POLL_SECONDS = 30          # how often unlocks are checked while playing
FULL_EVERY = 300           # ...and how often the game's whole list is re-read on top of that
LOG_FILE = DATA_DIR / "logs" / "retroachievements.log"
TIMEOUT = 25

session = requests.Session()
session.headers["User-Agent"] = "GameKeeper/0.1"


class RAError(Exception):
    pass


def _get(endpoint: str, settings: Settings, **params):
    if not (settings.ra_username and settings.ra_api_key):
        raise RAError("Add your RetroAchievements username and web API key in Settings first.")
    params = {"y": settings.ra_api_key, "z": settings.ra_username, **params}
    try:
        r = session.get(f"{API}/{endpoint}.php", params=params, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise RAError(f"Couldn't reach RetroAchievements: {e}") from e
    if r.status_code == 401:
        raise RAError("RetroAchievements didn't accept your username / web API key.")
    if r.status_code == 429:
        raise RAError("RetroAchievements is limiting requests right now; try again in a minute.")
    if r.status_code != 200:
        raise RAError(f"RetroAchievements returned HTTP {r.status_code}.")
    try:
        return r.json()
    except ValueError as e:
        raise RAError("RetroAchievements sent an unexpected reply.") from e


# --------------------------------------------------------------------------- #
# Recognising games
# --------------------------------------------------------------------------- #
def game_list(console: int, settings: Settings) -> list[dict]:
    """All games for a console that have achievements, with ROM fingerprints (cached a week)."""
    path = CACHE / f"games_{console}.json"
    cached = read_json(path, {})
    if cached.get("games") and time.time() - cached.get("fetched", 0) < LIST_MAX_AGE:
        return cached["games"]
    games = _get("API_GetGameList", settings, i=console, h=1, f=1)
    if not isinstance(games, list):
        raise RAError("RetroAchievements returned an unexpected game list.")
    slim = [{"id": g["ID"], "title": g.get("Title", ""), "icon": g.get("ImageIcon", ""),
             "achievements": g.get("NumAchievements", 0), "hashes": [h.lower() for h in g.get("Hashes") or []]}
            for g in games]
    write_json(path, {"fetched": int(time.time()), "games": slim})
    return slim


def _norm(title: str) -> str:
    import re
    t = title.lower().replace("&", "and")
    t = re.sub(r",\s*the\b", "", t)          # "Legend of Zelda, The: ..." -> "Legend of Zelda: ..."
    for ch in ":-_'!.,?":
        t = t.replace(ch, " ")
    return " ".join(w for w in t.split() if w not in ("the", "a"))


def match_rom(path: str, system: str, settings: Settings) -> dict | None:
    """Find the RA game for a ROM: {'id', 'title', 'icon', 'by': 'fingerprint'|'name'} or None."""
    sys = SYSTEMS.get(system)
    if not sys or not sys.ra_console:
        return None
    games = game_list(sys.ra_console, settings)
    h = rom_hash(path, system)
    if h:
        for g in games:
            if h in g["hashes"]:
                return {**g, "by": "fingerprint"}
    return match_title(clean_title(Path(path).name), games)


def match_title(title: str, games: list[dict], cutoff: float = 0.86) -> dict | None:
    want = _norm(title)
    if not want:
        return None
    best, score = None, 0.0
    for g in games:
        if g["title"].startswith("~"):          # hacks, homebrew, prototypes, test kits
            continue
        have = _norm(g["title"])
        s = difflib.SequenceMatcher(None, want, have).ratio()
        shorter, longer = sorted((want, have), key=len)
        if len(shorter) >= 10 and shorter in longer:      # "zelda link to past" in "legend of zelda link to past"
            s = max(s, 0.9 + 0.09 * len(shorter) / len(longer))
        if s > score:
            best, score = g, s
    return {**best, "by": "name"} if best and score >= cutoff else None


def search(system: str, text: str, settings: Settings, limit: int = 25) -> list[dict]:
    """Games on a system whose title contains the text (for picking by hand)."""
    sys = SYSTEMS.get(system)
    if not sys or not sys.ra_console:
        return []
    q = _norm(text)
    games = game_list(sys.ra_console, settings)
    hits = [g for g in games if q in _norm(g["title"])] if q else games
    return sorted(hits, key=lambda g: (g["title"].startswith("~"), g["title"].lower()))[:limit]


# --------------------------------------------------------------------------- #
# Game data, artwork and achievements
# --------------------------------------------------------------------------- #
def game_info(ra_id: int, settings: Settings) -> dict:
    data = _get("API_GetGameInfoAndUserProgress", settings, u=settings.ra_username, g=ra_id)
    if not isinstance(data, dict) or not data.get("Title"):
        raise RAError("RetroAchievements doesn't know this game.")
    return data


def _ts(value: str | None) -> int:
    if not value:
        return 0
    try:
        return int(dt.datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp())
    except ValueError:
        return 0


def _download(url: str, dest: Path) -> bool:
    try:
        r = session.get(url, timeout=TIMEOUT)
    except requests.RequestException:
        return False
    if r.status_code != 200 or not r.content or not r.headers.get("content-type", "").startswith("image"):
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    return True


def compose_cover(src: Path, dest: Path, w: int = 600, h: int = 900) -> bool:
    """Box art comes in all shapes; place it on a blurred copy of itself as a 2:3 cover."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    img = QImage(str(src))
    if img.isNull():
        return False
    out = QImage(w, h, QImage.Format_RGB32)
    p = QPainter(out)
    # cheap blur: shrink a lot, then stretch back up smoothly
    bg = img.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    bg = bg.copy((bg.width() - w) // 2, (bg.height() - h) // 2, w, h)
    bg = bg.scaled(w // 24, h // 24, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    bg = bg.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    p.drawImage(0, 0, bg)
    p.fillRect(out.rect(), QColor(10, 14, 20, 120))
    fg = img.scaled(int(w * 0.9), int(h * 0.9), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    p.drawImage(QRectF((w - fg.width()) / 2, (h - fg.height()) / 2, fg.width(), fg.height()), fg)
    p.end()
    dest.parent.mkdir(parents=True, exist_ok=True)
    return out.save(str(dest), "JPG", 92)


def pull_game(game: Game, settings: Settings, progress=None) -> AchievementSet:
    """Download artwork and the achievement list (with your unlocks) for a retro game."""
    if not game.ra_game_id:
        raise RAError("This game isn't linked to RetroAchievements yet.")
    info = game_info(game.ra_game_id, settings)
    game.folder.mkdir(parents=True, exist_ok=True)

    # artwork (your own artwork is never replaced)
    tmp = game.folder / "ra_boxart.png"
    if "cover" not in game.custom_art and info.get("ImageBoxArt") and _download(MEDIA + info["ImageBoxArt"], tmp):
        compose_cover(tmp, game.cover_path)
    if "hero" not in game.custom_art:
        for key in ("ImageIngame", "ImageTitle"):
            if info.get(key) and _download(MEDIA + info[key], game.hero_path):
                break
    if "icon" not in game.custom_art and info.get("ImageIcon"):
        _download(MEDIA + info["ImageIcon"], game.icon_path)

    # achievements
    achset = AchievementSet(game.id)
    old = achset.by_name()
    players = max(int(info.get("NumDistinctPlayers") or info.get("NumDistinctPlayersCasual") or 0), 1)
    items, jobs = [], []
    raw = info.get("Achievements") or {}
    for a in sorted(raw.values(), key=lambda a: (a.get("DisplayOrder", 0), a.get("ID", 0))):
        badge = a.get("BadgeName", "")
        icon, gray = (f"ra_{badge}.png", f"ra_{badge}_lock.png") if badge else ("", "")
        if badge:
            jobs += [(f"{MEDIA}/Badge/{badge}.png", achset.icons_dir / icon),
                     (f"{MEDIA}/Badge/{badge}_lock.png", achset.icons_dir / gray)]
        earned = _ts(a.get("DateEarnedHardcore")) or _ts(a.get("DateEarned"))
        ach = Achievement(api_name=str(a["ID"]), name=a.get("Title", ""), description=a.get("Description", ""),
                          icon=icon, icon_gray=gray,
                          global_percent=round(100.0 * int(a.get("NumAwarded") or 0) / players, 1))
        prev = old.get(ach.api_name)
        if earned:
            ach.unlocked, ach.unlock_time, ach.source = True, earned, "retroachievements"
        elif prev and prev.unlocked:
            ach.unlocked, ach.unlock_time, ach.source = True, prev.unlock_time, prev.source
        if prev and prev.excluded:
            ach.excluded = True
        if ach.api_name not in set(achset.deleted):
            items.append(ach)
    todo = [(u, d) for u, d in jobs if not d.exists()]
    done = len(jobs) - len(todo)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for ok in pool.map(lambda j: _download(*j), todo):
            done += 1
            if progress:
                progress(done, len(jobs))
    achset.items = items
    achset.fetched_at = int(time.time())
    achset.save()
    return achset


# --------------------------------------------------------------------------- #
# Unlocks while playing (polled, at most once a minute per game)
# --------------------------------------------------------------------------- #
_cache: dict[int, tuple[float, dict[str, int]]] = {}
_lock = threading.Lock()


def _log(msg: str):
    """A short running log of unlock checks, for working out why something didn't unlock."""
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 200_000:
            LOG_FILE.write_text("", encoding="utf-8")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def recent(settings: Settings, minutes: int = 60) -> list[dict]:
    """Your latest RetroAchievements unlocks, in any game (newest first)."""
    data = _get("API_GetUserRecentAchievements", settings, u=settings.ra_username, m=minutes)
    return data if isinstance(data, list) else []


# game id -> {other game id: (title, [achievement titles])}: unlocks earned in a different
# RetroAchievements game while this one was being played (it's probably linked to the wrong game)
_elsewhere: dict[int, dict[int, tuple[str, list[str]]]] = {}
_full: dict[int, float] = {}


def unlocks(game: Game, settings: Settings, force: bool = False) -> dict[str, int]:
    """{achievement id: unlock time} for your RA unlocks in this game.

    The game's full list is read now and then; in between, your recent unlocks
    are checked, which is quicker and also shows unlocks landing in another game.
    """
    if not (game.ra_game_id and settings.ra_username and settings.ra_api_key):
        return {}
    gid = game.ra_game_id
    with _lock:
        hit = _cache.get(gid)
        if hit and not force and time.time() - hit[0] < POLL_SECONDS:
            return dict(hit[1])
    found = dict(hit[1]) if hit else {}
    try:
        if force or not hit or time.time() - _full.get(gid, 0) >= FULL_EVERY:
            info = game_info(gid, settings)
            for a in (info.get("Achievements") or {}).values():
                t = _ts(a.get("DateEarnedHardcore")) or _ts(a.get("DateEarned"))
                if t:
                    found[str(a["ID"])] = t
            _full[gid] = time.time()
            _log(f"{game.name} (#{gid}): {len(found)} unlocked of {len(info.get('Achievements') or {})}")
        for a in recent(settings, 60):
            t, other = _ts(a.get("Date")), int(a.get("GameID") or 0)
            if other == gid:
                if str(a.get("AchievementID")) not in found:
                    _log(f"{game.name}: new unlock {a.get('Title')!r}")
                found.setdefault(str(a.get("AchievementID")), t)
            elif other and t >= _session_start.get(gid, time.time()):
                seen = _elsewhere.setdefault(gid, {}).setdefault(other, (a.get("GameTitle", ""), []))
                if a.get("Title") not in seen[1]:
                    seen[1].append(a.get("Title", ""))
                    _log(f"{game.name} is linked to #{gid}, but {a.get('Title')!r} was unlocked in "
                         f"{a.get('GameTitle')!r} (#{other})")
    except RAError as e:
        _log(f"{game.name}: check failed: {e}")
        if not hit:
            return found
    with _lock:
        _cache[gid] = (time.time(), found)
    return found


_session_start: dict[int, float] = {}


def session_started(game: Game):
    """Call when a game starts: unlocks in other games from now on are reported."""
    if game.ra_game_id:
        _session_start[game.ra_game_id] = time.time() - 60
        _elsewhere.pop(game.ra_game_id, None)
        _log(f"--- playing {game.name} (#{game.ra_game_id})")


def unlocked_elsewhere(game: Game) -> dict[int, tuple[str, list[str]]]:
    """Unlocks earned in other RetroAchievements games while this one was played."""
    return dict(_elsewhere.get(game.ra_game_id or 0, {}))
