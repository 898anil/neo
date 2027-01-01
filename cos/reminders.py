"""Remind me later: an item a person put off is off their Home, and out of neo's pings, until the time they picked.

It comes back earlier when something new happens in it. COS_HOME/reminders.json: "<whose>|<item key>" -> {"until", "at"}.
"""

from __future__ import annotations

import time
from typing import Optional

from .store import JsonStore

STORE = JsonStore("reminders.json")
MOST_DAYS = 60
MOST_ITEMS = 100
KEEP_DAYS = 7  # after it came back, how long it is still marked as a reminder
SAME_MOMENT = 60  # the lists read an item's time from different places, some seconds apart


def _key(viewer: Optional[str], key: str) -> str:
    from . import fleet
    from .people import is_owner

    return f"{'owner' if viewer in (None, fleet.EVERYONE) or is_owner(viewer) else viewer}|{key}"


def _sane(item: dict) -> bool:
    key, at = item.get("key"), item.get("at") or 0
    return isinstance(key, str) and 0 < len(key) <= 300 and isinstance(at, (int, float)) and not isinstance(at, bool)


def put_off(viewer: Optional[str], items: list[dict], until: Optional[float], now: Optional[float] = None) -> dict:
    """items: {"key", "at"}: at is the item's own time as the person saw it, so what came after that is still news.
    until: epoch seconds; None takes the reminder back."""
    now = time.time() if now is None else now
    if not isinstance(items, list) or not 0 < len(items) <= MOST_ITEMS or not all(isinstance(i, dict) and _sane(i) for i in items):
        raise ValueError("items must be a list of {key, at}")
    if until is not None and (isinstance(until, bool) or not isinstance(until, (int, float)) or not now < until <= now + MOST_DAYS * 86400):
        raise ValueError(f"until must be a time in the next {MOST_DAYS} days")

    def write(data: dict) -> None:
        for item in items:
            data.pop(_key(viewer, item["key"]), None)
            if until is not None:
                data[_key(viewer, item["key"])] = {"until": float(until), "at": min(now, float(item.get("at") or 0))}
        for old in [k for k, r in data.items() if r["until"] < now - KEEP_DAYS * 86400]:
            del data[old]

    STORE.update(write)
    return {"ok": True}


def of(viewer: Optional[str], key: str, at: float, marks: dict, now: Optional[float] = None) -> Optional[float]:
    """When this item's reminder is, past or to come; None without one, when it moved on since, or when it came back
    KEEP_DAYS ago. marks: STORE.read()."""
    mark = marks.get(_key(viewer, key))
    if not mark or (at or 0) > mark["at"] + SAME_MOMENT:
        return None
    return mark["until"] if (time.time() if now is None else now) <= mark["until"] + KEEP_DAYS * 86400 else None


def has(viewer: Optional[str], key: str, marks: dict) -> bool:
    return _key(viewer, key) in marks


def split(viewer: Optional[str], rows: list[dict], now: float) -> tuple[list[dict], int]:
    """(the rows to show, how many are put off). A row whose time has come carries "reminded_at" and leads."""
    marks = STORE.read()
    back, rest, later = [], [], 0
    for row in rows:
        until = of(viewer, row["key"], row.get("at") or 0, marks, now)
        if until is None:
            rest.append(row)
        elif until > now:
            later += 1
        else:
            back.append({**row, "reminded_at": until})
    return back + rest, later


def runs() -> set:
    """The runs anyone put off."""
    return {k.split("|run:", 1)[1] for k in STORE.read() if "|run:" in k}
