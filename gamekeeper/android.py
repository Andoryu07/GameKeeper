"""Android games: name and artwork from Google Play, looked up by package name.

Google Play has no public API, so this reads the game's public store page
(https://play.google.com/store/apps/details?id=<package>) for its name, icon
and a screenshot.
"""
from __future__ import annotations

import html
import re

import requests

from .retroach import compose_cover
from .storage import Game

TIMEOUT = 20
PACKAGE_RE = re.compile(r"^[a-zA-Z][\w]*(\.[a-zA-Z_][\w]*)+$")

session = requests.Session()
session.headers["User-Agent"] = "Mozilla/5.0 GameKeeper/0.1"


class PlayError(Exception):
    pass


def package_from(text: str) -> str:
    """Accept a package name or a Play Store link and return the package name."""
    text = text.strip()
    m = re.search(r"[?&]id=([\w.]+)", text)
    if m:
        text = m.group(1)
    return text if PACKAGE_RE.match(text) else ""


def store_url(package: str) -> str:
    return f"https://play.google.com/store/apps/details?id={package}"


def lookup(package: str) -> dict:
    """{'name', 'developer', 'icon', 'screenshot', 'url'} for an Android app."""
    try:
        r = session.get(store_url(package), params={"hl": "en", "gl": "US"}, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise PlayError(f"Couldn't reach Google Play: {e}") from e
    if r.status_code == 404:
        raise PlayError(f"Google Play has no app called {package}.")
    if r.status_code != 200:
        raise PlayError(f"Google Play returned HTTP {r.status_code}.")
    page = r.text
    title = re.search(r'<meta property="og:title" content="([^"]*)"', page)
    icon = re.search(r'<meta property="og:image" content="([^"]*)"', page)
    dev = re.search(r'href="/store/apps/dev(?:eloper)?\?id=[^"]*"[^>]*><span>([^<]+)</span>', page)
    shots = re.findall(r'<img[^>]+src="(https://play-lh\.googleusercontent\.com/[^"=]+)=[^"]*"[^>]*alt="Screenshot', page)
    if not title:
        raise PlayError("Couldn't read the Google Play page.")
    name = html.unescape(title.group(1)).replace(" - Apps on Google Play", "").strip()
    return {"name": name, "developer": html.unescape(dev.group(1)) if dev else "",
            "icon": html.unescape(icon.group(1)) if icon else "",
            "screenshot": shots[0] + "=w1920-h1080" if shots else "", "url": store_url(package)}


def _download(url: str, dest) -> bool:
    try:
        r = session.get(url, timeout=TIMEOUT)
    except requests.RequestException:
        return False
    if r.status_code != 200 or not r.content:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    return True


def pull_artwork(game: Game, info: dict | None = None) -> dict:
    """Download icon, a cover made from it, and a screenshot banner."""
    info = info or lookup(game.package)
    game.folder.mkdir(parents=True, exist_ok=True)
    icon_big = game.folder / "play_icon.png"
    if info.get("icon"):
        url = re.sub(r"=s\d+.*$|=w\d+.*$", "", info["icon"]) + "=s512"
        if _download(url, icon_big):
            if "icon" not in game.custom_art:
                game.icon_path.write_bytes(icon_big.read_bytes())
            if "cover" not in game.custom_art:
                compose_cover(icon_big, game.cover_path)
    if info.get("screenshot") and "hero" not in game.custom_art:
        _download(info["screenshot"], game.hero_path)
    return info
