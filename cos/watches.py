"""Watches: standing jobs that look at something on a schedule (Sentry, production logs, CI) and
report what they found as findings you can act on.

A watch is a headless Claude run that can only read: its tools are limited to READ_ONLY_TOOLS by
Claude's own permission system (--allowedTools; anything else is refused), and it answers in a
fixed JSON shape (--json-schema), so findings are data rather than prose to scrape. Each check is
an ordinary run (kind "watch") and shows in History with every step it took.

A finding does not stay open for ever. One not seen for RECHECK_DAYS is looked at again by its own watch, which closes
it only with proof, and a low or medium one that look did not find either closes after CLOSE_DAYS (sweep): "nobody
looked" is never taken for "not seen". A closed problem
that comes back is a new one again; one the person ignored comes back only when it got clearly worse.

Files in COS_HOME: watches.json (what to watch), findings.json (what was found, by id).
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import system_watches
from .config import workdir
from .runner import Run, claude_available, cos_home, list_runs, now_iso

EVERY = (30, 60, 120, 240, 360, 1440)  # minutes; 360 in work hours is twice a day, 08:00 and 14:00
HOURS = ("work", "always")  # work: Monday to Friday, 08:00 to 20:00 local time
SEVERITIES = ("high", "medium", "low")
OPEN = ("new", "working")
RECHECK_DAYS = 7
CLOSE_DAYS = 14
CLEAN_DAYS = 7  # two rechecks this far apart that both find nothing close a finding, also a high one
RECHECK_MOST = 8  # old findings one check looks at again
SWEEP_EVERY = 3600  # seconds
MOST_LATER_DAYS = 60
CLOSED_SHOWN = 20
MAX_INSTRUCTIONS = 4000

# What a watch may use. Claude refuses every other tool (and every other shell command).
READ_ONLY_TOOLS = [
    "Read", "Grep", "Glob", "ToolSearch",
    "mcp__claude_ai_Sentry", "mcp__neo_sentry",
    "Bash(gcloud logging read:*)", "Bash(gcloud logging logs list:*)", "Bash(gcloud projects list:*)",
    "Bash(gcloud config list:*)", "Bash(gcloud container clusters list:*)",
    "Bash(doppler me:*)", "Bash(doppler projects list:*)", "Bash(doppler configs list:*)",
    "Bash(doppler secrets get:*)",
    "Bash(kubectl get:*)", "Bash(kubectl describe:*)", "Bash(kubectl logs:*)", "Bash(kubectl top:*)",
    "Bash(kubectl config get-contexts:*)",
    "Bash(gh run list:*)", "Bash(gh run view:*)", "Bash(gh pr list:*)", "Bash(gh pr view:*)",
    "Bash(gh pr checks:*)", "Bash(gh issue list:*)", "Bash(gh issue view:*)", "Bash(gh repo list:*)",
    "Bash(git log:*)", "Bash(git show:*)", "Bash(git diff:*)", "Bash(git status:*)", "Bash(git blame:*)",
    "Bash(jq:*)", "Bash(sort:*)", "Bash(uniq:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(wc:*)",
    "Bash(grep:*)", "Bash(cut:*)", "Bash(date:*)", "Bash(ls:*)", "Bash(cat:*)",
    "Bash(stat:*)", "Bash(tr:*)", "Bash(column:*)", "Bash(file:*)", "Bash(du:*)",
    # No sed or awk rules: they can write files (sed -i, awk system()). The readonly-allow hook
    # approves the read-only forms of those.
]
# Tools of an allowed connector that change things.
DENIED_TOOLS = ["mcp__claude_ai_Sentry__update_issue"]
# More that one of the owner's watches may use: "tools" in watches.json (save() never takes it from a request).
EXTRA_TOOLS = {"billing": "Bash(neo-billing:*)"}  # deploy/linux/neo-billing: cost totals, no SQL

FINDINGS_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "Two or three sentences: what you checked and the overall state."},
        "blind": {"type": "string", "description": "Empty, unless a read you needed was refused or failed and you got no answer another way: "
                  "then what, and the error, in one sentence. Not for data you chose not to read."},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "Stable id for this problem, e.g. a Sentry short id or service:error-signature"},
                    "title": {"type": "string"},
                    "severity": {"type": "string", "enum": list(SEVERITIES)},
                    "what": {"type": "string", "description": "What is happening and its impact, with numbers"},
                    "evidence": {"type": "string", "description": "Counts, first and last seen, a short sample of the error or stack trace"},
                    "link": {"type": "string", "description": "URL to the issue, log query or run; empty if none"},
                    "repo": {"type": "string", "description": "GitHub repo it most likely lives in (owner/name), or empty"},
                    "next_step": {"type": "string", "description": "Instructions a coding agent can follow to find the root cause and fix it"},
                    "worse": {"type": "boolean", "description": "true only for a problem already known that got clearly worse since"},
                },
                "required": ["key", "title", "severity", "what", "evidence", "link", "repo", "next_step"],
            },
        },
        "rechecked": {
            "type": "array",
            "description": "One entry for each problem you were asked to look at again",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "state": {"type": "string", "enum": ["fixed", "still", "not_seen", "unknown"]},
                    "proof": {"type": "string", "description": "One sentence: what you looked at and what it showed"},
                },
                "required": ["key", "state", "proof"],
            },
        },
    },
    "required": ["summary", "findings"],
}


def templates() -> list[dict]:
    """The built-in watches, read from the environment at call time. Production reads Sentry, and the error
    logs too when it knows the GCP project (NEO_GCP_PROD_PROJECT); CI checks NEO_GITHUB_ORG's repositories, else the ones
    under the working directory."""
    project = os.environ.get("NEO_GCP_PROD_PROJECT", "").strip()
    org = os.environ.get("NEO_GITHUB_ORG", "").strip()
    repos = (f"the {org} repositories" if org
             else "the GitHub repositories under the working directory")
    logs = (
        "\n\n2. Error logs. Most lines at severity ERROR are really INFO written to "
        "stderr, and stack traces arrive one line per entry, so count error signatures with this pipeline "
        "(set --freshness to the window since the last check):\n"
        "gcloud logging read 'severity>=ERROR AND resource.type=\"k8s_container\" AND NOT "
        "resource.labels.namespace_name=(\"monitoring\" OR \"kube-system\" OR \"gke-managed-system\" OR \"gmp-system\") "
        "AND NOT textPayload=~\"^(INFO|DEBUG|WARNING)[: ]\" AND NOT textPayload=~\"^[[:space:]^]\" AND "
        "(textPayload=~\"(Error|Exception|error|failed|Failed|FATAL|panic)\" OR jsonPayload.message=~\"(Error|Exception|error|failed)\")' "
        f"--project {project} --freshness=6h --limit 20000 "
        "--format='value(resource.labels.container_name,textPayload,jsonPayload.message)' "
        "| sed -E 's/[0-9a-f]{8}-[0-9a-f-]{27,}/<id>/g; s/[0-9]{2,}/N/g' | cut -c1-150 | sort | uniq -c | sort -rn | head -80\n"
        "Then read a few full entries for the signatures that matter. Skip steady known noise. Include counts, a sample "
        "message, and a Logs Explorer link.\n\n"
        "Sentry and the logs often show the same problem: report it once, with both links."
    ) if project else ""
    return [
        {
            "id": "production", "name": "Production", "every": 360, "hours": "work", "enabled": True,
            "instructions": (
                "Problems in production since the last check that are new, spiking, or clearly hurting users.\n\n"
                f"{'1. ' if project else ''}New and regressed Sentry issues (use the Sentry connector). "
                "Ignore issues that are resolved, ignored, or only seen once with no users affected. "
                "Include the Sentry link, event and user counts, first and last seen, the culprit, "
                f"and the top in-app stack frame.{logs}"
            ),
        },
        {
            "id": "ci-main", "name": "CI on main", "every": 240, "hours": "work", "enabled": False,
            "instructions": (
                f"Failing GitHub Actions runs on the default branch of {repos} since the last check "
                "(`gh run list -R <repo> --branch main --status failure`). For each failure include the workflow, the "
                "failing job and step, the error from `gh run view <id> --log-failed`, and the run link."
            ),
        },
    ]


_lock = threading.RLock()
_held = 0  # how deep this thread is in _locked(): only the outermost takes the file lock


@contextmanager
def _locked():
    """One reader-and-writer at a time of watches.json and findings.json, also across processes (the dashboard can be its
    own: python -m cos serve)."""
    global _held
    with _lock:
        if _held:
            _held += 1
            try:
                yield
            finally:
                _held -= 1
            return
        with (cos_home() / "watches.lock").open("a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            _held = 1
            try:
                yield
            finally:
                _held = 0


# Called with (watch, run_meta, new_findings) after every check; the Slack bot sets it to post them.
on_checked: Optional[Callable[[dict, dict, list[dict]], None]] = None


def _file(name: str) -> Path:
    return cos_home() / name


def _read(name: str, default):
    try:
        return json.loads(_file(name).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _write(name: str, data) -> None:
    tmp = _file(name).with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(_file(name))


# ------------------------------------------------------------------ watches


def load() -> list[dict]:
    """Every watch. The first time, the built-in ones (Production on, CI off)."""
    with _locked():
        data = _read("watches.json", None)
        if data is None:
            data = templates()
            _write("watches.json", data)
        return data


def get(watch_id: str) -> Optional[dict]:
    return next((w for w in load() if w["id"] == watch_id), None)


def _update(watch_id: str, **fields) -> None:
    with _locked():
        rows = load()
        for w in rows:
            if w["id"] == watch_id:
                w.update(fields)
        _write("watches.json", rows)


MAX_PER_PERSON = 3  # watches someone other than the owner may keep (they run on the owner's quota)


def owned_by(user: str) -> list[dict]:
    """Watches a person added from Slack; their findings go to that person's DM."""
    return [w for w in load() if w.get("owner") == user]


