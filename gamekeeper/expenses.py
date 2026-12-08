"""Expenses: what the games you didn't buy would have cost.

You pick games and/or whole collections. Each counted game is valued at its
key-shop historical low from gg.deals (key shops sell Steam keys), so free
giveaways and sales on Epic, GOG and other stores don't count. Games no key
shop sells fall back to their current Steam store price. The price is fetched
once when the game is first counted and then frozen, together with its USD
and CZK equivalent at that day's exchange rate. Prices never change afterwards
unless you re-fetch or edit them yourself.

Stored in data/expenses.json.
"""
from __future__ import annotations

import time

from .prices import CURRENCIES, PriceError, eur_rates, from_eur, historical_lows, steam_prices
from .storage import DATA_DIR, Game, Library, read_json, write_json

FILE = DATA_DIR / "expenses.json"


class Expenses:
    def __init__(self):
        data = read_json(FILE, {})
        self.collections: list[str] = data.get("collections", [])
        self.game_ids: list[str] = data.get("games", [])
        self.currency: str = data.get("currency", "EUR")
        # game id -> {"EUR": x, "USD": y, "CZK": z, "added": ts, "source": "...", "url": "..."}
        self.prices: dict[str, dict] = data.get("prices", {})

    def save(self):
        write_json(FILE, {"collections": self.collections, "games": self.game_ids,
                          "currency": self.currency, "prices": self.prices})

    # -- what counts --------------------------------------------------------
    def counted(self, library: Library) -> list[Game]:
        """Selected games plus every game in a selected collection (no duplicates)."""
        chosen = set(self.game_ids)
        out = []
        for g in library.games:
            if g.id in chosen or any(c in self.collections for c in g.categories):
                out.append(g)
        return sorted(out, key=lambda g: g.name.lower())

    def missing_prices(self, library: Library) -> list[Game]:
        return [g for g in self.counted(library) if g.id not in self.prices]

    def total(self, library: Library, currency: str | None = None) -> tuple[float, int, int]:
        """(total, games priced, games without a price) in the given currency."""
        cur = currency or self.currency
        total, priced, unpriced = 0.0, 0, 0
        for g in self.counted(library):
            p = self.prices.get(g.id, {}).get(cur)
            if p is None:
                unpriced += 1
            else:
                total += p
                priced += 1
        return total, priced, unpriced

    # -- prices -------------------------------------------------------------
    def set_manual(self, game: Game, eur: float):
        rates = eur_rates()
        self.prices[game.id] = {**from_eur(eur, rates), "added": int(time.time()), "source": "manual"}

    def fetch_missing(self, library: Library, api_key: str, games: list[Game] | None = None) -> dict:
        """Look up historical lows for counted games that have no price yet.

        Returns {'priced': n, 'not_found': [names], 'no_steam': [names]}.
        """
        todo = games if games is not None else self.missing_prices(library)
        steam_games = [g for g in todo if g.appid]
        result = {"priced": 0, "not_found": [], "no_steam": [g.name for g in todo if not g.appid]}
        if not steam_games:
            return result
        lows = historical_lows([g.appid for g in steam_games], api_key)
        rates = eur_rates()
        now = int(time.time())
        for g in steam_games:
            info = lows.get(g.appid) or {}
            eur = info.get("keyshops")           # Steam keys only; official-store lows include Epic/GOG
            source, url = "Key-shop historical low (gg.deals)", info.get("url", "")
            if eur is not None and info.get("currency", "EUR") != "EUR":
                rate = rates.get(info["currency"])      # gg.deals answered in another currency
                eur = eur / rate if rate else None
            if eur is None:
                steam = steam_prices(g.appid)
                eur = steam["current"].get("EUR")
                source, url = "Steam store price (no key-shop low)", f"https://store.steampowered.com/app/{g.appid}/"
                if steam["free"]:
                    eur, source = 0.0, "Free on Steam"
            if eur is None:
                result["not_found"].append(g.name)
                continue
            self.prices[g.id] = {**from_eur(round(eur, 2), rates), "added": now, "source": source, "url": url}
            result["priced"] += 1
        return result

    def old_style(self) -> list[str]:
        """Games priced before Steam-only pricing, possibly from an Epic/GOG low."""
        return [gid for gid, p in self.prices.items() if "(store)" in p.get("source", "")]


__all__ = ["Expenses", "PriceError", "CURRENCIES"]
