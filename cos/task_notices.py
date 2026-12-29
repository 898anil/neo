"""Tell the owner when a task they started stops without being finished.

The answer lands in the task's own thread, which is easy to miss, and a task that crashed or was cut off said nothing
anywhere else. This finds those tasks from their records, so it covers background runs, live ones, and runs that died
with neo. Each stop is told once (task_notices.json); app.task_notice_scheduler posts it.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Optional

from . import fleet, tasks, urgent
from .people import is_owner
from .runner import list_runs
from .store import JsonStore

STORE = JsonStore("task_notices.json")
SETTLE = 2 * 60  # a reply within this means they saw it in the thread
LOOK_BACK = 24 * 3600
KEEP = 60 * 86400  # a restart can touch the record of a task told weeks ago
GONE_FOR = 3 * 60  # an agent missing this long is really gone: after a reboot herdr takes a while to bring them back
_gone_since: dict[str, float] = {}
STARTED = "started"  # ledger key: from when on stops are told
SAID = {"needs-you": (":raised_hand:", "Needs you"), "blocked": (":no_entry:", "Blocked"), "failed": (":x:", "Failed"),
        "waiting": (":hourglass_flowing_sand:", "Not finished, waiting")}


def _why(meta: dict, agents: Optional[dict]) -> Optional[tuple[str, str, str]]:
    """(emoji, what happened, details) for a task that stopped unfinished, else None."""
    if tasks.cut_off(meta, agents):
        return ":x:", "Cut off before it finished", "Reply in its thread to pick it up again."
    if meta.get("status") == "failed":
        return ":x:", "Failed", meta.get("note") or ""
    if meta.get("status") == "blocked":
        return ":raised_hand:", "Waiting for your approval", ""
    if meta.get("status") in ("done", "waiting", "closed") and not meta.get("closed_by"):
        said = meta.get("conclusion") or {}
        if said.get("state") in SAID:
            return (*SAID[said["state"]], said.get("line") or "")
    return None


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _text(meta: dict, why: tuple[str, str, str], base_url: Optional[str]) -> str:
    emoji, what, details = why
    links = []
    slack = meta.get("slack_permalink") or meta.get("slack_url")
    if slack:
        links.append(f"<{slack}|Slack thread>")
    if base_url:
        links.append(f"<{base_url.rstrip('/')}/#/run/{meta['id']}|Dashboard>")
    return "\n".join(filter(None, (f"{emoji} *{what}:* {_escape(fleet.run_title(meta))}", _escape(details[:500]), "  ·  ".join(links))))


def _missing(meta: dict, agents: Optional[dict], now: float) -> bool:
    """Whether its agent is missing, keeping since when."""
    if not tasks.agent_gone(meta, agents):
        _gone_since.pop(meta["id"], None)
        return False
    _gone_since.setdefault(meta["id"], now)
    return True


def _ping_keys(meta: dict, agents: Optional[dict]) -> list[str]:
    """This stop's keys in the "Waiting 30 min" ledger (cos/urgent.py): the run's, and its open agent's."""
    keys = [urgent._ledger_key({"key": f"run:{meta['id']}", "kind": "run", "at": tasks.touched(meta)}, "waiting")]
    agent = (agents or {}).get((meta.get("herdr_session"), meta.get("herdr_agent")))
    if agent:
        keys.append(urgent._ledger_key({"key": fleet._seen_key(agent), "kind": "agent", "prompts": agent.get("prompts"),
                                        "at": agent.get("last_active")}, "waiting"))
    return keys


def due(now: Optional[float] = None, base_url: Optional[str] = None, agents_back: bool = True) -> list[dict]:
    """[{run_id, ledger, pings, text}] to post now; mark_told() each one once it is posted. agents_back: neo has finished
    taking up the live agents after a restart, so a missing one means something."""
    now = time.time() if now is None else now
    told = STORE.read()
    if STARTED not in told:
        STORE.update(lambda d: d.setdefault(STARTED, now))
        return []
    since = max(now - LOOK_BACK, told[STARTED])
    recent = list_runs(sys.maxsize, match=lambda m: tasks.is_task(m) and is_owner(m.get("slack_user"))
                       and since <= tasks.touched(m) <= now - SETTLE)
    agents = tasks.open_agents() if agents_back and any(tasks.is_live(m) for m in recent) else None
    out = []
    for meta in recent:
        if _missing(meta, agents, now) and now - _gone_since[meta["id"]] < GONE_FOR:
            continue
        why = _why(meta, agents)
        key = f"{meta['id']}|{meta.get('turns') or 0}|{why[1] if why else ''}"
        if why and key not in told:
            out.append({"run_id": meta["id"], "ledger": key, "pings": _ping_keys(meta, agents), "text": _text(meta, why, base_url)})
    return out


def mark_told(notices: list[dict], now: Optional[float] = None) -> None:
    now = time.time() if now is None else now

    def write(data: dict) -> None:
        data.update({n["ledger"]: now for n in notices})
        for key in [k for k, at in data.items() if k != STARTED and now - at > KEEP]:
            del data[key]
    STORE.update(write)
    # "Waiting 30 min" (cos/urgent.py) would say the same thing again.
    urgent.mark_sent([{"ledger": n["pings"]} for n in notices], now)


def idle_live(now: Optional[float] = None) -> list[dict]:
    """Slack tasks that went live by default, finished, and have sat idle: each open one holds a few hundred MB. A reply
    in the thread reopens the conversation, so closing loses nothing. One that still needs someone stays open."""
    now = time.time() if now is None else now
    hours = float(os.environ.get("NEO_LIVE_IDLE_HOURS", "12"))
    if hours <= 0:
        return []
    return list_runs(sys.maxsize, match=lambda m: bool(m.get("auto_live")) and m.get("status") == "waiting" and tasks.is_live(m)
                     and (m.get("conclusion") or {}).get("state") in ("done", "answered") and now - tasks.touched(m) > hours * 3600)