def save(data: dict) -> dict:
    """Create a watch (no id) or change one. Raises ValueError on bad input. A new watch with an
    "owner" (a Slack id) is that person's: findings go to their DM, see owned_by()."""
    name = " ".join(str(data.get("name", "")).split())[:60]
    instructions = str(data.get("instructions", "")).strip()
    try:
        every = int(data.get("every", 120))
    except (TypeError, ValueError):
        every = 0
    hours = str(data.get("hours", "work"))
    if not name:
        raise ValueError("give the watch a name")
    if not instructions or len(instructions) > MAX_INSTRUCTIONS:
        raise ValueError(f"say what to watch (up to {MAX_INSTRUCTIONS} characters)")
    if every not in EVERY:
        raise ValueError(f"every must be one of {EVERY} minutes")
    if hours not in HOURS:
        raise ValueError(f"hours must be one of {HOURS}")
    fields = {"name": name, "instructions": instructions, "every": every, "hours": hours,
              "enabled": bool(data.get("enabled", True))}
    with _locked():
        rows = load()
        watch_id = data.get("id")
        if watch_id:
            watch = next((w for w in rows if w["id"] == watch_id), None)
            if not watch:
                raise ValueError("no such watch")
            watch.update(fields)
        else:
            base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "watch"
            watch_id, n = base, 2
            while any(w["id"] == watch_id for w in rows):
                watch_id, n = f"{base}-{n}", n + 1
            watch = {"id": watch_id, **fields, "created_at": now_iso()}
            owner = data.get("owner")
            if owner:
                from .people import is_owner, valid_user
                if not valid_user(owner):
                    raise ValueError("owner must be a Slack user id")
                if not is_owner(owner) and sum(w.get("owner") == owner for w in rows) >= MAX_PER_PERSON:
                    raise ValueError(f"you already have {MAX_PER_PERSON} watches; remove one first")
                watch["owner"] = owner
            rows.append(watch)
        _write("watches.json", rows)
        return watch


