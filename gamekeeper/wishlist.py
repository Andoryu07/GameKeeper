"""The wishlist: games you'd like, with their Steam price and the date added.

Stored in data/wishlist.json, icons in data/wishlist/.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import steam
from .prices import steam_prices
from .storage import DATA_DIR, _from_dict, read_json, write_json

FILE = DATA_DIR / "wishlist.json"
ICONS = DATA_DIR / "wishlist"


@dataclass
class WishItem:
    appid: int
    name: str
    added: int = field(default_factory=lambda: int(time.time()))
    regular: dict = field(default_factory=dict)     # {currency: regular price}
    current: dict = field(default_factory=dict)     # {currency: price right now (sales)}
    discount: int = 0
    free: bool = False
    priced_at: int = 0
    notes: str = ""

    @property
    def icon_path(self) -> Path:
        return ICONS / f"{self.appid}.jpg"

    @property
    def store_url(self) -> str:
        return f"https://store.steampowered.com/app/{self.appid}/"


class Wishlist:
    def __init__(self):
        data = read_json(FILE, {})
        self.items: list[WishItem] = [_from_dict(WishItem, x) for x in data.get("items", [])]

    def save(self):
        write_json(FILE, {"items": [asdict(i) for i in self.items]})

    def get(self, appid: int) -> WishItem | None:
        return next((i for i in self.items if i.appid == appid), None)

    def add(self, appid: int, name: str) -> WishItem | None:
        if self.get(appid):
            return None
        item = WishItem(appid=appid, name=name)
        self.items.append(item)
        self.save()
        return item

    def remove(self, appid: int):
        self.items = [i for i in self.items if i.appid != appid]
        self.save()
        try:
            (ICONS / f"{appid}.jpg").unlink(missing_ok=True)
        except OSError:
            pass


def fetch_details(item: WishItem) -> WishItem:
    """Download the price and icon (slow: run in the background)."""
    p = steam_prices(item.appid)
    item.regular, item.current = p["regular"], p["current"]
    item.discount, item.free = p["discount"], p["free"]
    item.priced_at = int(time.time())
    if not item.icon_path.exists():
        assets = steam.store_assets(item.appid)
        ICONS.mkdir(parents=True, exist_ok=True)
        urls = []
        if assets.get("community_icon"):
            urls.append(f"{steam.ICONS}/{item.appid}/{assets['community_icon']}.jpg")
        urls.append(f"{steam.CDN}/{item.appid}/capsule_231x87.jpg")
        for u in urls:
            if steam._download(u, item.icon_path):
                break
    return item
