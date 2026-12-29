"""Every task a person started, where it stands and where it lives: the dashboard's Sessions page (GET /api/tasks).

The overview lists the newest 60 runs of any kind. Scheduled checks and alert runs outnumber the tasks a person starts
about twenty to one, so a task from this morning was gone from the page by the afternoon. This list is only the tasks
(is_task), by latest activity; `automatic` adds the rest, and a search goes through all of them, however old.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Optional

from . import fleet
from .runner import list_runs

DAYS = 14  # without a search: tasks touched this recently
SHOWN = 200
STARTED_BY_A_PERSON = ("slack", "dashboard", "cli")
AUTOMATIC_KINDS = {"mentions", "mention-send", "loops", "watch", "brief", "alert-rca"}
LIVE_OPEN = ("starting", "running", "waiting", "blocked")
# What the agent's closing Status line (cos/conclusion.py) says about a run that has stopped.
BY_CONCLUSION = {"needs-you": "needs", "blocked": "needs", "failed": "failed", "waiting": "waiting", "done": "done", "answered": "done"}
WORDS = {"running": "Working", "needs": "Needs you", "waiting": "Waiting on others", "done": "Done", "stopped": "Stopped", "failed": "Failed"}
LINE_CHARS = 240


def is_task(meta: dict) -> bool:
    """Something a person asked for, not a run neo started by itself or for another person's neo. A conversation that was
    reopened is its latest run, and a live start that failed is the background run that did the task instead."""
    kind = str(meta.get("kind") or "")
    if meta.get("continued_by") or (meta.get("auto_live") and meta.get("never_started")):
        return False
    return meta.get("source") in STARTED_BY_A_PERSON and kind not in AUTOMATIC_KINDS and not kind.startswith("a2a")


def touched(meta: dict) -> float:
    return fleet._iso_ts(meta.get("updated_at")) or fleet._iso_ts(meta.get("created_at")) or 0.0


def is_live(meta: dict) -> bool:
    return meta.get("runtime", "headless") != "headless"


def open_agents() -> Optional[dict]:
    """(herdr session, agent name) -> its row, for the agents that are up now; None when that could not be listed in full."""
    rows, complete = fleet.agents_checked()
    return {(r["session"], r.get("name")): r for r in rows} if complete else None


def agent_gone(meta: dict, agents: Optional[dict]) -> bool:
    """A live task whose terminal is no longer there (a reboot, a crash), although its record says it is open."""
    return (is_live(meta) and agents is not None and meta.get("status") in LIVE_OPEN and meta.get("status") != "starting"
            and (meta.get("herdr_session"), meta.get("herdr_agent")) not in agents)


def cut_off(meta: dict, agents: Optional[dict]) -> bool:
    """It ended in the middle of its work, and not because someone closed it."""
    if meta.get("status") == "running" and not is_live(meta):
        return fleet._engine_gone(meta.get("pid"))
    ended = meta.get("status") == "closed" or agent_gone(meta, agents)
    return (is_live(meta) and ended and not meta.get("closed_by")
            and (meta.get("agent_status") in ("working", "blocked") or meta.get("status") in ("running", "blocked")))


def bucket(meta: dict, agents: Optional[dict] = None) -> str:
    """running | needs | waiting | done | stopped | failed"""
    status = meta.get("status") or "done"
    if status in ("cancelled", "interrupted"):
        return "stopped"
    if status == "failed" or cut_off(meta, agents):
        return "failed"
    if status in ("running", "starting"):
        return "running"
    if status == "blocked":
        return "needs"
    return BY_CONCLUSION.get((meta.get("conclusion") or {}).get("state"), "done")


def _repo(cwd: Optional[str]) -> str:
    return "" if not cwd or "/runs/" in cwd else Path(cwd).name


def _clip(text: Optional[str]) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= LINE_CHARS else text[: LINE_CHARS - 1] + "…"


def _run_row(meta: dict, agents: Optional[dict]) -> dict:
    where = bucket(meta, agents)
    line = (meta.get("conclusion") or {}).get("line")
    if where == "failed" and not line:
        line = meta.get("note") or ("Ended before it finished. Open it to see how far it got." if cut_off(meta, agents) else "")
    return {"id": meta["id"], "title": fleet.run_title(meta), "bucket": where, "word": WORDS[where], "line": _clip(line),
            "source": meta.get("source"), "kind": meta.get("kind"), "repo": _repo(meta.get("cwd")), "cost": meta.get("cost_usd"),
            "slack": meta.get("slack_permalink") or meta.get("slack_url"), "at": touched(meta), "live": False}


def _agent_row(agent: dict, run_row: Optional[dict]) -> dict:
    """An open agent, on the row of the run neo started it with, if it did."""
    if agent.get("status") in ("working", "unknown"):
        where = "running"
    elif agent.get("status") == "blocked" or agent.get("attention") in ("approve", "reply", "failed", "stuck"):
        where = "needs"
    else:
        where = (run_row or {}).get("bucket") or "done"
        where = "done" if where == "running" else where
    line = (run_row or {}).get("line") if where != "running" else ""
    base = run_row or {"id": None, "title": agent.get("title") or agent.get("name") or agent.get("pane_id"), "source": "terminal",
                       "kind": None, "cost": None, "slack": agent.get("slack_thread") if isinstance(agent.get("slack_thread"), str) else None,
                       "repo": agent.get("repo") or ""}
    if agent.get("renamed"):
        base = {**base, "title": agent["title"]}
    return {**base, "session": agent["session"], "pane": agent.get("pane_id"), "sid": agent.get("session_id"), "live": True, "bucket": where,
            "word": WORDS[where], "line": line or _clip(agent.get("last_text")), "at": max(agent.get("last_active") or 0, base.get("at") or 0)}


def _own_title(meta: dict) -> dict:
    """For anyone but the owner, a run for someone else's neo without that person's words (its title quotes them)."""
    kind = str(meta.get("kind") or "")
    if not kind.startswith("a2a"):
        return meta
    title = "Work for a colleague's neo" if kind == "a2a-work" else "Answer to a colleague's neo"
    return {**meta, "title": title, "prompt": title, "conclusion": {**(meta.get("conclusion") or {}), "line": ""}}


def _found(words: list[str], *texts) -> bool:
    text = " ".join(str(t or "") for t in texts).lower()
    return all(w in text for w in words)


def listing(viewer: Optional[str], q: str = "", automatic: bool = False) -> dict:
    """{"rows": newest activity first, "total": how many there are}. viewer: whose dashboard this is (fleet.owns)."""
    from .people import is_owner

    owner = viewer == fleet.EVERYONE or is_owner(viewer)
    words = q.lower().split()
    since = time.time() - DAYS * 86400
    agents = open_agents() if owner else None

    def wanted(meta: dict) -> bool:
        if not fleet.owns(viewer, meta.get("slack_user")) or not (automatic or is_task(meta)):
            return False
        if words:
            meta = meta if owner else _own_title(meta)
            return _found(words, meta.get("id"), meta.get("title"), meta.get("prompt"), (meta.get("conclusion") or {}).get("line"), _repo(meta.get("cwd")))
        return touched(meta) >= since or (is_live(meta) and meta.get("status") in LIVE_OPEN)

    by_agent, rows = {}, []
    for meta in list_runs(sys.maxsize, match=wanted):
        row = _run_row(meta if owner else _own_title(meta), agents)
        name = (meta.get("herdr_session"), meta.get("herdr_agent"))
        if agents and is_live(meta) and name in agents:
            by_agent[name] = row
        else:
            rows.append(row)
    for name, agent in (agents or {}).items():
        row = by_agent.get(name)
        if row or not words or _found(words, agent.get("title"), agent.get("name"), agent.get("repo"), agent.get("last_text")):
            rows.append(_agent_row(agent, row))
    rows = [r for r in rows if words or r["live"] or r["at"] >= since]
    rows.sort(key=lambda r: -r["at"])
    return {"rows": rows[:SHOWN], "total": len(rows)}
