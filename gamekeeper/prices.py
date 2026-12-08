"""Game prices and exchange rates.

* Steam regular prices (for the wishlist): Steam's store API, per region.
  Steam sells in EUR in Czechia, so CZK is converted from EUR.
* Historical lows including key shops (for expenses): the gg.deals API,
  which needs a free personal API key from a gg.deals account.
* Exchange rates: the European Central Bank's daily rates via frankfurter.dev
  (no key), cached for a day.
"""
from __future__ import annotations

import time

import requests

from .storage import DATA_DIR, read_json, write_json

CURRENCIES = ("EUR", "USD", "CZK")
SYMBOLS = {"EUR": "€", "USD": "$", "CZK": "Kč"}
TIMEOUT = 20
RATES_FILE = DATA_DIR / "rates.json"
GGDEALS_API = "https://api.gg.deals/v1/prices/by-steam-app-id/"

session = requests.Session()
session.headers["User-Agent"] = "GameKeeper/0.1"


class PriceError(Exception):
    pass


def money(amount: float | None, currency: str) -> str:
    if amount is None:
        return "-"
    if currency == "CZK":
        return f"{amount:,.0f} Kč".replace(",", " ")
    if currency == "USD":
        return f"${amount:,.2f}"
    return f"{amount:,.2f} €"


# --------------------------------------------------------------------------- #
# Exchange rates
# --------------------------------------------------------------------------- #
def eur_rates() -> dict[str, float]:
    """{'EUR': 1, 'USD': x, 'CZK': y}: how much 1 EUR is worth. Cached for a day."""
    cached = read_json(RATES_FILE, {})
    if cached.get("rates") and time.time() - cached.get("fetched", 0) < 24 * 3600:
        return cached["rates"]
    try:
        r = session.get("https://api.frankfurter.dev/v1/latest",
                        params={"base": "EUR", "symbols": "USD,CZK"}, timeout=TIMEOUT)
        r.raise_for_status()
        rates = {"EUR": 1.0, **{k: float(v) for k, v in r.json()["rates"].items()}}
        write_json(RATES_FILE, {"fetched": int(time.time()), "rates": rates})
        return rates
    except (requests.RequestException, ValueError, KeyError) as e:
        if cached.get("rates"):
            return cached["rates"]          # offline: yesterday's rates are fine
        raise PriceError(f"Couldn't get exchange rates: {e}") from e


def from_eur(eur: float | None, rates: dict[str, float]) -> dict[str, float | None]:
    """An EUR amount in every supported currency."""
    if eur is None:
        return {c: None for c in CURRENCIES}
    return {c: round(eur * rates.get(c, 1.0), 2) for c in CURRENCIES}


# --------------------------------------------------------------------------- #
# Steam regular prices (wishlist)
# --------------------------------------------------------------------------- #
def steam_prices(appid: int) -> dict:
    """Regular and current Steam price.

    Returns {'regular': {cur: amount}, 'current': {cur: amount}, 'discount': %,
    'free': bool} - amounts are None if the game has no price (unreleased, etc.).
    """
    out = {"regular": {c: None for c in CURRENCIES}, "current": {c: None for c in CURRENCIES},
           "discount": 0, "free": False}
    rates = None
    for cc, cur in (("de", "EUR"), ("us", "USD")):
        try:
            r = session.get("https://store.steampowered.com/api/appdetails",
                            params={"appids": appid, "cc": cc, "filters": "price_overview,basic"},
                            timeout=TIMEOUT)
            entry = r.json().get(str(appid), {})
        except (requests.RequestException, ValueError):
            continue
        data = entry.get("data") or {}
        if data.get("is_free"):
            out["free"] = True
        po = data.get("price_overview") if isinstance(data, dict) else None
        if po and po.get("currency") == cur:
            out["regular"][cur] = po.get("initial", 0) / 100
            out["current"][cur] = po.get("final", 0) / 100
            out["discount"] = po.get("discount_percent", 0)
    if out["regular"]["EUR"] is not None:      # Steam has no CZK store: convert from EUR
        try:
            rates = eur_rates()
            out["regular"]["CZK"] = round(out["regular"]["EUR"] * rates["CZK"], 0)
            out["current"]["CZK"] = round(out["current"]["EUR"] * rates["CZK"], 0)
        except PriceError:
            pass
    return out


# --------------------------------------------------------------------------- #
# gg.deals historical lows (expenses)
# --------------------------------------------------------------------------- #
def _num(v) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _pick(prices: dict, *words: str) -> float | None:
    """Find a price field whose name contains all the words (case-insensitive)."""
    for k, v in prices.items():
        name = k.lower()
        if all(w in name for w in words):
            n = _num(v)
            if n is not None:
                return n
    return None


def historical_lows(appids: list[int], api_key: str, region: str = "eu") -> dict[int, dict]:
    """Historical low prices from gg.deals for Steam app ids.

    Returns {appid: {'low': lowest of key shops and official stores (EUR),
                     'keyshops': key-shop historical low, 'retail': official-store
                     historical low, 'currency': ..., 'title': ..., 'url': ...}}.
    Games gg.deals doesn't know are left out.
    """
    if not api_key:
        raise PriceError("Add your gg.deals API key in Settings first.")
    out: dict[int, dict] = {}
    for i in range(0, len(appids), 100):
        chunk = appids[i:i + 100]
        try:
            r = session.get(GGDEALS_API, params={"ids": ",".join(map(str, chunk)), "key": api_key,
                                                 "region": region}, timeout=TIMEOUT)
            body = r.json()
        except requests.RequestException as e:
            raise PriceError(f"Couldn't reach gg.deals: {e}") from e
        except ValueError as e:
            raise PriceError(f"gg.deals sent an unexpected reply (HTTP {r.status_code}).") from e
        if not body.get("success", False):
            msg = (body.get("data") or {}).get("message") if isinstance(body.get("data"), dict) else None
            raise PriceError(f"gg.deals: {msg or f'request failed (HTTP {r.status_code})'}")
        for key, game in (body.get("data") or {}).items():
            if not isinstance(game, dict):
                continue
            prices = game.get("prices") or {}
            keyshops = _pick(prices, "historical", "keyshop")
            retail = _pick(prices, "historical", "retail")
            lows = [p for p in (keyshops, retail) if p is not None]
            if not lows:
                continue
            out[int(key)] = {"low": min(lows), "keyshops": keyshops, "retail": retail,
                             "currency": prices.get("currency", "EUR"), "title": game.get("title", ""),
                             "url": game.get("url", "")}
    return out
