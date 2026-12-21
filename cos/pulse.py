"""Is a run in trouble? Read from its events, so neo can say so in the Slack thread that is waiting (app.tell_trouble).

A run's progress message is edited in place, which notifies nobody: on a step that hung or kept failing, people saw
nothing for as long as it took. Pure functions over the events a run records (events.jsonl), so it also works for a run
neo took over after a restart.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

QUIET = 6 * 60  # seconds without a new step
FAILURES = 5  # steps that failed, one after another
TAIL = 256 * 1024  # bytes of events read


def events(folder: Path) -> list[dict]:
    """The latest events of a run."""
    try:
        with (folder / "events.jsonl").open("rb") as fh:
            size = fh.seek(0, 2)
            fh.seek(max(0, size - TAIL))
            lines = fh.read().decode(errors="replace").splitlines()[1 if size > TAIL else 0:]
    except OSError:
        return []
    rows = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _at(event: dict) -> float:
    try:
        return datetime.fromisoformat(event["ts"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return 0.0


def _failed(event: dict) -> bool:
    return event.get("title") == "Tool error" or bool((event.get("data") or {}).get("is_error"))


def trouble(rows: list[dict], turn: int, now: Optional[float] = None) -> Optional[tuple[str, str]]:
    """("quiet" | "errors", words for Slack), or None when the turn is moving or has answered.
    Only the name of the tool it is on: a command line can hold a password, and others read the thread."""
    rows = [e for e in rows if e.get("turn") == turn]
    if not rows or any(e.get("kind") == "result" and (e.get("body") or "").strip() for e in rows):
        return None
    step = next((e for e in reversed(rows) if e.get("kind") == "tool_call"), None)
    doing = ""
    if step:
        doing = f" The step it's on: {str(step.get('title') or 'a tool').split(':')[0][:60]}."
    results = [e for e in rows if e.get("kind") == "tool_result"]
    if len(results) >= FAILURES and all(_failed(e) for e in results[-FAILURES:]):
        return "errors", f"the last {FAILURES} steps all failed.{doing}"
    still = (now or time.time()) - max(_at(e) for e in rows)
    waiting = step and "neo-ask" in str(step.get("body") or "")  # for another neo, whose own trouble is told (app._troubles)
    if still >= QUIET and not waiting:
        return "quiet", f"nothing new for {int(still // 60)} min.{doing}"
    return None


class Told:
    """When each run's trouble was last mentioned: at once, then after 15, 30, 60... minutes."""

    def __init__(self):
        self.rows: dict[tuple[str, str], tuple[float, int]] = {}

    def due(self, run: str, kind: str, now: Optional[float] = None) -> bool:
        now = now or time.time()
        last, times = self.rows.get((run, kind), (0.0, 0))
        if times and now - last < 15 * 60 * 2 ** (times - 1):
            return False
        self.rows[(run, kind)] = (now, times + 1)
        if len(self.rows) > 1000:
            self.rows = {k: v for k, v in self.rows.items() if now - v[0] < 86400}
        return True