def restore(watch: dict) -> None:
    """Put a removed watch back exactly as it was, id and owner included (Undo)."""
    with _locked():
        _write("watches.json", [w for w in load() if w["id"] != watch["id"]] + [watch])


def delete(watch_id: str) -> None:
    """Its findings go too: a new watch can reuse the id (it comes from the name), and must not inherit
    another person's findings."""
    with _locked():
        _write("watches.json", [w for w in load() if w["id"] != watch_id])
        store = _findings()
        kept = {fid: f for fid, f in store.items() if f.get("watch_id") != watch_id}
        if len(kept) != len(store):
            _write("findings.json", kept)


def in_hours(watch: dict, now: datetime) -> bool:
    if watch.get("hours") == "always":
        return True
    if watch.get("timezone"):
        try:
            now = now.astimezone(ZoneInfo(watch["timezone"]))
        except (ZoneInfoNotFoundError, ValueError):
            return False
    return now.weekday() < 5 and 8 <= now.hour < 20


def due(now: Optional[datetime] = None) -> list[dict]:
    """Enabled watches whose time has come and that are not already checking."""
    now = now or datetime.now()
    out = []
    for w in load():
        if not w.get("enabled") or not in_hours(w, now) or running(w["id"]):
            continue
        last = w.get("last_started_at")
        if last:
            try:
                if now - datetime.fromisoformat(last) < timedelta(minutes=int(w.get("every") or 120)):
                    continue
            except ValueError:
                pass
        out.append(w)
    return out


def running(watch_id: str) -> Optional[dict]:
    for meta in list_runs(60):
        if meta.get("kind") == "watch" and meta.get("watch_id") == watch_id and meta["status"] in ("queued", "running"):
            return meta
    return None


