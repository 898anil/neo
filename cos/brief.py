"""The morning brief: one Claude run that reads your calendar, mail, Slack, GitHub, Sentry and
agents, and writes what needs you today. It is an ordinary run (kind "brief"), so it shows up in
History with every step it took.

start() is the owner's; start_for() is another person's own, in their own account with their own
Claude login and nothing of the owner's lent (it reads their mail and calendar, never the owner's).
Their briefs carry slack_user; the owner's don't."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from typing import Callable, Optional

from . import accounts, fleet, people
from .config import owner_fields, read_prompt, workdir
from .runner import Run, claude_available, list_runs

_lock = threading.Lock()
FINDINGS_SHOWN = 3


def _agents_summary() -> str:
    try:
        rows = fleet.agents()
    except Exception:  # noqa: BLE001 - the brief still works without it
        return "My coding agents: (could not be listed)." + _findings_summary()
    if not rows:
        return "My coding agents: none running." + _findings_summary()
    lines = ["My coding agents right now:"]
    for a in rows:
        said = " ".join((a.get("last_text") or "").split())[:160]
        state = "asked me something" if a.get("asks") else a["status"]
        lines.append(f"- {a['title']} ({a['repo']}, {a['engine']}): {state}. Last said: {said}")
    return "\n".join(lines) + _findings_summary()


def _findings_summary() -> str:
    """Problems my watches found that nobody has handled yet (they already checked Sentry and logs)."""
    from . import watches

    try:
        rows = [f for f in watches.open_findings(people.owner_id() or "*") if f["severity"] != "low"]
    except Exception:  # noqa: BLE001
        return ""
    days = 3 if datetime.now().weekday() == 0 else 1  # no brief at the weekend
    fixed = [f["title"] for f in watches.closed_findings(people.owner_id() or "*")
             if f["severity"] == "high" and f["status"] == "resolved" and watches._age_days(f, "status_at") <= days]
    done = f"\n\nSerious problems my watches checked again and closed as fixed (one line under Production): {'; '.join(fixed[:5])}." if fixed else ""
    if not rows:
        return "\n\nMy watches (production, costs, CI) have nothing that needs me." + done
    lines = ["", "", "From my watches (already checked; put these under Production, in this order, and no others from Sentry or logs):"]
    for f in rows[:FINDINGS_SHOWN]:
        state = "an agent is on it" if f["status"] == "working" else "new"
        lines.append(f"- [{f['severity']}] {f['title']} ({f['watch']}, {state}, last seen {f['last_seen'][:10]}) {f.get('link') or ''}".rstrip())
    return "\n".join(lines) + done


def running() -> Optional[dict]:
    for meta in list_runs(40):
        if meta.get("kind") == "brief" and not meta.get("slack_user") and meta["status"] in ("queued", "running"):
            return meta
    return None


def start(source: str = "dashboard", on_done: Optional[Callable[[dict], None]] = None) -> Optional[dict]:
    """Start a brief in the background (or return the one already running)."""
    with _lock:
        current = running()
        if current:
            return current
        if source == "schedule" and not claude_available()[0]:
            return None
        now = datetime.now()
        template = read_prompt("brief.md") or "Write my morning brief for {date}.\n\n{agents}"
        prompt = template.format(date=now.strftime("%-d %B %Y"), weekday=now.strftime("%A"), agents=_agents_summary(), **owner_fields())
        run = Run.create("claude", prompt, workdir(), "full", source=source, extra={"kind": "brief", "title": "Morning brief"})

    def work():
        try:
            meta = run.execute()
        except Exception as exc:  # noqa: BLE001 - recorded in the run
            run.append_event({"kind": "error", "title": "Brief failed", "body": repr(exc), "data": {}}, 1)
            meta = run.update_meta(status="failed", pid=None)
        if on_done:
            on_done(latest() or meta)

    threading.Thread(target=work, daemon=True, name=f"brief-{run.id}").start()
    return run.meta()


def _their_runs(user: str, hours: int = 24) -> str:
    """What this person's own agents did lately, for their brief (they have no fleet of live agents)."""
    since = datetime.now().timestamp() - hours * 3600
    rows = []
    for meta in list_runs(300):
        if meta.get("slack_user") != user or meta.get("kind") == "brief":
            continue
        try:
            if datetime.fromisoformat(meta["created_at"]).timestamp() < since:
                continue
        except (KeyError, ValueError):
            continue
        what = meta.get("title") or " ".join((meta.get("prompt") or "").split()[-25:])
        rows.append(f"- {what[:160]} ({meta['status']}) {meta.get('slack_url') or ''}".rstrip())
    if not rows:
        return "Your neo agents: nothing in the last day."
    return "Your neo agents in the last day:\n" + "\n".join(rows[:12])


def start_for(user: str, account: str, name: str, now: datetime,
              on_done: Optional[Callable[[dict], None]] = None) -> dict:
    """This person's own brief, in their account, for their day (now: their local time)."""
    template = read_prompt("brief.md") or "Write my morning brief for {date}.\n\n{agents}"
    who = {"owner": name, "Owner": name[:1].upper() + name[1:], "owner_intro": name}
    prompt = template.format(date=now.strftime("%-d %B %Y"), weekday=now.strftime("%A"), agents=_their_runs(user), **who)
    run = Run.create("claude", prompt, accounts.cwd_for(account, None), "full", source="schedule",
                     extra={"kind": "brief", "title": f"Morning brief for {name}", "account": account,
                            "slack_user": user, "lend": False})

    def work():
        try:
            meta = run.execute()
        except Exception as exc:  # noqa: BLE001 - recorded in the run
            run.append_event({"kind": "error", "title": "Brief failed", "body": repr(exc), "data": {}}, 1)
            meta = run.update_meta(status="failed", pid=None)
        try:
            if on_done:
                on_done({**meta, "text": _final_text(run.id) if meta.get("status") == "done" else ""})
        finally:
            forget(run)

    threading.Thread(target=work, daemon=True, name=f"brief-{run.id}").start()
    return run.meta()


def forget(run: Run) -> None:
    """Once a person's brief went to their DM, keep only the run's record: what it read from their mail,
    calendar and Slack must not stay in neo's runs, which the owner's dashboard shows."""
    for path in run.dir.iterdir():
        if path.name != "meta.json" and path.is_file():
            path.unlink(missing_ok=True)
    (run.dir / "events.jsonl").write_text(json.dumps(
        {"kind": "text", "title": "Sent by DM", "body": "This brief went to its owner by DM; its contents aren't kept.",
         "data": {}}) + "\n")


def _final_text(run_id: str) -> str:
    text = ""
    with (Run(run_id).dir / "events.jsonl").open() as fh:
        for line in fh:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event["kind"] in ("result", "text") and event.get("body"):
                text = event["body"]
    return text


def latest() -> Optional[dict]:
    """The newest finished brief, plus whether a new one is being written right now (the old
    one stays visible meanwhile)."""
    writing, done = None, None
    for meta in list_runs(200):
        if meta.get("kind") != "brief" or meta.get("slack_user"):
            continue
        if meta["status"] in ("queued", "running") and not writing:
            writing = meta
        elif meta["status"] == "done":
            done = meta
            break
    if not writing and not done:
        return None
    out = {"writing": bool(writing), "writing_run_id": writing["id"] if writing else None}
    if done:
        out.update(run_id=done["id"], created_at=done["created_at"], text=_final_text(done["id"]),
                   cost_usd=done.get("cost_usd"))
    return out
