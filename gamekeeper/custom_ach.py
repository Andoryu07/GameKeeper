"""Your own achievement lists, for games no store provides them for (e.g. Android).

parse_list() turns pasted text into achievements. It understands:

* one achievement per line: ``Name - Description``, ``Name: Description`` or
  ``Name<Tab>Description`` (a percentage anywhere on the line becomes its rarity);
* blocks separated by blank lines: the first line is the name, the rest the description;
* text copied from an achievement website, where each achievement ends with its
  rarity (``12.3%``): everything up to the percentage is one achievement.
"""
from __future__ import annotations

import re
import uuid

from .storage import Achievement

PERCENT = re.compile(r"(\d{1,3}(?:[.,]\d+)?)\s*%")
# lines that are only numbers, points, rarity words or dates: dropped from names / descriptions
NOISE = re.compile(
    r"^\s*(?:\d{1,3}(?:[.,]\d+)?\s*%.*|\d+\s*(?:pts?|points?|g|xp)?|common|uncommon|rare|very rare|ultra rare|"
    r"legendary|epic|unlocked|locked|achievement unlocked|hidden|secret|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}.*|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2},? \d{4}.*)\s*$", re.I)
SEPARATORS = ("\t", " — ", " – ", " - ", ": ")
PLAY_ID = re.compile(r"\bCgk[A-Za-z0-9_-]{6,}\b")      # Google Play Games achievement ids


def new_id() -> str:
    return "c" + uuid.uuid4().hex[:10]


def _percent(text: str) -> float | None:
    m = PERCENT.search(text)
    if not m:
        return None
    value = float(m.group(1).replace(",", "."))
    return value if 0 <= value <= 100 else None


def _entry(name: str, description: str = "", percent: float | None = None, ext: str = "") -> dict:
    return {"name": name.strip(" \t-–—:"), "description": description.strip(),
            "percent": percent, "ext_id": ext}


def _from_lines(lines: list[str]) -> dict | None:
    """One achievement from a block of lines (name first, then description)."""
    percent = next((p for p in (_percent(l) for l in lines) if p is not None), None)
    ext = next((m.group(0) for m in (PLAY_ID.search(l) for l in lines) if m), "")
    useful = [PLAY_ID.sub("", l).strip() for l in lines if not NOISE.match(l)]
    useful = [l for l in useful if l]
    if not useful:
        return None
    if len(useful) == 1:
        return _from_line(useful[0], percent, ext)
    return _entry(useful[0], " ".join(useful[1:]), percent, ext)


def _from_line(line: str, percent: float | None = None, ext: str = "") -> dict | None:
    if percent is None:
        percent = _percent(line)
    m = PLAY_ID.search(line)
    if m and not ext:
        ext = m.group(0)
    line = PLAY_ID.sub("", PERCENT.sub("", line)).strip(" \t-|")
    if not line:
        return None
    for sep in SEPARATORS:
        if sep in line:
            name, desc = line.split(sep, 1)
            if name.strip():
                return _entry(name, desc.strip(" \t-|"), percent, ext)
    return _entry(line, "", percent, ext)


def parse_list(text: str) -> list[dict]:
    """[{name, description, percent, ext_id}] from pasted text."""
    lines = [l.rstrip() for l in text.replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    if not any(l.strip() for l in lines):
        return []
    blocks: list[list[str]] = []
    pct_lines = [i for i, l in enumerate(lines) if l.strip() and _percent(l) is not None and NOISE.match(l)]
    if len(pct_lines) >= 2:
        # copied from a website: each achievement ends with its rarity line
        current: list[str] = []
        for i, l in enumerate(lines):
            if l.strip():
                current.append(l.strip())
            if i in pct_lines:
                blocks.append(current)
                current = []
        if current:
            blocks.append(current)
    elif any(not l.strip() for l in lines):
        current = []
        for l in lines + [""]:
            if l.strip():
                current.append(l.strip())
            elif current:
                blocks.append(current)
                current = []
    else:
        return [e for e in (_from_line(l.strip()) for l in lines if l.strip() and not NOISE.match(l)) if e]
    return [e for e in (_from_lines(b) for b in blocks) if e]


def to_achievements(entries: list[dict]) -> list[Achievement]:
    return [Achievement(api_name=new_id(), name=e["name"], description=e["description"],
                        global_percent=e["percent"], ext_id=e.get("ext_id", ""), grade=e.get("grade", ""))
            for e in entries if e["name"]]
