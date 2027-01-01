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

from . import fleet, outcomes, progress, reminders
from .runner import Run, list_runs
from .store import JsonStore

DAYS = 14  # without a search: tasks touched this recently
SHOWN = 200
STARTED_BY_A_PERSON = ("slack", "dashboard", "cli")
AUTOMATIC_KINDS = {"mentions", "mention-send", "loops", "watch", "brief", "alert-rca"}
LIVE_OPEN = ("starting", "running", "waiting", "blocked")
# What the agent's closing Status line (cos/conclusion.py) says about a run that has stopped.
BY_CONCLUSION = {"needs-you": "needs", "blocked": "needs", "failed": "failed", "waiting": "waiting", "done": "done", "answered": "done"}
WORDS = {"running": "Working", "needs": "Needs you", "waiting": "Waiting on others", "done": "Done", "stopped": "Stopped", "failed": "Failed"}
LINE_CHARS = 240
KEEP_PUT_AWAY = 5000
_put_away = JsonStore("tasks_put_away.json")  # "<whose list>|<run id>" -> {"turns", "at"}: closed by the person, off their list


def _away_key(viewer: Optional[str], run_id: str) -> str:
    from .people import is_owner

    return f"{'owner' if viewer in (None, fleet.EVERYONE) or is_owner(viewer) else viewer}|{run_id}"


def is_put_away(meta: dict, where: str, viewer: Optional[str], marks: dict) -> bool:
    """Closed by this person, and nothing happened in it since: a new turn brings it back."""
    mark = marks.get(_away_key(viewer, meta["id"]))
    return bool(mark) and where != "running" and (meta.get("turns") or 0) == mark.get("turns")


def put_away(viewer: Optional[str], run_ids: list[str]) -> None:
    turns = {_away_key(viewer, i): Run(i).meta().get("turns") or 0 for i in run_ids}

    def put(data: dict) -> None:
        for key, count in turns.items():
            data.pop(key, None)
            data[key] = {"turns": count, "at": time.time()}
        for old in list(data)[:-KEEP_PUT_AWAY]:
            del data[old]

    _put_away.update(put)


def bring_back(viewer: Optional[str], run_ids: list[str]) -> None:
    _put_away.update(lambda data: [data.pop(_away_key(viewer, i), None) for i in run_ids])


def _may_end(item: dict, now: dict) -> None:
    """ValueError unless this open agent is still the one the person saw, as they saw it: the list is some seconds old."""
    if item.get("id"):
        same = now.get("run_id") == item["id"]
    else:  # the list knows no task for it: its session tells, or that neither has one
        same = now.get("session_id") == item.get("sid") and bool(item.get("sid") or not now.get("run_id"))
    if not same or (item.get("sid") and now.get("session_id") and now["session_id"] != item["sid"]):
        raise ValueError("its terminal now runs another session")
    if not item.get("working"):
        if now.get("status") in ("working", "unknown"):
            raise ValueError("it is working")
        if now.get("status") == "blocked" and item.get("bucket") != "needs":
            raise ValueError("it has just stopped to ask you something")
    workspace = str(item["pane"]).split(":")[0]  # closing ends all of it
    if any(r["session"] == item["session"] and r.get("pane_id") != item["pane"] and str(r.get("pane_id")).split(":")[0] == workspace
           for r in fleet.agents_checked()[0]):
        raise ValueError("another agent shares its terminal window; close it there")


def close(viewer: Optional[str], items: list[dict]) -> dict:
    """Close tasks: an agent that is still open is ended with its terminal (the owner's only), and the task leaves the
    list. -> {"closed": n, "failed": [{key, why}]}
    items: {"id", "session", "pane", "sid", "bucket"}, as the list gives them, and "working": true when the person was told
    that it is working. The caller checked whose the ids are."""
    from . import home
    from .herdr import HerdrError

    failed, done, agents = [], [], []
    for item in items:
        run_id, session, pane = item.get("id"), item.get("session"), item.get("pane")
        try:
            if session and pane:
                now = fleet.agent_now(session, pane)
                if now is not None:  # else its terminal ended meanwhile
                    _may_end(item, now)
                    fleet.act(session, pane, "close")
            elif run_id:
                agents = agents or [open_agents()]  # listed once, and only when needed
                if bucket(Run(run_id).meta(), agents[0]) == "running":
                    raise ValueError("it is working")
        except (ValueError, HerdrError) as exc:
            failed.append({"key": run_id or f"{session}/{pane}", "why": str(exc)})
            continue
        done.append(run_id)
    ids = [i for i in done if i]
    if ids:
        put_away(viewer, ids)
        for run_id in ids:
            home.close_waiting(f"run:{run_id}")  # nor is it on Home as something to answer
    fleet._drop_cache()
    return {"closed": len(done), "failed": failed}