def _since(watch: dict) -> str:
    last = watch.get("last_ok_at")
    if not last:
        return "never checked before: look at the last 24 hours"
    try:
        minutes = int((datetime.now() - datetime.fromisoformat(last)).total_seconds() // 60) + 5
    except ValueError:
        return "unknown: look at the last 24 hours"
    last_time = datetime.fromisoformat(last)
    if watch.get("timezone"):
        try:
            last_time = last_time.astimezone(ZoneInfo(watch["timezone"]))
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return f"{last_time.strftime('%Y-%m-%d %H:%M')} local time, about {minutes} minutes ago (use a window of {minutes}m)"


def _known(watch_id: str) -> list[dict]:
    return [f for f in _findings().values() if f["watch_id"] == watch_id]


def prompt(watch: dict) -> str:
    known = _known(watch["id"])
    again = to_recheck(known)
    asked = {f["id"] for f in again}
    known.sort(key=lambda f: f["last_seen"], reverse=True)
    known.sort(key=lambda f: f["status"] == "resolved")  # closed ones only if there is room
    said = {"dismissed": "dismissed by me", "resolved": "closed since"}
    lines = [f"- {f['key']}: {f['title']} ({said.get(f['status'], 'already reported')})" for f in known if f["id"] not in asked][:60]
    now = datetime.now()
    if watch.get("timezone"):
        try:
            now = now.astimezone(ZoneInfo(watch["timezone"]))
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return "\n".join([
        f'You are my "{watch["name"]}" watch. Check the following and report what needs an engineer.',
        "",
        "What to watch:",
        watch["instructions"],
        "",
        f"Now: {now.strftime('%Y-%m-%d %H:%M')} local time. Last check: {_since(watch)}.",
        "",
        "Problems already known (reuse the exact key when you see the same problem again; report a dismissed "
        "one only if it got clearly worse, and then set worse to true; report a closed one when it is back):" if lines else "No problems are known yet.",
        *lines,
        *(["",
            "Also look at these again. They are open but were not seen lately. Answer for each in \"rechecked\", not in findings:",
            *(f"- {f['key']}: {f['title']} (last seen {f['last_seen'][:10]}){' ' + f['link'] if f.get('link') else ''}\n  {' '.join((f.get('what') or '').split())[:300]}"
              for f in again),
            "fixed: only with proof, such as the fix is live, or the same code ran since without the error. Not seeing it in a "
            "short window is not proof. still: it happens today. not_seen: you read its source for the last 7 days and it was not "
            "there, but nothing proves a fix. unknown: you could not read its source, or could not tell."] if again else []),
        "",
        "Rules:",
        "- Read only. Do not change anything anywhere: no resolving, assigning, commenting, deploying or pushing.",
        "- Shell: one command per Bash call, no `cd` (use absolute paths or --project flags), and the Read "
        "tool instead of cat/head/sed on files. A refused command costs a turn you may not get back.",
        "- Report problems that need an engineer, not noise. One finding per distinct problem; group repeats.",
        "- severity: high = users affected now or data at risk; medium = a real bug with limited impact; low = worth knowing.",
        "- key: stable across checks (a Sentry short id, or service:error-signature).",
        "- next_step: concrete instructions a coding agent can follow to find the root cause and fix it "
        "(which repo, where to look, how to reproduce).",
        "- Nothing wrong: return no findings and say so in the summary.",
        "- blind: only when a read you needed was refused or failed, so you cannot tell. Never call that healthy. Leave it empty when you could tell.",
    ])


def cli_args(watch: Optional[dict] = None) -> tuple[list[str], list[str]]:
    """(every turn, first turn only): tools limited to reading; the answer in the findings shape."""
    from .people import is_owner

    extra = [t.strip() for t in os.environ.get("NEO_WATCH_TOOLS", "").split(",") if t.strip()]
    if watch and (not watch.get("owner") or is_owner(watch["owner"])):
        extra += [EXTRA_TOOLS[t] for t in watch.get("tools") or [] if t in EXTRA_TOOLS]
    every_turn = ["--allowedTools", ",".join(READ_ONLY_TOOLS + extra), "--disallowedTools", ",".join(DENIED_TOOLS)]
    return every_turn, ["--json-schema", json.dumps(FINDINGS_SCHEMA)]


def start(watch_id: str, source: str = "schedule") -> Optional[dict]:
    """Check now in the background (or return the check already running)."""
    with _locked():
        watch = get(watch_id)
        if not watch:
            raise ValueError("no such watch")
        current = running(watch_id)
        if current:
            return current
        if source == "schedule" and not claude_available()[0]:
            return None
        from . import accounts
        cwd, extra = workdir(), {}
        if accounts.isolated(watch.get("owner")):  # someone's own watch runs in their own account (cos/accounts.py)
            from .people import name, role
            if role(watch["owner"]) == "blocked":
                return None
            account = accounts.ensure(watch["owner"], name(watch["owner"]))
            # their role decides what of the owner's is lent to it (GitHub to full only), as for their runs
            cwd, extra = accounts.cwd_for(account, None), {"account": account, "slack_user": watch["owner"],
                                                           "role": role(watch["owner"])}
        every_turn, first_turn = cli_args(watch)
        if watch.get("owner"):
            from .people import is_owner
            if not is_owner(watch["owner"]):
                # Someone else's watch: without the owner's settings, whose allow list would let a
                # "readonly" run edit, push and merge, only the read-only tools above can run.
                every_turn = ["--setting-sources", "", *every_turn]
        asked = [f["id"] for f in to_recheck(_known(watch_id))]
        run = Run.create("claude", prompt(watch), cwd, "readonly", source=source,
                         extra={"kind": "watch", "watch_id": watch_id, "watch_asked": asked, "title": f"Watch: {watch['name']}",
                                "cli_args": every_turn, "first_turn_args": first_turn, **extra})
        _update(watch_id, last_started_at=datetime.now().isoformat(timespec="seconds"), last_run_id=run.id)

    def work():
        try:
            run.execute()
        except Exception as exc:  # noqa: BLE001 - recorded in the run
            run.append_event({"kind": "error", "title": "Watch failed", "body": repr(exc), "data": {}}, 1)
            run.update_meta(status="failed", pid=None)
        checked(run)

    threading.Thread(target=work, daemon=True, name=f"watch-{watch_id}").start()
    return run.meta()


# ------------------------------------------------------------------ findings


def _findings() -> dict:
    data = _read("findings.json", {})
    return data if isinstance(data, dict) else {}


def finding_id(watch_id: str, key: str) -> str:
    return hashlib.sha1(f"{watch_id}\0{key.strip().lower()}".encode()).hexdigest()[:12]


def parse_result(run: Run) -> Optional[dict]:
    """The watch's answer: Claude's structured_output, else the final text as JSON."""
    answer = None
    try:
        with (run.dir / "raw.jsonl").open() as fh:
            for line in fh:
                if '"structured_output"' not in line and '"result"' not in line:
                    continue
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(raw, dict) and raw.get("type") == "result":
                    answer = raw.get("structured_output") or answer
                    if answer is None and isinstance(raw.get("result"), str):
                        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw["result"].strip())
                        try:
                            answer = json.loads(text)
                        except json.JSONDecodeError:
                            pass
    except OSError:
        return None
    if not isinstance(answer, dict) or not isinstance(answer.get("findings"), list):
        return None
    return answer


