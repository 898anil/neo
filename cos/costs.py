"""What a run cost, from the results in its events.jsonl.

The engine's total_cost_usd is the running total of the whole conversation, over every turn and resume, and it is
reported again with each result. Adding those up made a $490 task read as $17,000.

python -m cos.costs [--write]   corrects the recorded cost of past runs. Stop the bot first, and run it as the
bot's user: it writes the same files.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Iterable


def spent(totals: Iterable[tuple[str, float, int]]) -> float:
    """(session id, running total, turn) in the order they were reported -> what was spent."""
    cost, seen, last_turn = 0.0, {}, {}
    for session, total, turn in totals:
        before = seen.setdefault(session, [])
        if not total:
            continue  # it failed before it knew the total; the next one goes on from the real one
        if before and total < before[-1] and turn == last_turn[session]:
            continue  # one turn only goes up: a restarted bot read the same results again
        last_turn[session] = turn
        if before and total >= before[-1]:
            start = before[-1]
        else:
            # Lower than the last one: an engine that was cut off had not saved its latest total, and its successor
            # went on from an earlier one (or from nothing). What was spent in between was still spent.
            start = max((t for t in before if t <= total), default=0.0)
        cost += total - start
        before.append(total)
    return round(cost, 4)


def totals_of(events_file: Path) -> list[tuple[str, float, int]]:
    found, session = [], ""
    with open(events_file, "rb") as fh:
        for raw in fh:
            if b'"cost_usd"' not in raw and b'"session"' not in raw:
                continue  # these files run to tens of megabytes
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            data = event.get("data") if isinstance(event, dict) else None
            if not isinstance(data, dict):
                continue
            if event.get("kind") == "session":
                session = data.get("session_id") or session
            elif event.get("kind") in ("result", "error") and isinstance(data.get("cost_usd"), (int, float)):
                found.append((data.get("session_id") or session, float(data["cost_usd"]), event.get("turn") or 0))
    return found


def of_run(run_dir: Path) -> float:
    return spent(totals_of(run_dir / "events.jsonl"))


def corrections(runs: Path) -> list[tuple[Path, float, float]]:
    """(run folder, recorded, right) for the runs whose cost is wrong. A run without recorded totals is left alone."""
    wrong = []
    for meta_file in sorted(runs.glob("*/meta.json")):
        try:
            recorded = json.loads(meta_file.read_text()).get("cost_usd")
            if not recorded:
                continue
            totals = totals_of(meta_file.parent / "events.jsonl")
        except (OSError, ValueError, AttributeError):
            continue
        if totals and abs(spent(totals) - recorded) > 0.001:
            wrong.append((meta_file.parent, recorded, spent(totals)))
    return wrong


def write(run_dir: Path, cost: float) -> None:
    """Only the cost: the run's own times stay, as the task lists sort by them."""
    meta_file = run_dir / "meta.json"
    was = meta_file.stat()
    if was.st_uid != os.geteuid():
        raise PermissionError(f"{meta_file} belongs to another user: run this as the one the bot runs as")
    meta = json.loads(meta_file.read_text())
    meta["cost_usd"] = cost
    new = meta_file.with_name("meta.json.costs")
    new.write_text(json.dumps(meta, indent=2))
    os.chmod(new, was.st_mode & 0o777)
    os.utime(new, ns=(was.st_atime_ns, was.st_mtime_ns))
    os.replace(new, meta_file)


def main(argv: list[str]) -> int:
    from .runner import runs_dir

    wrong = corrections(runs_dir())
    if "--write" in argv:
        for run_dir, _, right in wrong:
            write(run_dir, right)
    print(f"{len(wrong)} runs {'corrected' if '--write' in argv else 'to correct'}: ${sum(w[1] for w in wrong):,.2f} -> ${sum(w[2] for w in wrong):,.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