def is_task(meta: dict) -> bool:
    """Something a person asked for, not a run neo started by itself or for another person's neo. A conversation that was
    reopened is its latest run, and a live start that failed is the background run that did the task instead."""
    kind = str(meta.get("kind") or "")
    if meta.get("continued_by") or (meta.get("auto_live") and meta.get("never_started")):
        return False
    return meta.get("source") in STARTED_BY_A_PERSON and kind not in AUTOMATIC_KINDS and not kind.startswith("a2a")


def worth_checking() -> list[dict]:
    """Everyone's recent runs that may have opened a pull request (cos/outcomes.py)."""
    since, put_off = time.time() - DAYS * 86400, reminders.runs()

    def wanted(meta: dict) -> bool:
        return meta["id"] in put_off or ((is_task(meta) or meta.get("kind") not in outcomes.SKIP_KINDS and not meta.get("continued_by")) and _recent(meta, since))

    return list_runs(sys.maxsize, match=wanted)


def _recent(meta: dict, since: float) -> bool:
    return touched(meta) >= since or (is_live(meta) and meta.get("status") in LIVE_OPEN)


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
    # Work for another person's neo keeps its words to itself (_own_title), so its steps stay out too.
    doing = progress.of_run(meta["id"]) if where == "running" and not is_live(meta) and not meta.get("private") else {}
    line = doing.get("line") or line
    return {"id": meta["id"], "title": fleet.run_title(meta), "bucket": where, "doing": doing or None, "word": WORDS[where], "line": _clip(line),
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
    doing = (agent.get("doing") or None) if where == "running" else None
    line = (run_row or {}).get("line") if where != "running" else (doing or {}).get("line")
    said = "" if doing else agent.get("last_text")  # what it said before this turn is not what it is doing
    base = run_row or {"id": None, "title": agent.get("title") or agent.get("name") or agent.get("pane_id"), "source": "terminal",
                       "kind": None, "cost": None, "slack": agent.get("slack_thread") if isinstance(agent.get("slack_thread"), str) else None,
                       "repo": agent.get("repo") or ""}
    if not run_row and agent.get("run_id"):
        # neo started it, for a run that is not on the list: a conversation that went on elsewhere
        base.update(by_neo=True, run=agent["run_id"])
    if agent.get("renamed"):
        base = {**base, "title": agent["title"]}
    base = {k: v for k, v in base.items() if k != "closed"}  # it is open again
    return {**base, "session": agent["session"], "pane": agent.get("pane_id"), "sid": agent.get("session_id"), "live": True, "bucket": where,
            "word": WORDS[where], "doing": doing, "line": line or _clip(said),
            "agent": agent,  # for _placed only
            "at": max(agent.get("last_active") or 0, base.get("at") or 0)}


def _own_title(meta: dict) -> dict:
    """For anyone but the owner, a run for someone else's neo without that person's words (its title quotes them)."""
    kind = str(meta.get("kind") or "")
    if not kind.startswith("a2a"):
        return meta
    title = "Work for a colleague's neo" if kind == "a2a-work" else "Answer to a colleague's neo"
    return {**meta, "private": True, "title": title, "prompt": title, "conclusion": {**(meta.get("conclusion") or {}), "line": ""}}


def _found(words: list[str], *texts) -> bool:
    text = " ".join(str(t or "") for t in texts).lower()
    return all(w in text for w in words)


def _placed(viewer: Optional[str], rows: list[dict], metas: dict) -> list[dict]:
    """Each row with what it asks of the person now: "group" (you, progress, close), "word", "prs", "later" (its
    reminder) and "headline" (its goal in a few words, when neo wrote a card about it)."""
    from . import cards

    outcomes.refresh()
    since, put_off = time.time() - DAYS * 86400, reminders.runs()
    known, marks, written, now = outcomes.STORE.read(), reminders.STORE.read(), cards.STORE.read(), time.time()
    out = []
    for row in rows:
        row = dict(row)
        agent, run_id = row.pop("agent", None) or {}, row["id"] or row.pop("run", None)
        meta = metas.get(run_id) or (_meta(run_id) if run_id else None)
        found = outcomes.of_run(meta, known) if meta else None
        if found and not _recent(meta, since) and run_id not in put_off:
            found["checked"] = True  # an old one a search found: nobody reads its log any more, what is known is all there is
        keys = [k for k in (row.get("sid") and f"agent:{row['sid']}", run_id and f"run:{run_id}") if k]
        stands, card = _stands(row, meta, keys, written, agent, now)
        group, word = outcomes.place(stands, found)
        until = max((t for t in (reminders.of(viewer, k, row["at"], marks, now) for k in keys) if t), default=None)
        extra = {"group": group, "word": word, "prs": outcomes.shown(found["prs"]) if found else []}
        if until and until > now and group == "you":
            extra.update(group="progress", word="Reminder set", later=until)
        elif until and group == "you":
            extra["reminded_at"] = until
        if card.get("headline") and not str(row.get("kind") or "").startswith("a2a"):
            extra["headline"] = card["headline"]
        out.append({**row, **extra})
    return out


def _meta(run_id: str) -> Optional[dict]:
    try:
        return Run(run_id).meta()
    except (OSError, ValueError):
        return None


def _stands(row: dict, meta: Optional[dict], keys: list[str], written: dict, agent: dict, now: float) -> tuple[str, dict]:
    """(where the task stands, its card): its bucket, unless Home knows better. A task that ended without saying how can
    have a card with an open question (home.needs_of), and one whose question the person closed on Home is answered."""
    from . import home

    card = next((written[k] for k in keys if k in written), {})
    where = row["bucket"]
    if where == "done" and meta and not row["id"]:  # an agent neo started, whose run is not on this list
        where = BY_CONCLUSION.get((meta.get("conclusion") or {}).get("state"), "done")
    if where == "running":
        return where, card
    seen = lambda key: fleet.seen.get(key) or 0.0  # noqa: E731
    asks = agent.get("attention") if agent.get("attention") in home.DECIDE_ATTENTION else None
    if where != "done":
        if asks in ("approve", "stuck") or not any(seen(home.waiting_key(k)) >= row["at"] for k in keys):
            return where, card
        return ("idle" if agent else "done"), card
    for key in keys:
        kind = key.split(":")[0]
        needs, _, _ = home.needs_of({"key": key, "kind": kind, "at": row["at"], "attention": asks, "source": row.get("source"),
                                     "last_text": agent.get("last_text") or "", "prompts": agent.get("prompts"), "now": now,
                                     "conclusion": (meta or {}).get("conclusion")}, written.get(key), seen)
        if needs in ("you", "unfinished"):
            return ("needs" if needs == "you" else "stopped"), card
        if needs == "others":
            return "waiting", card
    return where, card


def listing(viewer: Optional[str], q: str = "", automatic: bool = False) -> dict:
    """{"rows": newest activity first, then those the person closed ("closed": true), "total": how many are not closed}. viewer: whose dashboard this is (fleet.owns)."""
    from .people import is_owner

    owner = viewer == fleet.EVERYONE or is_owner(viewer)
    words = q.lower().split()
    since = time.time() - DAYS * 86400
    agents = open_agents() if owner else None
    put_off = reminders.STORE.read()

    def wanted(meta: dict) -> bool:
        if not fleet.owns(viewer, meta.get("slack_user")) or not (automatic or is_task(meta)):
            return False
        if words:
            meta = meta if owner else _own_title(meta)
            return _found(words, meta.get("id"), meta.get("title"), meta.get("prompt"), (meta.get("conclusion") or {}).get("line"), _repo(meta.get("cwd")))
        return _recent(meta, since) or reminders.has(viewer, f"run:{meta['id']}", put_off)  # it has to come back

    marks = _put_away.read()
    by_agent, rows, metas = {}, [], {}
    for meta in list_runs(sys.maxsize, match=wanted):
        metas[meta["id"]] = meta
        row = _run_row(meta if owner else _own_title(meta), agents)
        if is_put_away(meta, row["bucket"], viewer, marks):
            row["closed"] = True
        name = (meta.get("herdr_session"), meta.get("herdr_agent"))
        if agents and is_live(meta) and name in agents:
            by_agent[name] = row
        else:
            rows.append(row)
    for name, agent in (agents or {}).items():
        row = by_agent.get(name)
        if row or not words or _found(words, agent.get("title"), agent.get("name"), agent.get("repo"), agent.get("last_text")):
            rows.append(_agent_row(agent, row))
    rows = [r for r in rows if words or r["live"] or r["at"] >= since or reminders.has(viewer, f"run:{r['id']}", put_off)]
    rows.sort(key=lambda r: -r["at"])
    rows = _placed(viewer, rows, metas)
    listed = [r for r in rows if not r.get("closed")]
    late = [r for r in listed[SHOWN:] if r["group"] == "you" or r.get("later")]  # the cut never drops what needs the person
    return {"rows": listed[:SHOWN] + late + [r for r in rows if r.get("closed")][:SHOWN], "total": len(listed)}