def checked(run: Run) -> list[dict]:
    """A check ended (also one a previous bot process started): record it and tell on_checked."""
    meta = run.meta()
    watch = get(meta.get("watch_id") or "") or {"id": meta.get("watch_id"), "name": meta.get("title", "Watch")}
    new = finish(watch, run, meta["created_at"]) if meta["status"] == "done" else []
    if on_checked:
        try:
            on_checked(watch, run.meta(), new)
        except Exception:  # noqa: BLE001 - a failed notification must not lose the findings
            logging.getLogger("neo").exception("watch notification failed")
    return new


def finish(watch: dict, run: Run, started: str) -> list[dict]:
    """Record a finished check: merge its findings into what we know. Returns what is news: new problems, closed ones
    that are back, and known or ignored ones that got worse."""
    answer = parse_result(run)
    if answer is None:
        run.update_meta(watch_summary="The watch did not return findings in the expected shape; open the run to see why.")
        return []
    new, closed, seen = [], [], set()
    with _locked():
        store = _findings()
        now = now_iso()
        ids = {str(f.get("key", "")).strip().lower(): fid for fid, f in store.items() if f.get("watch_id") == watch["id"]}
        for item in answer["findings"]:
            if not isinstance(item, dict) or not str(item.get("key", "")).strip():
                continue
            key = str(item["key"])[:200]
            fid = ids.get(key.strip().lower()) or finding_id(watch["id"], str(item["key"]))
            fields = {k: str(item.get(k) or "")[:4000] for k in ("title", "what", "evidence", "link", "repo", "next_step")}
            fields["severity"] = item.get("severity") if item.get("severity") in SEVERITIES else "medium"
            seen.add(fid)
            f = store.get(fid)
            if f is None:
                store[fid] = {"id": fid, "watch_id": watch["id"], "watch": watch["name"], "key": key,
                              **fields, "status": "new", "first_seen": now, "last_seen": now, "times_seen": 1,
                              "run_id": run.id, "work": None}
                new.append(store[fid])
                continue
            worse = item.get("worse") is True or (fields["severity"] == "high" and f.get("severity") != "high")
            f.update(fields, last_seen=now, run_id=run.id, times_seen=f.get("times_seen", 1) + 1)
            f.pop("clean_at", None)
            if worse:
                f.pop("later", None)
            if f["status"] == "resolved" or (f["status"] == "dismissed" and worse):
                _reopen(f, now)
                new.append(f)
            elif worse and f["status"] in OPEN:  # also while an agent is on it
                new.append(f)
        again = {str(i.get("key", ""))[:200].strip().lower(): i for i in answer.get("rechecked") or [] if isinstance(i, dict)}
        for fid in run.meta().get("watch_asked") or []:  # only what it was asked about
            f = store.get(fid)
            if not f or fid in seen or f["status"] not in OPEN:
                continue
            f["rechecked_at"] = now  # also without an answer: the others get their turn
            item = again.get(f["key"].strip().lower()) or {}
            proof = str(item.get("proof") or "").strip()[:500]
            if not proof:
                continue
            f["recheck"] = proof
            # The first clean look since it was last seen. One from before clean_at existed counts too.
            clean = f.get("clean_at") or (f["looked_at"] if _looked_again(f) else None)
            if item.get("state") in ("fixed", "still", "not_seen"):
                f["looked_at"] = now  # its source was read; rechecked_at alone only says it had its turn
            if item.get("state") == "still":
                f["last_seen"] = now
                f.pop("clean_at", None)
            elif item.get("state") == "fixed":
                closed.append(_close(f, f"Checked again: {proof}", now))
            elif item.get("state") == "not_seen":
                f["clean_at"] = clean or now
                if _age_days(f, "clean_at") >= CLEAN_DAYS:
                    closed.append(_close(f, f"Two clean checks at least {CLEAN_DAYS} days apart. The last: {proof}", now))
        _write("findings.json", store)
    _drop_loops(closed)
    blind = " ".join(str(answer.get("blind") or "").split())[:300]
    run.update_meta(watch_blind=blind, watch_summary=str(answer.get("summary") or "")[:2000], watch_found=len(answer["findings"]),
                    watch_new=len(new), watch_closed=len(closed))
    try:  # when this check started, in local time (the next check looks from there)
        started = datetime.fromisoformat(started).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
    except ValueError:
        started = datetime.now().isoformat(timespec="seconds")
    # A check that could not see leaves last_ok_at alone: the next one then covers that time too.
    _update(watch["id"], blind=blind, **({} if blind else {"last_ok_at": started, "blind_told": False}))
    return new


