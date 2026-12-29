"""What a running task is doing right now, for the lists (Sessions, Home): its last words and the step it is on.

A background run records each step in its events.jsonl. The lists used to say only "Working", because nothing read it.
"""

from __future__ import annotations

import json
import os
import re
from typing import Iterable, Optional

from .runner import runs_dir

TAILS = (256 * 1024, 4 * 1024 * 1024)  # most often the end is enough; one long tool output can fill it
SAID_CHARS, STEP_CHARS = 1200, 160
KEEP = 200
MARKS = re.compile(r"\*\*|`|^#+ ", re.M)  # one plain line has no use for formatting
FILE_STEPS = {"Read": "Reading", "Edit": "Editing", "MultiEdit": "Editing", "Write": "Writing", "NotebookEdit": "Editing"}
SEARCH_STEPS = {"Grep": "pattern", "Glob": "pattern", "WebSearch": "query"}
_cache: dict[str, tuple[int, dict]] = {}  # run id -> (size of its events file, answer)


def _short(text, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _data(event: dict) -> dict:
    data = event.get("data")
    return data if isinstance(data, dict) else {}


def step_name(event: dict) -> tuple[str, bool]:
    """A tool call in words, and whether they were written for people (a bare command is not)."""
    name = str(event.get("title") or "")
    given = _data(event).get("input")
    given = given if isinstance(given, dict) else {}
    if given.get("description"):
        return _short(given["description"], STEP_CHARS), True
    path = given.get("file_path") or given.get("notebook_path")
    if name in FILE_STEPS and path:
        return f"{FILE_STEPS[name]} {os.path.basename(str(path))}", True
    if name in SEARCH_STEPS and given.get(SEARCH_STEPS[name]):
        return _short(f"Searching for {given[SEARCH_STEPS[name]]}", STEP_CHARS), True
    if name.startswith("mcp__"):
        return "Using " + name.split("__")[-1].replace("_", " "), True
    return _short(f"{name}: {event.get('body') or ''}".strip(": "), STEP_CHARS), False


def _call_id(event: dict):
    return _data(event).get("tool_use_id") or _data(event).get("item_id")


def of_events(events: Iterable[dict]) -> dict:
    """{"line", "said", "step", "step_at"} from the newest turn, or {} when it has not done anything yet.
    A helper agent's words are not the task's own, so only its steps count."""
    said, line, turn = "", "", None
    steps: dict = {}  # the calls that have not answered yet, oldest first: several can run at once
    for e in events:
        kind = e.get("kind")
        if kind == "prompt" or (e.get("turn") is not None and turn is not None and e["turn"] != turn):
            said, line, steps = "", "", {}
        turn = e.get("turn", turn)
        body = e.get("body")
        if kind in ("text", "result") and body and not _data(e).get("parent_tool_use_id"):
            said, line = str(body), _short(MARKS.sub("", str(body)), STEP_CHARS)
            steps = {}  # it spoke after those steps, so they are over
        elif kind == "tool_call":
            step, readable = step_name(e)
            steps[_call_id(e)] = (step, e.get("ts"))
            if readable or not line:
                line = step
        elif kind == "tool_result":
            steps.pop(_call_id(e), None)
    if not line:
        return {}
    step, step_at = list(steps.values())[-1] if steps else ("", None)
    return {"line": line, "said": said if len(said) <= SAID_CHARS else said[: SAID_CHARS - 1] + "…", "step": step, "step_at": step_at}


def _tail(path, size: int, want: int) -> list[dict]:
    with open(path, "rb") as fh:
        fh.seek(max(0, size - want))
        lines = fh.read(want).split(b"\n")
    events = []
    for raw in lines[1 if size > want else 0:]:
        try:
            event = json.loads(raw)
        except ValueError:
            continue  # the last line may still be on its way
        if isinstance(event, dict):
            events.append(event)
    return events


def of_run(run_id: str) -> dict:
    """The same for a background run, read again only when it has done something."""
    path = runs_dir() / run_id / "events.jsonl"
    try:
        size = os.stat(path).st_size
        hit = _cache.get(run_id)
        if hit and hit[0] == size:
            return hit[1]
        found: dict = {}
        for want in TAILS:
            found = of_events(_tail(path, size, want))
            if found or size <= want:
                break
    except OSError:
        return {}
    if len(_cache) >= KEEP:
        _cache.clear()
    _cache[run_id] = (size, found)
    return found


def line_of(run_id: Optional[str]) -> str:
    return of_run(run_id).get("line", "") if run_id else ""
