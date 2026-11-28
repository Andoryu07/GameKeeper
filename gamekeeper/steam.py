"""Pulls game data from Steam: search, cover art and achievement lists.

Search, cover art and full achievement lists (names, descriptions, icons,
rarity) need no Steam account or API key. Only importing your own unlocks and
playtime needs a Steam Web API key, your SteamID and a public "Game details"
privacy setting.
"""
from __future__ import annotations

import datetime
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
import re
import time
from pathlib import Path

import requests

from .storage import Achievement, AchievementSet, Game, Settings

API = "https://api.steampowered.com"
STORE = "https://store.steampowered.com"
CDN = "https://cdn.akamai.steamstatic.com/steam/apps"
ICONS = "https://cdn.akamai.steamstatic.com/steamcommunity/public/images/apps"
STORE_ASSETS = "https://shared.akamai.steamstatic.com/store_item_assets/"
TIMEOUT = 20

session = requests.Session()
session.headers["User-Agent"] = "GameKeeper/0.1"


class SteamError(Exception):
    pass


def _get(url: str, **params) -> dict:
    try:
        r = session.get(url, params=params, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise SteamError(f"Could not reach Steam: {e}") from e
    if r.status_code == 403:
        raise SteamError("Steam refused the request (403). Check your API key, "
                         "and that your profile's game details are public.")
    if r.status_code != 200:
        raise SteamError(f"Steam returned HTTP {r.status_code} for {url.split('?')[0]}")
    try:
        return r.json()
    except ValueError as e:
        raise SteamError("Steam returned an unexpected response.") from e


# --------------------------------------------------------------------------- #
# Search and artwork
# --------------------------------------------------------------------------- #
def search(term: str) -> list[dict]:
    """Search the Steam store. Returns [{'appid', 'name', 'image'}]."""
    term = term.strip()
    if term.isdigit():  # typed an app id directly
        info = app_details(int(term))
        return [{"appid": int(term), "name": info.get("name", term), "image": info.get("header_image", "")}] if info else []
    data = _get(f"{STORE}/api/storesearch/", term=term, cc="us", l="english")
    return [{"appid": it["id"], "name": it["name"], "image": it.get("tiny_image", "")}
            for it in data.get("items", []) if it.get("type") == "app"]


def app_details(appid: int) -> dict:
    data = _get(f"{STORE}/api/appdetails", appids=appid, filters="basic")
    entry = data.get(str(appid), {})
    return entry.get("data", {}) if entry.get("success") else {}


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


def store_assets(appid: int) -> dict:
    """Artwork file names from Steam's store API.

    Newer games keep artwork under hashed paths (e.g. ``<hash>/library_hero.jpg``)
    that can't be guessed, so ask Steam for the exact names.
    """
    query = json.dumps({"ids": [{"appid": appid}],
                        "context": {"language": "english", "country_code": "US"},
                        "data_request": {"include_assets": True}})
    try:
        data = _get(f"{API}/IStoreBrowseService/GetItems/v1/", input_json=query)
        items = data.get("response", {}).get("store_items", [])
        return items[0].get("assets", {}) if items else {}
    except (SteamError, IndexError, AttributeError):
        return {}


def download_artwork(game: Game, force: bool = False) -> list[str]:
    """Download cover, banner, logo and icon. Returns the kinds downloaded.

    Artwork you set yourself (``game.custom_art``) is never replaced.
    """
    if not game.appid:
        return []
    a = game.appid
    assets = store_assets(a)
    fmt = assets.get("asset_url_format", f"steam/apps/{a}/${{FILENAME}}")

    def asset(*keys: str) -> list[str]:
        return [STORE_ASSETS + fmt.replace("${FILENAME}", assets[k]) for k in keys if assets.get(k)]

    legacy = f"{CDN}/{a}"
    candidates = {
        "cover": asset("library_capsule_2x", "library_capsule")
                 + [f"{legacy}/library_600x900_2x.jpg", f"{legacy}/library_600x900.jpg", f"{legacy}/header.jpg"],
        "hero": asset("library_hero", "library_hero_2x")
                + [f"{legacy}/library_hero.jpg"] + asset("page_background", "raw_page_background"),
        "logo": [f"{STORE_ASSETS}steam/apps/{a}/logo.png", f"{legacy}/logo.png"],
        "icon": ([f"{ICONS}/{a}/{assets['community_icon']}.jpg"] if assets.get("community_icon") else []),
    }
    got = []
    for kind, urls in candidates.items():
        if kind in game.custom_art:
            continue
        dest = game.art_path(kind)
        if dest.exists() and not force:
            continue
        if any(_download(u, dest) for u in urls):
            got.append(kind)
    return got


# --------------------------------------------------------------------------- #
# Achievements
# --------------------------------------------------------------------------- #
def global_percentages(appid: int) -> dict[str, float]:
    try:
        data = _get(f"{API}/ISteamUserStats/GetGlobalAchievementPercentagesForApp/v2/", gameid=appid)
    except SteamError:
        return {}
    return {a["name"]: float(a["percent"])
            for a in data.get("achievementpercentages", {}).get("achievements", [])}


def _icon_file(url: str) -> str:
    """Stable local file name for an icon URL."""
    ext = Path(url.split("?")[0]).suffix or ".jpg"
    return hashlib.sha1(url.encode()).hexdigest()[:16] + ext


def fetch_achievements(game: Game, settings: Settings, progress=None) -> AchievementSet:
    """Download the achievement list (and icons) for a game.

    Keeps any unlocks already recorded, so re-fetching is safe.
    ``progress(done, total)`` is called while icons download.
    """
    if not game.appid:
        raise SteamError("This game isn't linked to a Steam app yet.")

    achset = AchievementSet(game.id)
    old = achset.by_name()
    items: list[Achievement] = []
    icon_jobs: list[tuple[str, Path]] = []

    def add(api_name, name, desc, hidden, icon_url, gray_url, pct):
        icon = _icon_file(icon_url) if icon_url else ""
        gray = _icon_file(gray_url) if gray_url else ""
        if icon:
            icon_jobs.append((icon_url, achset.icons_dir / icon))
        if gray:
            icon_jobs.append((gray_url, achset.icons_dir / gray))
        items.append(Achievement(api_name=api_name, name=name, description=desc, hidden=bool(hidden),
                                 icon=icon, icon_gray=gray, global_percent=pct))

    # 1. Public endpoint used by the Steam store: full data, no key needed.
    try:
        data = _get(f"{API}/IPlayerService/GetGameAchievements/v1/",
                    appid=game.appid, language=settings.language)
        base = f"{ICONS}/{game.appid}"
        for a in data.get("response", {}).get("achievements", []):
            pct = a.get("player_percent_unlocked")
            add(a["internal_name"], a.get("localized_name", ""), a.get("localized_desc", ""),
                a.get("hidden"),
                f"{base}/{a['icon']}" if a.get("icon") else "",
                f"{base}/{a['icon_gray']}" if a.get("icon_gray") else "",
                float(pct) if pct not in (None, "") else None)
    except (SteamError, KeyError, ValueError):
        items.clear()
        icon_jobs.clear()

    # 2. Official Web API schema, if a key is set.
    if not items and settings.steam_api_key:
        percents = global_percentages(game.appid)
        data = _get(f"{API}/ISteamUserStats/GetSchemaForGame/v2/",
                    key=settings.steam_api_key, appid=game.appid, l=settings.language)
        for a in data.get("game", {}).get("availableGameStats", {}).get("achievements", []):
            add(a["name"], a.get("displayName", ""), a.get("description", ""), a.get("hidden"),
                a.get("icon", ""), a.get("icongray", ""), percents.get(a["name"]))

    # 3. Last resort: internal names only. Still enough to track unlocks.
    if not items:
        for name, pct in global_percentages(game.appid).items():
            items.append(Achievement(api_name=name, name=_pretty(name), global_percent=pct))

    if not items:
        raise SteamError("Steam has no achievements listed for this game.")

    # carry over unlock state and exclusions
    for a in items:
        prev = old.get(a.api_name)
        if prev and prev.unlocked:
            a.unlocked, a.unlock_time, a.source = True, prev.unlock_time, prev.source
        if prev and prev.excluded:
            a.excluded = True

    # download icons several at a time; one by one is slow for games with many achievements
    todo = [(u, d) for u, d in icon_jobs if not d.exists()]
    total, done = len(icon_jobs), len(icon_jobs) - len(todo)
    if progress and done:
        progress(done, total)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for _ in as_completed([pool.submit(_download, u, d) for u, d in todo]):
            done += 1
            if progress:
                progress(done, total)

    achset.items = [a for a in items if a.api_name not in set(achset.deleted)]
    achset.fetched_at = int(time.time())
    achset.save()
    return achset


def _pretty(api_name: str) -> str:
    s = re.sub(r"^(ACH(IEVEMENT)?|NEW_ACHIEVEMENT)_?", "", api_name, flags=re.I)
    s = re.sub(r"[_\-]+", " ", s).strip()
    return s.title() if s else api_name


# --------------------------------------------------------------------------- #
# Importing your own Steam progress
# --------------------------------------------------------------------------- #
def resolve_steam_id(settings: Settings) -> str:
    sid = settings.steam_id.strip()
    m = re.search(r"steamcommunity\.com/(id|profiles)/([^/]+)", sid)
    if m:
        sid = m.group(2)
    if sid.isdigit() and len(sid) == 17:
        return sid
    if not settings.steam_api_key:
        raise SteamError("An API key is needed to look up a custom profile name.")
    data = _get(f"{API}/ISteamUser/ResolveVanityURL/v1/", key=settings.steam_api_key, vanityurl=sid)
    resp = data.get("response", {})
    if resp.get("success") != 1:
        raise SteamError(f"Couldn't find a Steam profile called '{sid}'.")
    return resp["steamid"]


def import_progress(game: Game, settings: Settings) -> tuple[list[Achievement], int]:
    """Copy unlocks and playtime from your Steam account.

    Returns (newly unlocked achievements, imported playtime in seconds).
    """
    if not (settings.steam_api_key and settings.steam_id):
        raise SteamError("Set your Steam API key and Steam ID in Settings first.")
    if not game.appid:
        raise SteamError("This game isn't linked to a Steam app yet.")
    sid = resolve_steam_id(settings)
    key = settings.steam_api_key
    new = import_unlocks(game, settings, sid)

    playtime = 0
    data = _get(f"{API}/IPlayerService/GetOwnedGames/v1/", key=key, steamid=sid,
                include_played_free_games=1, **{"appids_filter[0]": game.appid})
    for g in data.get("response", {}).get("games", []):
        if g.get("appid") == game.appid:
            playtime = int(g.get("playtime_forever", 0)) * 60
            if g.get("rtime_last_played") and not game.last_played:
                game.last_played = int(g["rtime_last_played"])
    return new, playtime


def import_unlocks(game: Game, settings: Settings, steamid: str, quiet: bool = False) -> list[Achievement]:
    """Mark achievements you've unlocked on Steam as unlocked here.

    With ``quiet``, games Steam has no achievement stats for just return [].
    """
    achset = AchievementSet(game.id)
    if not achset.items:
        return []
    try:
        data = _get(f"{API}/ISteamUserStats/GetPlayerAchievements/v1/",
                    key=settings.steam_api_key, steamid=steamid, appid=game.appid)
    except SteamError:
        if quiet:
            return []
        raise
    stats = data.get("playerstats", {})
    if not stats.get("success", True):
        if quiet:
            return []
        raise SteamError(stats.get("error", "Steam couldn't return your achievements."))
    new: list[Achievement] = []
    for a in stats.get("achievements", []):
        if a.get("achieved"):
            got = achset.unlock(a["apiname"], a.get("unlocktime") or None, source="steam")
            if got:
                new.append(got)
    if new:
        achset.save()
    return new


def owned_games(settings: Settings) -> list[dict]:
    """Every game on your Steam account.

    Returns [{'appid', 'name', 'playtime' (seconds), 'last_played' (unix time)}],
    most played first. Needs the Web API key, your Steam ID and a public
    "Game details" privacy setting.
    """
    if not (settings.steam_api_key and settings.steam_id):
        raise SteamError("Set your Steam API key and Steam ID in Settings first.")
    sid = resolve_steam_id(settings)
    data = _get(f"{API}/IPlayerService/GetOwnedGames/v1/", key=settings.steam_api_key, steamid=sid,
                include_appinfo=1, include_played_free_games=1)
    games = data.get("response", {}).get("games")
    if games is None:
        raise SteamError("Steam didn't return any games. Check that your profile's "
                         "'Game details' are set to Public.")
    out = [{"appid": int(g["appid"]), "name": g.get("name") or f"App {g['appid']}",
            "playtime": int(g.get("playtime_forever", 0)) * 60,
            "last_played": int(g.get("rtime_last_played") or 0)} for g in games]
    out.sort(key=lambda g: (-g["playtime"], g["name"].lower()))
    return out


# --------------------------------------------------------------------------- #
# Your Steam reviews (text only)
# --------------------------------------------------------------------------- #
class _ReviewTextParser(HTMLParser):
    """Turns the HTML inside <div id="ReviewText"> into plain text."""

    BLOCK = {"div", "p", "blockquote", "ul", "ol", "h1", "h2", "h3", "table", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0          # nesting inside the ReviewText div; 0 = outside
        self.parts: list[str] = []
        self.done = False

    def handle_starttag(self, tag, attrs):
        if self.done:
            return
        if self.depth == 0:
            if tag == "div" and dict(attrs).get("id") == "ReviewText":
                self.depth = 1
            return
        if tag == "div":
            self.depth += 1
        if tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n• ")
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.done or self.depth == 0:
            return
        if tag == "div":
            self.depth -= 1
            if self.depth == 0:
                self.done = True
                return
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.depth and not self.done:
            self.parts.append(data)

    def text(self) -> str:
        raw = "".join(self.parts)
        lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in raw.split("\n")]
        out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
        return out.strip()


def _parse_review_date(page: str) -> int:
    m = re.search(r'class="recommendation_date"[^>]*>\s*(?:Posted|Updated):\s*([^<\n]+?)\s*(?:<|\n)', page)
    if not m:
        return 0
    s = m.group(1).replace("@", "").strip()
    s = re.sub(r"\s+", " ", s)
    for fmt in ("%b %d, %Y %I:%M%p", "%d %b, %Y %I:%M%p", "%B %d, %Y %I:%M%p", "%d %B, %Y %I:%M%p"):
        try:
            return int(datetime.datetime.strptime(s, fmt).timestamp())
        except ValueError:
            pass
    for fmt in ("%b %d %I:%M%p", "%d %b %I:%M%p", "%B %d %I:%M%p", "%d %B %I:%M%p"):   # this year: no year shown
        try:
            d = datetime.datetime.strptime(s, fmt).replace(year=datetime.datetime.now().year)
            return int(d.timestamp())
        except ValueError:
            pass
    return 0


def parse_review_page(page: str) -> tuple[str, int] | None:
    """(review text, posted time) from a Steam review page, or None if there's no review."""
    if 'id="ReviewText"' not in page:
        return None
    p = _ReviewTextParser()
    p.feed(page)
    text = p.text()
    return (text, _parse_review_date(page)) if text else None


def fetch_review(steamid: str, appid: int) -> tuple[str, int] | None:
    """Your review of a game on Steam (text and date), or None if you haven't reviewed it.

    Read from your public profile's review page; Steam has no API for this.
    """
    url = f"https://steamcommunity.com/profiles/{steamid}/recommended/{appid}/"
    try:
        r = session.get(url, params={"l": "english"}, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise SteamError(f"Could not reach Steam: {e}") from e
    if r.status_code != 200 or f"/recommended/{appid}" not in r.url:
        return None          # no review: Steam redirects to your profile instead
    return parse_review_page(r.text)