def tell_blind(watch_id: str) -> bool:
    """Whether to say that this watch can't see: once, until a check can see again."""
    with _locked():
        watch = get(watch_id)
        if not watch or not watch.get("blind") or watch.get("blind_told"):
            return False
        _update(watch_id, blind_told=True)
        return True


def _age_days(f: dict, *fields: str) -> float:
    """Days since the latest of these times of a finding."""
    times = [float(f[n]) for n in fields if isinstance(f.get(n), (int, float))]
    for name in fields:
        try:
            at = datetime.fromisoformat(str(f.get(name) or "").replace("Z", "+00:00"))
            times.append(at.timestamp())
        except ValueError:
            continue
    return (time.time() - max(times)) / 86400 if times else 0.0


def to_recheck(found: list[dict]) -> list[dict]:
    """The open findings a watch should look at again in its next check: not seen for a while, worst and oldest first."""
    old = [f for f in found if f["status"] in OPEN and _age_days(f, "last_seen", "rechecked_at", "status_at", "later") >= RECHECK_DAYS]
    old.sort(key=lambda f: (SEVERITIES.index(f["severity"]) if f.get("severity") in SEVERITIES else 1, f["last_seen"]))
    return old[:RECHECK_MOST]


def _close(f: dict, why: str, now: str) -> str:
    f.update(status="resolved", status_at=now, closed_why=why)
    f.pop("later", None)
    return f["id"]


def _reopen(f: dict, now: str) -> None:
    f.update(status="new", status_at=now)
    for k in ("closed_why", "later", "recheck", "rechecked_at", "looked_at", "clean_at"):
        f.pop(k, None)


def _drop_loops(fids: list[str]) -> None:
    """A closed or ignored finding needs no follow-up (one that already has a fix under way keeps its own)."""
    from . import loops

    for fid in fids:
        try:
            loops.close_untouched(loops._id(f"finding:{fid}"), "the finding was closed", "")
        except Exception:  # noqa: BLE001 - the finding itself is closed either way
            logging.getLogger("neo").exception("could not close the follow-up of finding %s", fid)


