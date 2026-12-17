"""Where a game's unlocks come from: save-file rules and RetroAchievements."""
from __future__ import annotations

import time
from pathlib import Path

from . import ps_trophies, retroach, triggers
from .storage import AchievementSet, Game, Settings


def describe(game: Game) -> list[str]:
    """Human-readable list of active unlock sources."""
    out = []
    if game.platform == "retro" and game.ra_game_id and _ra_settings().ra_api_key:
        out.append("RetroAchievements")
    rules = triggers.rules_for(game.appid, game.exe)
    if rules and (not rules.needs_save_path or game.save_path):
        out.append(f"{rules.name} save files")
    if game.platform == "android" and game.emulator:
        out.append("the Android log while playing, experimental: needs ADB on in the emulator")
    ps = ps_trophies.describe(game)
    if ps:
        out.append(ps)
    return out


def needs_save_path(game: Game) -> bool:
    """Rules exist for this game but can't run until its save file is chosen."""
    rules = triggers.rules_for(game.appid, game.exe)
    return bool(rules and rules.needs_save_path and not game.save_path)


def manual_only(game: Game) -> dict[str, str]:
    rules = triggers.rules_for(game.appid, game.exe)
    return dict(rules.manual) if rules else {}


def read_unlocks(game: Game, force: bool = False) -> dict[str, int]:
    """{api name: unlock time} from every source that applies to the game."""
    found: dict[str, int] = {}
    rules = triggers.rules_for(game.appid, game.exe)
    if rules and (not rules.needs_save_path or game.save_path):
        rules.save_path = Path(game.save_path) if game.save_path else None
        found.update(rules.read())
    if game.platform == "retro" and game.ra_game_id:
        for k, v in retroach.unlocks(game, _ra_settings(), force=force).items():
            found.setdefault(k, v)
    if game.platform != "android" and AchievementSet(game.id).items:
        for k, v in ps_trophies.unlocks(game).items():      # RPCS3 / shadPS4
            found.setdefault(k, v)
    return found


_settings_cache: list = [0.0, None]


def _ra_settings() -> Settings:
    """Settings, re-read at most every 30 s (this is called every couple of seconds while playing)."""
    if _settings_cache[1] is None or time.time() - _settings_cache[0] > 30:
        _settings_cache[:] = [time.time(), Settings.load()]
    return _settings_cache[1]