_swept_at = 0.0


def _looked_again(f: dict) -> bool:
    """Whether its watch looked for it since it was last seen, and did not find it. A system watch closes its own
    findings (sync_system); one whose job is gone from this machine has nobody left to look."""
    wid = str(f.get("watch_id", ""))
    if wid.startswith(SYSTEM):
        return not (system_watches.neo_dir() / wid[len(SYSTEM):]).is_dir()
    return bool(f.get("looked_at")) and f["looked_at"] > f["last_seen"]


def sweep(force: bool = False, unchecked: bool = False) -> int:
    """Close low and medium findings not seen for CLOSE_DAYS although their watch looked again; at most once an hour.
    High ones close only with proof or two clean rechecks (finish). unchecked: also those nobody looked for (a one-time cleanup the person asked for)."""
    global _swept_at
    if not force and time.monotonic() - _swept_at < SWEEP_EVERY and _swept_at:
        return 0
    _swept_at = time.monotonic()
    closed = []
    with _locked():
        store, now = _findings(), now_iso()
        for f in store.values():
            if (f.get("status") in OPEN and f.get("severity") != "high"
                    and _age_days(f, "last_seen", "status_at", "later") >= CLOSE_DAYS and (_looked_again(f) or (unchecked and not str(f.get("watch_id", "")).startswith(SYSTEM)))):
                closed.append(_close(f, f"Not seen for {CLOSE_DAYS} days", now))
        if closed:
            _write("findings.json", store)
    _drop_loops(closed)
    return len(closed)


def set_later(fid: str, until: Optional[float]) -> dict:
    """Keep a finding off the list until then (epoch seconds; None takes it back). It is back sooner if it gets worse."""
    if until is not None and (isinstance(until, bool) or not isinstance(until, (int, float))
                              or not time.time() < until <= time.time() + MOST_LATER_DAYS * 86400):
        raise ValueError(f"until must be a time in the next {MOST_LATER_DAYS} days")
    with _locked():
        store = _findings()
        if fid not in store or store[fid]["status"] not in OPEN:
            raise ValueError("no such open finding")
        if until is None:
            store[fid].pop("later", None)
        else:
            store[fid]["later"] = float(until)
        _write("findings.json", store)
        return store[fid]


SYSTEM = "system:"  # watch_id prefix of findings from neo's launchd watches (cos/system_watches.py)


def sync_system(rows: list[dict]) -> None:
    """Mirror the system watches' open breaches into findings: a new breach becomes a "new" card, a
    breach that cleared is marked "resolved" (unless an agent is working on it). A dismissed card stays
    dismissed while its breach is open (neowatch then stops posting it) and comes back if it recurs."""
    with _locked():
        store = _findings()
        now = now_iso()
        changed = False
        live: set[str] = set()
        checked: set[str] = set()  # watches whose full breach list we have
        present = {SYSTEM + Path(row["folder"]).name for row in rows}
        for row in rows:
            wid = SYSTEM + Path(row["folder"]).name
            if row.get("complete", True):
                checked.add(wid)
            for b in row.get("breaches") or []:
                key = str(b.get("key", ""))
                if not key.strip() or len(key) > 200:  # neowatch could not match a cut key to mute it
                    continue
                fid = finding_id(wid, key)
                live.add(fid)
                what = str(b.get("detail") or "")[:4000]
                severity = "high" if b.get("serious") else "medium"
                f = store.get(fid)
                if f is None or f.get("status") == "resolved":
                    store[fid] = {"id": fid, "watch_id": wid, "watch": row["name"], "key": key,
                                  "title": f"{row['name']}: {key}"[:200], "what": what, "evidence": "", "link": "",
                                  "repo": "", "next_step": "", "severity": severity, "status": "new",
                                  "first_seen": b.get("since") or now, "last_seen": now,
                                  "times_seen": (f or {}).get("times_seen", 0) + 1, "run_id": None, "work": None}
                    changed = True
                elif f.get("what") != what or f.get("severity") != severity:
                    f.update(what=what, severity=severity, last_seen=now)
                    changed = True
        for fid, f in store.items():
            wid = str(f.get("watch_id", ""))
            gone = (rows and wid not in present  # its job was removed, not just unreadable this time
                    and not (system_watches.neo_dir() / wid[len(SYSTEM):]).is_dir())
            if (wid.startswith(SYSTEM) and (wid in checked or gone) and fid not in live
                    and f.get("status") in ("new", "dismissed")):
                f.update(status="resolved", status_at=now)
                changed = True
        if changed:
            _write("findings.json", store)


def watch_owner(watch_id: str) -> Optional[str]:
    """Whose a watch (and so its findings) is: a person's Slack id, or None for the owner's (and system ones)."""
    watch = next((w for w in load() if w["id"] == watch_id), None)
    return (watch or {}).get("owner")


def finding_owner(f: dict) -> Optional[str]:
    return watch_owner(f.get("watch_id") or "")


def open_findings(viewer: Optional[str] = "*") -> list[dict]:
    """viewer: whose dashboard (cos/fleet.owns); "*" is everyone's."""
    from .fleet import owns

    system_watches.listing()  # cached; brings system watch breaches into the store
    rank = {s: i for i, s in enumerate(SEVERITIES)}
    now = time.time()
    rows = [f for f in _findings().values() if f["status"] in OPEN and (f.get("later") or 0) <= now and owns(viewer, finding_owner(f))]
    rows.sort(key=lambda f: f["last_seen"], reverse=True)
    rows.sort(key=lambda f: (f["status"] != "new", rank.get(f["severity"], 1)))
    return [view(f) for f in rows]


def closed_findings(viewer: Optional[str] = "*") -> list[dict]:
    """What closed lately, newest first, by itself or ignored: so a wrong one can be reopened."""
    from .fleet import owns

    rows = [f for f in _findings().values() if f["status"] in ("resolved", "dismissed") and _age_days(f, "status_at") <= CLOSE_DAYS
            and f.get("status_at") and owns(viewer, finding_owner(f))]
    return sorted(rows, key=lambda f: f["status_at"], reverse=True)


def view(f: dict) -> dict:
    """A finding as the dashboard shows it: with the task an agent would get, and where."""
    cwd = finding_cwd(f)
    return {**f, "task": task_prompt(f), "cwd": cwd, "in_repo": cwd != workdir()}


def get_finding(fid: str) -> Optional[dict]:
    return _findings().get(fid)


def set_status(fid: str, status: str, work: Optional[dict] = None) -> dict:
    if status not in ("new", "working", "dismissed"):
        raise ValueError("status must be new, working or dismissed")
    with _locked():
        store = _findings()
        if fid not in store:
            raise ValueError("no such finding")
        if status == "new":
            _reopen(store[fid], now_iso())
        store[fid].update(status=status, status_at=now_iso())
        if work is not None:
            store[fid]["work"] = work
        _write("findings.json", store)
        found = store[fid]
    if status == "dismissed":
        _drop_loops([fid])
    return found


def finding_cwd(f: dict) -> str:
    """The local clone of the finding's repo, else the work folder."""
    from .work import repo_dir

    repo = (f.get("repo") or "").strip()
    return (repo_dir(repo) if repo else None) or workdir()  # cached: never touches the disk per finding


def task_prompt(f: dict) -> str:
    """What an agent is asked when you start working on a finding (you can edit it first)."""
    return "\n".join(filter(None, [
        f.get("next_step") or f"Investigate and fix: {f['title']}",
        "",
        f"Context: found by my \"{f['watch']}\" watch" + (f" ({f['link']})" if f.get("link") else "") + ".",
        f"{f['title']}. {f.get('what', '')}",
        f"Evidence: {f['evidence']}" if f.get("evidence") else "",
        "",
        "Find the root cause first and tell me what it is. Then fix it with a test, and show me the diff "
        "before you commit or push anything.",
    ]))


def listing(viewer: Optional[str] = "*") -> dict:
    """Everything the Watches screen shows, for one viewer (cos/fleet.owns): their own watches and findings.
    System watches are about the machine, so only the owner sees them."""
    from .fleet import owns
    from .people import is_owner

    recent = {m["id"]: m for m in list_runs(300) if m.get("kind") == "watch"}
    store = _findings()
    rows = []
    for w in (w for w in load() if owns(viewer, w.get("owner"))):
        last = recent.get(w.get("last_run_id") or "")
        rows.append({
            **w,
            "running": bool(running(w["id"])),
            "open": sum(1 for f in store.values() if f["watch_id"] == w["id"] and f["status"] in OPEN),
            "last_run": {k: last.get(k) for k in ("id", "status", "created_at", "watch_summary", "watch_found", "watch_new", "cost_usd")} if last else None,
        })
    machine = viewer == "*" or is_owner(viewer)
    closed = closed_findings(viewer)
    return {"watches": rows, "findings": open_findings(viewer), "templates": templates(),
            "closed": closed[:CLOSED_SHOWN], "closed_total": len(closed),
            "later": sorted((f for f in store.values() if f["status"] in OPEN and (f.get("later") or 0) > time.time()
                             and owns(viewer, finding_owner(f))), key=lambda f: f["later"]),
            "system": system_watches.listing() if machine else []}
