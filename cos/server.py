"""Dashboard + JSON API. Standard library only.

GET  /                              dashboard
GET  /api/home                      decide / regressed / moved since last look / in flight / quiet
POST /api/ask                       {question} -> read-only run that answers where/how your work is
POST /api/home/seen                 the owner looked at the home screen now
POST /api/home/do                   {key} -> carry out the card's recommendation (its do_it)
GET  /api/digest?key=run:<id>|agent:<id>  the trace page's visual digest (ready / writing / none)
POST /api/digest/refresh            {key} -> rebuild the digest now
POST /api/uploads?name=&run=|cwd=   raw bytes -> {path}: a file added to a message (cos/attachments.py)
POST /api/tasks/close|reopen        {items: [{id, session, pane, sid}]}: close tasks (cos/tasks.py), or put them back
POST /api/home/later                {items: [{key, at}], until} -> remind me then (epoch seconds; null takes it back); cos/reminders.py
POST /api/home/close                {key} -> close a card's ask: a decision, a wait on others, or a stopped-unfinished row (until a newer card)
POST /api/mentions/<id>/<send|neo|dismiss>   {text} for send: post as the owner in that thread
POST /api/mentions/check            look for new mentions of the owner now
POST /api/loops/<id>/<mute|close|open>
GET  /api/overview                  every agent on this machine (all herdr sessions) + runs (view=lean: without findings)
GET  /api/tasks?q=&automatic=1      the tasks a person started, where each stands (cos/tasks.py)
GET  /api/agents/<session>/<pane>   one agent: state, screen, timeline from its transcript
POST /api/agents/<session>/<pane>/<prompt|approve|deny|interrupt|keys|close>
POST /api/live                      {engine, cwd, prompt} -> interactive agent in herdr
GET  /api/runs                      list runs (newest first)
POST /api/runs                      {engine, prompt, cwd, mode} -> start a run
GET  /api/runs/<id>                 run metadata
GET  /api/runs/<id>/stream?from=N   Server-Sent Events: timeline events from seq N, then live
POST /api/runs/<id>/message         {prompt} -> follow-up turn in the same session
POST /api/runs/<id>/cancel          stop the running turn

Access (the server binds to 127.0.0.1; expose it with `tailscale serve`):
  - localhost: always allowed
  - Tailscale: requests proxied by `tailscale serve` carry Tailscale-User-Login; users in
    COS_TAILSCALE_USERS (comma-separated logins) are allowed, nobody else
  - COS_TOKEN: `Authorization: Bearer <token>`, ?token= (then remembered in a cookie)
"""

from __future__ import annotations

import errno
import gzip
import hashlib
import hmac
import http.client
import ipaddress
import json
import logging
import os
import re
import subprocess
import threading
import time
import zlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import ask, brief, cards, digest, fleet, home, loops, memory, mentions, pause, reminders, settings, tasks, watches, work
from .config import agent_brief, default_engine, owner_fields, workdir
from .herdr import HerdrError
from .runner import ENGINES, TERMINAL, Run, list_runs, valid_run_id

LINUX = os.path.exists("/proc/net/tcp")
log = logging.getLogger(__name__)
LOGIN_CONTINUE = (b"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                  b"<title>neo</title><body style='font:16px system-ui;max-width:32rem;margin:15vh auto;padding:0 16px'>"
                  b"<h2>Open your neo dashboard</h2><p>This signs this browser in as you for a week.</p>"
                  b"<button id=go style='font:inherit;padding:10px 18px;border:0;border-radius:8px;background:#1f5fbf;color:#fff'>"
                  b"Continue</button><p id=msg></p><script>"
                  b"document.getElementById('go').onclick=async()=>{const r=await fetch('/login',{method:'POST',"
                  b"headers:{'Content-Type':'application/json'},body:JSON.stringify({t:__TOKEN__})});"
                  b"if(r.ok){location.replace('/')}else{document.getElementById('msg').textContent="
                  b"'This sign-in link has expired or was used. Get a new one from neo in Slack: Home tab, Open my dashboard.'}};"
                  b"</script>")
EXPIRED_PAGE = (b"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                b"<title>neo</title><body style='font:16px system-ui;max-width:32rem;margin:15vh auto;padding:0 16px'>"
                b"<h2>This sign-in link has expired</h2><p>Links work once, for 10 minutes. Get a new one from neo in Slack: "
                b"open neo's <b>Home</b> tab and click <b>Open my dashboard</b>, or tell neo \"open my dashboard\".</p>")


def peer_uid(sock):
    """The uid owning the other end of a loopback TCP connection, from /proc/net/tcp{,6}; None if unknown."""
    try:
        peer_port, own_port = sock.getpeername()[1], sock.getsockname()[1]
    except (OSError, IndexError):
        return None
    for path in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            rows = Path(path).read_text().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            cols = row.split()
            try:
                if (int(cols[1].rsplit(":", 1)[1], 16) == peer_port and int(cols[2].rsplit(":", 1)[1], 16) == own_port):
                    return int(cols[7])
            except (IndexError, ValueError):
                continue
    return None


def account_uid(account):
    """The uid a run's process has: its person's account, or neo's own."""
    if not account:
        return os.getuid()
    import pwd
    try:
        return pwd.getpwnam(account).pw_uid
    except KeyError:
        return None

STATIC = Path(__file__).resolve().parent / "static"
DEFAULT_DASHBOARD = "/v2/"  # where / sends the browser
V2_TYPES = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".woff": "font/woff",
            ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json"}
MAX_BODY = 200_000
MAX_ASK_BODY = 2_000_000  # any question neo-ask can be given (JSON may take 6 bytes a character): broker.ask says if it's too long
MAX_UPLOAD = 100 * 1024 * 1024  # neo-slack upload: raw file bytes, its own limit (cos/slackread.py)
UPLOADS = threading.BoundedSemaphore(2)  # each upload holds its file in memory: a few at a time, not a flood
POLL_SECONDS = 0.25
HEARTBEAT_SECONDS = 15
STREAM_BATCH = 64  # events per network write while catching up (each flush costs ~10 ms over Tailscale)

# Runs started by this server, so cancel can reach the live process handle.
ACTIVE: dict[str, Run] = {}
ACTIVE_LOCK = threading.Lock()
# Live runs started from the dashboard; their watcher threads record them.
LIVE_RUNS: list = []

TAILNET = ipaddress.ip_network("100.64.0.0/10")
PUBLIC_FILES = {
    "manifest.webmanifest": "application/manifest+json",
    "icon.svg": "image/svg+xml",
    "icon-180.png": "image/png",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
}
_whois_cache: dict[str, tuple[float, str | None]] = {}

# The dashboard polls /api/overview every few seconds; full run prompts (Slack threads, ~35 KB
# each) made it 1.4 MB a poll. The board only shows a line of the prompt, so send just that.
SLACK_PREAMBLE = re.compile(r"^Here is the Slack thread[\s\S]*?directed at you:\n")
RUN_HEAVY_KEYS = ("cli_args", "first_turn_args", "loop_ids", "system_prompt", "watch_summary")
PROMPT_CHARS = 300
GZIP_MIN_BYTES = 1024
TASK_QUERY_MAX = 200  # characters in a search of GET /api/tasks
RUNS_PAGE, RUNS_PAGE_MAX = 50, 200  # GET /api/runs: History's "Show older"


def person_run(meta: dict) -> dict:
    """One of a person's own runs as their dashboard gets it: without neo's instructions and CLI arguments,
    and, for a run where their neo answered or worked for someone else, without that person's words
    (cos/me.py does the same): their neo's answer is what is theirs."""
    row = {k: v for k, v in meta.items() if k not in RUN_HEAVY_KEYS}
    if is_a2a(row):
        row["prompt"] = row.get("title") or ""
    return row


HIDDEN_EVENT = json.dumps({"kind": "debug", "title": "", "body": ""})
PERSON_WATCH_CHECKS_PER_HOUR = 6  # "Check now" on their own watches; they also run on their schedule


def is_a2a(meta: dict) -> bool:
    """A run where someone's neo answered or worked for another person (cos/broker.py)."""
    return str(meta.get("kind") or "").startswith("a2a")


def hidden_from_person(meta: dict, event: dict) -> bool:
    """A step a person's dashboard leaves out (as cos/me.py does): the engine's own bookkeeping, and, in a
    run where their neo answered or worked for someone else, that person's words and raw tool output."""
    if event.get("kind") in ("debug", "usage", "session"):
        return True
    return is_a2a(meta) and event.get("kind") in ("prompt", "tool_result")


def continue_refusal(user: str, meta: dict) -> str:
    """Why a person may not send a follow-up to this run of theirs ("" when they may): it has to run in
    their own account, and a run their neo did for someone else holds that person's words."""
    from . import accounts

    if is_a2a(meta):
        return "This one was your neo working for someone else; ask them to follow up."
    account = accounts.everyone().get(user)
    if not account or meta.get("account") != account:
        return "This task ran before you had your own workspace; start a new one instead."
    return ""


def place_task(body: dict) -> tuple[str, Optional[str], Optional[str], Optional[str]]:
    """Where a task from the owner's new-task sheet runs: (folder, account, branch, system prompt). The sheet
    offers the folders of recent tasks, and those are mostly in the owner's own account, which the service
    account can't open: such a task runs as that account. Any other folder is on neo's own disk (account None).
    Raises ValueError with what to tell the owner."""
    from . import accounts

    cwd = os.path.normpath(os.path.expanduser(str(body.get("cwd", "")).strip() or workdir()))
    wants_branch = bool(body.get("branch") and str(body.get("prompt", "")).strip())
    if accounts.enabled():
        mine = accounts.owner_account()
        inside = lambda account: cwd == accounts.home(account) or cwd.startswith(accounts.home(account) + "/")  # noqa: E731
        if inside(mine):
            own_branch = ("Before changing any file, make a fresh branch off the latest default branch in its own git "
                          "worktree, and work only there.") if wants_branch else ""
            return cwd, mine, None, "\n\n".join(filter(None, (agent_brief(cwd), accounts.brief(mine), own_branch)))
        if any(inside(account) for account in accounts.everyone().values()):
            raise ValueError(f"{cwd} is in someone else's account; pick a folder of yours")
    branch = None
    if wants_branch:
        cwd, branch = work.new_worktree(cwd, str(body.get("prompt", "")))
    return cwd, None, branch, agent_brief(cwd)


def watch_checks_this_hour(user: str) -> int:
    """How many of this person's watch checks started in the last hour (scheduled ones included)."""
    from datetime import datetime

    hour_ago = time.time() - 3600
    count = 0
    for m in list_runs(300):
        if m.get("kind") != "watch" or m.get("slack_user") != user:
            continue
        try:
            count += datetime.fromisoformat(m["created_at"]).timestamp() >= hour_ago
        except (KeyError, ValueError):
            pass
    return count


def viewer_info(viewer: str | None) -> dict:
    """Who the dashboard is for, so the page shows the owner's extras (live agents, PRs, memory) only to them."""
    from . import me
    from .config import owner_name
    from .people import is_owner, role

    owner = is_owner(viewer)
    return {"owner": owner, "name": owner_name() if owner else me._name(viewer), "role": role(viewer)}


def board_run(meta: dict) -> dict:
    """A run as the overview lists it: no CLI arguments, prompt cut to its first lines."""
    row = {k: v for k, v in meta.items() if k not in RUN_HEAVY_KEYS}
    prompt = SLACK_PREAMBLE.sub("", row.get("prompt") or "", count=1)
    row["prompt"] = prompt[:PROMPT_CHARS]
    return row


# An agent's last message can run to many KB and changes on every poll while it works. The board
# shows its first 240 characters and, for a question, its last 240, so send only the two ends.
LAST_TEXT_EDGE = 300


def clip_last_text(row):
    text = row.get("last_text") if isinstance(row, dict) else None
    if not isinstance(text, str) or len(text) <= 2 * LAST_TEXT_EDGE + 10:
        return row
    return {**row, "last_text": f"{text[:LAST_TEXT_EDGE]}\n…\n{text[-LAST_TEXT_EDGE:]}"}


def board_overview(data: dict) -> dict:
    return {**data, "runs": [board_run(r) for r in data.get("runs", [])],
            "tasks": [board_run(r) for r in data.get("tasks", [])],
            "agents": [clip_last_text(a) for a in data.get("agents", [])]}


def board_home(data: dict) -> dict:
    return {k: [clip_last_text(x) for x in v] if isinstance(v, list) else v
            for k, v in data.items()}


# The board lists findings by title; the detail sheet fetches /api/findings/<id> for the rest.
FINDING_LIST_KEYS = ("id", "title", "status", "severity", "what", "first_seen", "last_seen", "times_seen",
                     "status_at", "work", "watch", "watch_id", "repo", "link", "run_id", "closed_why", "recheck", "later")
FINDING_WHAT_CHARS = 400


def board_finding(f: dict) -> dict:
    row = {k: f[k] for k in FINDING_LIST_KEYS if k in f}
    if isinstance(row.get("what"), str):
        row["what"] = row["what"][:FINDING_WHAT_CHARS]
    return row


# The agent timeline shows a step's body when you open it and reads only status / is_error from data;
# a 700 KB transcript every 2.5 s was most of what made the phone slow.
EVENT_BODY_CHARS = 2000


CUT_KINDS = {"tool_call", "tool_result", "thinking"}  # never the agent's answers or your prompts


GLANCE_MOVED_KEYS = ("key", "kind", "href", "at", "source")


def glance_home(payload: dict) -> dict:
    """Dashboard v2's glance only counts what moved and never shows monitoring: send those lean
    (the full moved list with every alert's history is most of /api/home's 600 KB)."""
    moved = [{**{k: r.get(k) for k in GLANCE_MOVED_KEYS},
              "loop": {k: (r.get("loop") or {}).get(k) for k in ("stage", "status")} if r.get("loop") else None}
             for r in payload.get("moved") or []]
    for r in moved:
        if r["loop"] is None:
            del r["loop"]
    return {**payload, "moved": moved, "monitoring": []}


QUIET_KINDS = {"debug", "session", "thinking", "result", "usage"}  # dashboard v2 does not draw these


def _shown(line: str) -> bool:
    try:
        ev = json.loads(line)
    except ValueError:
        return False
    return isinstance(ev, dict) and ev.get("kind") not in QUIET_KINDS


def tail_start(path: Path, n: int) -> int:
    """The line a long run's page opens on: the last n events v2 draws, with everything after them."""
    with path.open() as fh:
        lines = fh.readlines()
    complete = len(lines) if not lines or lines[-1].endswith("\n") else len(lines) - 1
    seen = 0
    for i in range(complete - 1, -1, -1):
        if seen >= n:
            return i + 1
        if _shown(lines[i]):
            seen += 1
    return 0


def older_events(path: Path, before: int, n: int, lean: bool = True, hide=None) -> dict:
    """The page of n drawn events that ends just before line `before`, with the line it starts on."""
    with path.open() as fh:
        lines = fh.readlines()[:max(0, before)]
    out: list[dict] = []
    start = len(lines)
    for i in range(len(lines) - 1, -1, -1):
        if len(out) >= n:
            break
        line, start = lines[i], i
        if (hide and hide(line)) or not _shown(line):
            continue
        out.append(json.loads(lean_line(line.strip()) if lean else line))
    return {"from": start, "events": out[::-1]}


def lean_line(line: str) -> str:
    """One stream line for dashboard v2: debug steps keep their place but carry nothing, and the rest
    is cut the way the agent view cuts it (board_event)."""
    try:
        ev = json.loads(line)
    except ValueError:
        return HIDDEN_EVENT
    if not isinstance(ev, dict) or ev.get("kind") == "debug":
        return HIDDEN_EVENT
    return json.dumps(board_event(ev), separators=(",", ":"))


def board_event(ev: dict) -> dict:
    body = ev.get("body") or ""
    if ev.get("kind") in CUT_KINDS and len(body) > EVENT_BODY_CHARS:
        body = body[:EVENT_BODY_CHARS] + "\n… (cut; open the full trace for the rest)"
    data = {k: v for k, v in (ev.get("data") or {}).items() if k in ("status", "is_error")}
    return {**{k: v for k, v in ev.items() if k not in ("body", "data")}, "body": body, "data": data}


VOLATILE_KEYS = ("now", "generated_at")


def etag_view(value):
    """The payload minus the clock, so a poll where only the time moved still gets a 304; ages count
    in whole minutes, which is what the board shows."""
    if isinstance(value, dict):
        return {k: (int(v // 60) if k == "age" and isinstance(v, (int, float)) else etag_view(v))
                for k, v in value.items() if k not in VOLATILE_KEYS}
    if isinstance(value, list):
        return [etag_view(v) for v in value]
    return value


def event_sig(ev: dict) -> str:
    """What the phone and the server both compute for the last event it has (see agentUrl in index.html)."""
    return f"{ev.get('kind', '')}|{ev.get('title') or ''}|{len(ev.get('body') or '')}"


def events_since(events: list[dict], have: int, sig: str) -> tuple[list[dict], int]:
    """(events to send, index they start at): only the new ones when the phone's copy still lines up."""
    if 0 < have <= len(events) and event_sig(events[have - 1]) == sig:
        return events[have:], have
    return events, 0


def tailscale_login(ip: str) -> str | None:
    """Who is behind a tailnet address, via `tailscale whois` (cached for a minute)."""
    try:
        if ipaddress.ip_address(ip) not in TAILNET:
            return None
    except ValueError:
        return None
    hit = _whois_cache.get(ip)
    if hit and time.monotonic() - hit[0] < 60:
        return hit[1]
    login = None
    cli = os.environ.get("NEO_TAILSCALE_CLI") or "tailscale"
    try:
        out = subprocess.run([cli, "whois", "--json", ip], capture_output=True, text=True, timeout=5).stdout
        login = json.loads(out)["UserProfile"]["LoginName"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        login = None
    _whois_cache[ip] = (time.monotonic(), login)
    return login


def allowed_logins() -> set[str]:
    return {u.strip() for u in os.environ.get("COS_TAILSCALE_USERS", "").split(",") if u.strip()}


def own_hosts() -> set[str]:
    """Host headers that address this dashboard directly (anything else may be DNS rebinding)."""
    port = os.environ.get("NEO_DASHBOARD_PORT", "8788")
    hosts = set()
    for value in (os.environ.get("NEO_DASHBOARD_HOST"), urlparse(os.environ.get("NEO_DASHBOARD_URL", "")).hostname):
        if value:
            hosts |= {value, f"{value}:{port}"}
    return hosts

LOGIN_PAGE = b"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Sign in</title><style>body{font:16px -apple-system,sans-serif;background:#151514;color:#ecece8;display:grid;place-items:center;min-height:90vh;margin:0}
form{display:grid;gap:12px;width:min(340px,90vw)}input,button{font:inherit;padding:12px;border-radius:10px;border:1px solid #444;background:#1d1d1b;color:inherit}
button{background:#7aa2ff;color:#111;border:0}p{color:#9a9a93;font-size:14px}</style></head><body>
<form onsubmit="location.href='/?token='+encodeURIComponent(this.t.value);return false">
<b>Agents dashboard</b><p>Open this from one of your own Tailscale devices, or enter the dashboard token (COS_TOKEN in the bot's .env).</p>
<input name=t type=password placeholder="Token" autocomplete=current-password><button>Sign in</button></form></body></html>"""


def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


PAGE_UPLOADS = threading.BoundedSemaphore(4)  # files being added to messages
LOOP_ACTIONS = {"mute": "muted", "close": "closed", "open": "open"}


def may_see_files(meta: dict, viewer: str | None) -> bool:
    """Whether a run's page may show its files: only to the person whose run it is (the owner may open a colleague's run,
    but not their files), never in a run that answered someone else, and for a person other than the owner only from
    their own account: a run without one works among the owner's files."""
    from . import accounts
    from .people import is_owner

    if is_owner(viewer):
        return is_owner(meta.get("slack_user"))
    return (viewer == meta.get("slack_user") and not is_a2a(meta) and accounts.isolated(viewer)
            and meta.get("account") not in (None, "", accounts.owner_account()))


def page_run(meta: dict, person: bool) -> dict:
    """A run as its page gets it: called what the lists call it, not by the thread context its prompt opens with."""
    row = person_run(meta) if person else meta
    return {**row, "title": fleet.run_title(row), **({"can_reply": True} if not person and reply_in_thread(meta) else {})}


# Set by the bot: (run meta, text) -> a Future of it, puts what the owner wrote on a live run's page in its Slack thread and answers
# it there, which reopens the conversation if it was closed (app.py reply_from_dashboard).
REPLY: list = []
REPLY_SECONDS = 20
_replies: dict[str, object] = {}  # the page's id of a message -> its Future, so sending it again never posts it twice
_replies_lock = threading.Lock()


def send_reply(meta: dict, text: str, message_id: str) -> None:
    """Returns once the words are in the thread; TimeoutError when Slack is slow (they may still arrive)."""
    key = f"{meta['id']}|{message_id}" if message_id else ""
    with _replies_lock:
        sent = _replies.get(key) if key else None
        if sent is None or sent.done() and sent.exception():
            sent = REPLY[0](meta, text)
            if key:
                _replies[key] = sent
                while len(_replies) > 500:
                    _replies.pop(next(iter(_replies)))
    sent.result(timeout=REPLY_SECONDS)


def reply_in_thread(meta: dict) -> bool:
    from .people import is_owner

    return bool(REPLY and meta.get("runtime") == "herdr" and not meta.get("continued_by")
                and meta.get("slack_channel") and meta.get("slack_thread") and is_owner(meta.get("slack_user")))


def fresh_meta(run: Run) -> dict:
    """Mark runs whose engine process vanished (for example, the server restarted) as failed."""
    meta = run.meta()
    if meta.get("runtime", "headless") != "headless":
        return meta  # interactive runs have no child process; their watcher owns status
    if meta["status"] == "running" and not pid_alive(meta.get("pid")) and not pid_alive(meta.get("retry_owner")):
        with ACTIVE_LOCK:
            owned = run.id in ACTIVE
        if not owned:
            meta = run.update_meta(status="failed", pid=None, note="engine process ended without a result")
    return meta


def start_turn(run: Run, prompt: str | None) -> None:
    def work():
        with ACTIVE_LOCK:
            ACTIVE[run.id] = run
        try:
            run.execute(prompt)
        except Exception as exc:  # recorded in the timeline rather than lost in a thread
            turn = run.meta().get("turns", 0)
            run.append_event({"kind": "error", "title": "Runner error", "body": repr(exc), "data": {}}, turn)
            run.update_meta(status="failed", pid=None)
        finally:
            with ACTIVE_LOCK:
                ACTIVE.pop(run.id, None)

    threading.Thread(target=work, daemon=True, name=f"run-{run.id}").start()


DO_IT_PROMPT = ("{Owner} read your summary and accepted the recommendation. Do it now: {do_it}\n"
                "Ask them first only for something irreversible beyond that (a prod deploy, an admin merge, deleting data).")


def do_recommendation(key: str) -> dict:
    """The "Do it" button: hand the card's do_it to the agent or run that wrote it, so it keeps its
    context; a run that can't take another turn (read-only ask, still running, live) gets a new full
    run instead. The text comes from the stored card, never from the request."""
    card = cards.get(key)
    if not card or not (card.get("do_it") or "").strip():
        raise LookupError("nothing to do for this item")
    prompt = DO_IT_PROMPT.format(do_it=card["do_it"].strip(), **owner_fields())
    if key.startswith("agent:"):
        row = next((r for r in fleet.overview().get("agents", []) if fleet._seen_key(r) == key), None)
        if not row:
            raise LookupError("that agent is gone; open its run and ask again")
        fleet.act(row["session"], str(row["pane_id"]), "prompt", prompt)
        fleet.mark_seen([row])
        return {"ok": True, "where": "agent", "href": f"#/agent/{row['session']}/{row['pane_id']}"}
    if key.startswith("run:") and valid_run_id(key[4:]):
        run = Run(key[4:])
        meta = fresh_meta(run)
        fleet.mark_run_seen(run.id)
        if meta.get("mode") == "full" and meta.get("runtime", "headless") == "headless" and meta["status"] in TERMINAL:
            start_turn(run, prompt)
            return {"ok": True, "where": "run", "id": run.id}
        context = f"Context: an earlier neo run ({run.id}, {card.get('title', '')!r}) did: {card.get('did', '')}\n"
        new = Run.create("claude", context + prompt, workdir(), "full", source="dashboard",
                         extra={"kind": "do", "title": f"Do: {card.get('title', key)[:100]}"})
        start_turn(new, None)
        return {"ok": True, "where": "run", "id": new.id}
    raise LookupError("unknown item")


def upload_refusal(meta: dict) -> str | None:
    """Why this run can't post a file to Slack (neo-slack upload), or None when it can."""
    if not meta.get("slack_channel"):
        return "This task didn't start in Slack, so there's no thread to post to."
    if is_a2a(meta):
        return "A run answering another neo can't post files; describe the file in your answer instead."
    return None


class Handler(BaseHTTPRequestHandler):
    timeout = 60
    server_version = "cos/0.1"

    def log_message(self, fmt, *args):  # quieter access log
        if os.environ.get("COS_ACCESS_LOG"):
            super().log_message(fmt, *args)

    # ---------------------------------------------------------------- helpers

    def _peer_uid(self):
        """Linux: the uid of the process on the other end of this loopback connection; None elsewhere."""
        return peer_uid(self.connection)

    def _peer_is_neo(self) -> bool:
        """The connection comes from neo's own uid: not root, because tailscaled (root) forwards Funnel and
        `tailscale serve` traffic over loopback, with whatever Host header the client sent."""
        if not LINUX:
            return True
        return self._peer_uid() == os.getuid()

    def _peer_trusted(self) -> bool:
        """On a shared Linux box every person's account can reach 127.0.0.1, so a loopback request is only
        neo's own (or root's: tailscaled forwarding `tailscale serve`) when the kernel says so. A Mac
        running neo has nobody else on it."""
        if not LINUX:
            return True
        return self._peer_uid() in (0, os.getuid())

    def _tailnet_user(self) -> str | None:
        """Your own tailnet device connecting directly (http://<mini tailscale ip>:<port>)."""
        if (self.headers.get("Host") or "") not in own_hosts():
            return None  # a rebound hostname: refuse even though the device is ours
        login = tailscale_login(self.client_address[0])
        return login if login and login in allowed_logins() else None

    def _tailscale_user(self) -> str | None:
        """The tailnet login `tailscale serve` attached, if it is on the allowlist.

        Only trusted when the request arrives over loopback, which is how `tailscale serve`
        forwards; the server itself never listens beyond 127.0.0.1 in this setup.
        """
        if self.headers.get("Tailscale-Funnel-Request"):
            return None  # public traffic through Funnel carries no tailnet identity: it signs in from Slack
        login = self.headers.get("Tailscale-User-Login")
        allowed = {u.strip() for u in os.environ.get("COS_TAILSCALE_USERS", "").split(",") if u.strip()}
        # The header is only meaningful on requests `tailscale serve` forwarded for our own tailnet
        # name. Requiring that Host stops a DNS-rebound page (or a local process talking to
        # 127.0.0.1) from simply sending the header itself.
        url = urlparse(os.environ.get("NEO_DASHBOARD_URL", ""))
        # compare the host name: with a port (spark's :8443) the whole netloc never ends in ".ts.net"
        if not ((url.hostname or "").endswith(".ts.net") and self.headers.get("Host") in (url.netloc, url.hostname)):
            return None
        if login and login in allowed and self.client_address[0] in ("127.0.0.1", "::1") and self._peer_trusted():
            return login  # tailscaled (root) forwarded it; another local account can't fake the header
        return None

    def _token_ok(self) -> bool:
        token = os.environ.get("COS_TOKEN")
        if not token:
            return False
        header = self.headers.get("Authorization", "")
        supplied = header[7:] if header.startswith("Bearer ") else ""
        if not supplied:
            supplied = (parse_qs(urlparse(self.path).query).get("token") or [""])[0]
        if not supplied:
            for part in (self.headers.get("Cookie") or "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == "cos_token":
                    supplied = value
        return bool(supplied) and hmac.compare_digest(supplied.encode(), token.encode())

    def _local_host(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        return host in ("127.0.0.1", "localhost", "::1")

    def _session(self):
        """The Slack id of a dashboard session opened from a Slack sign-in link (cos/dashlink.py)."""
        from . import dashlink

        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == dashlink.COOKIE:
                return dashlink.session_user(value)
        return None

    def _person(self):
        """A non-owner's session: they see only their own page (/api/me), nothing else."""
        from .people import is_owner

        if self._tailscale_user() or self._tailnet_user() or self._token_ok():
            return None
        from .people import role
        user = self._session()
        if not user or is_owner(user) or role(user) == "blocked":
            return None
        return user

    def _authorized(self) -> bool:
        if self._tailscale_user() or self._tailnet_user() or self._token_ok():
            return True
        from .people import is_owner
        user = self._session()
        if user and is_owner(user):  # a real session only: is_owner(None) means "the owner's own runs"
            return True  # the owner signed in from Slack (e.g. through Funnel)
        # Plain localhost, unless a token is configured. The Host check blocks DNS rebinding; on a shared
        # Linux box the peer must also be neo itself, not another person's account.
        return (not os.environ.get("COS_TOKEN") and self._local_host() and "Tailscale-User-Login" not in self.headers
                and not self.headers.get("Tailscale-Funnel-Request") and self._peer_is_neo())

    def _trusted_host(self) -> bool:
        return True  # folded into _authorized

    def _same_origin_json(self) -> bool:
        """Block cross-site POSTs: a web page cannot send application/json without a CORS
        preflight (which this server never approves), and its Origin would not match."""
        return (self.headers.get("Content-Type") or "").startswith("application/json") and self._same_origin()

    def _same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True  # non-browser clients (curl, the Slack bot) send no Origin
        return urlparse(origin).netloc == self.headers.get("Host")

    def _json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, separators=(",", ":")).encode()
        if self.command == "GET" and status == HTTPStatus.OK:
            # The dashboard polls every few seconds; when nothing changed it gets an empty 304 and
            # keeps what it has (api() in index.html sends If-None-Match).
            stable = json.dumps(etag_view(payload), separators=(",", ":"), sort_keys=True).encode()
            etag = '"' + hashlib.blake2b(stable, digest_size=12).hexdigest() + '"'
            if self.headers.get("If-None-Match") == etag:
                self.send_response(HTTPStatus.NOT_MODIFIED)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
        else:
            etag = None
        self.send_response(status)
        if etag:
            self.send_header("ETag", etag)
        self.send_header("Content-Type", "application/json")
        if len(body) >= GZIP_MIN_BYTES and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body = gzip.compress(body, compresslevel=5)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status, message):
        self._json({"error": message}, status)

    def _read_json(self, limit: int = MAX_BODY) -> dict | None:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > limit:
            return None
        try:
            data = json.loads(self.rfile.read(length))
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    def _route(self):
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        return parts

    def _run_or_404(self, run_id: str) -> Run | None:
        if not valid_run_id(run_id) or not (Run(run_id).dir / "meta.json").exists():
            self._error(HTTPStatus.NOT_FOUND, "run not found")
            return None
        with ACTIVE_LOCK:
            return ACTIVE.get(run_id) or Run(run_id)

    # ------------------------------------------------------------------ verbs

    def _avatar(self, name: str, *, head: bool = False):
        from . import robot_avatar
        body = robot_avatar.read(name[:-4]) if name.endswith(".png") else None
        if body is None:
            if head:
                self.send_response(HTTPStatus.NOT_FOUND)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._error(HTTPStatus.NOT_FOUND, "avatar not found")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=86400")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def do_HEAD(self):
        parts = self._route()
        if len(parts) == 2 and parts[0] == "neo-avatar":
            return self._avatar(parts[1], head=True)
        return self.send_error(HTTPStatus.METHOD_NOT_ALLOWED)

    def do_GET(self):
        parts = self._route()
        if len(parts) == 2 and parts[0] == "neo-avatar":
            return self._avatar(parts[1])
        if len(parts) == 1 and parts[0] in PUBLIC_FILES:
            # App icon and manifest: harmless, and fetched by the phone without cookies.
            return self._static(parts[0], PUBLIC_FILES[parts[0]])
        if parts == ["login"]:
            return self._login_page()
        if parts == ["logout"]:
            return self._logout()
        person = self._person()
        if person:
            return self._person_get(person, parts)
        if not self._authorized():
            if not parts:  # a person opened the page: show a sign-in form, not raw JSON
                self.send_response(HTTPStatus.FORBIDDEN)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(LOGIN_PAGE)))
                self.end_headers()
                self.wfile.write(LOGIN_PAGE)
                return
            return self._error(HTTPStatus.FORBIDDEN, "not allowed: use localhost, an allowed Tailscale login, or COS_TOKEN")
        if self._scoped_get(None, parts):
            return
        if parts == ["api", "sessions"]:
            q = (parse_qs(urlparse(self.path).query).get("q") or [""])[0][:200]
            if q.strip():
                return self._json(memory.search(q))
            raw = (parse_qs(urlparse(self.path).query).get("before") or [""])[0]
            try:
                before = float(raw) if raw else None
            except ValueError:
                return self._error(HTTPStatus.BAD_REQUEST, "before must be a number (the last page's next_before)")
            return self._json({**memory.recent_page(before=before), "searched": 0, "total": 0})
        if parts == ["api", "session"]:
            raw_path = (parse_qs(urlparse(self.path).query).get("path") or [""])[0]
            path = Path(raw_path)
            engine = memory.engine_of(path) if raw_path else None
            if not engine:
                return self._error(HTTPStatus.BAD_REQUEST, "not a session transcript")
            info = memory.session_info(path, engine)
            events = fleet.recent_turns(fleet.transcript_events(engine, path), turns=8)
            return self._json({**info, "events": events})
        if parts == ["api", "memory"]:
            from . import autonomy, learn
            return self._json({"dir": str(learn.memory_dir()), "files": learn.all_files(everyone=False), "review": autonomy.view()})
        if parts == ["api", "usage"]:
            from .runner import usage_summary

            return self._json(usage_summary())
        if parts == ["api", "work"]:
            return self._json(work.prs())
        if parts == ["api", "brief"]:
            return self._json(brief.latest() or {})
        if len(parts) == 4 and parts[:2] == ["api", "agents"]:
            session, pane = unquote(parts[2]), unquote(parts[3])
            if not fleet.valid_target(session, pane):
                return self._error(HTTPStatus.BAD_REQUEST, "bad agent target")
            try:
                detail = fleet.agent_detail(session, pane)
                query = parse_qs(urlparse(self.path).query)
                try:
                    have = int((query.get("n") or ["0"])[0])
                except ValueError:
                    have = 0
                events, start = events_since([board_event(e) for e in detail["events"]], have, (query.get("sig") or [""])[0])
                return self._json({**detail, "events": events, "events_from": start,
                                   "card": cards.get(fleet._seen_key(detail)), "card_key": fleet._seen_key(detail)})
            except HerdrError as exc:
                status = HTTPStatus.NOT_FOUND if exc.code == "agent_not_found" else HTTPStatus.BAD_GATEWAY
                return self._error(status, str(exc))
        self._error(HTTPStatus.NOT_FOUND, "not found")

    # ----------------------------------------------------------------- everyone's own dashboard
    # Every person gets the same dashboard, as if they had their own neo: each endpoint below shows only
    # what the viewer owns (fleet.owns). viewer None is the owner; a Slack id is that person, signed in
    # from Slack. Anything not here (live agents, mentions, PRs, memory, usage, sessions) is the owner's.

    def _runs_page(self, viewer: str | None) -> dict | None:
        """One page of the viewer's history, newest first: ?limit= (1-200) and ?before=<run id> from the last
        page's next_before. Slim rows (board_run); next_before is None on the last page."""
        from .people import is_owner

        query = parse_qs(urlparse(self.path).query)
        try:
            limit = int((query.get("limit") or [str(RUNS_PAGE)])[0])
        except ValueError:
            limit = 0
        before = (query.get("before") or [""])[0] or None
        if not 1 <= limit <= RUNS_PAGE_MAX or (before is not None and not valid_run_id(before)):
            self._error(HTTPStatus.BAD_REQUEST, f"limit is 1-{RUNS_PAGE_MAX}; before is a run id")
            return None
        metas = list_runs(limit + 1, before=before, match=lambda m: fleet.owns(viewer, m.get("slack_user")))
        more = len(metas) > limit
        rows = []
        for meta in metas[:limit]:
            if meta.get("status") == "running" and meta.get("runtime", "headless") == "headless":
                meta = fresh_meta(Run(meta["id"]))  # only a running run can have died unnoticed
            row = board_run({**meta, "title": fleet.run_title(meta)})
            rows.append(row if is_owner(viewer) else person_run(row))
        return {"runs": rows, "next_before": rows[-1]["id"] if more else None}

    def _scoped_get(self, viewer: str | None, parts: list) -> bool:
        from .people import is_owner

        owner = is_owner(viewer)
        if parts and parts[0] == "v2":
            self._v2_static(parts[1:])
            return True
        if not parts:
            self._to_default_dashboard()
        elif parts == ["v1"]:
            self._static("index.html", "text/html; charset=utf-8")  # the classic dashboard
        elif parts == ["api", "overview"]:
            # Each agent and task carries needs / result (home.annotate), so its row can say Idle, Partly done, Needs you.
            listed = fleet.overview(viewer)
            data = home.annotate(listed, home.cards_for(viewer, listed), fleet.seen.get)
            if not owner:
                data = {**data, "runs": [person_run(r) for r in data["runs"]], "tasks": [person_run(r) for r in data["tasks"]]}
            data = {**board_overview(data), **self._settings_for(viewer), "viewer": viewer_info(viewer)}
            if (parse_qs(urlparse(self.path).query).get("view") or [""])[0] != "lean":  # v2 reads findings from /api/watches
                data["findings"] = [board_finding(f) for f in watches.open_findings(viewer)]
            self._json(data)
        elif parts == ["api", "tasks"]:  # dashboard v2's Sessions page
            query = parse_qs(urlparse(self.path).query)
            q = (query.get("q") or [""])[0].strip()
            if len(q) > TASK_QUERY_MAX:
                self._error(HTTPStatus.BAD_REQUEST, f"a search is at most {TASK_QUERY_MAX} characters")
                return True
            self._json(tasks.listing(viewer, q=q, automatic=(query.get("automatic") or [""])[0] == "1"))
        elif parts == ["api", "home"]:
            raw = (parse_qs(urlparse(self.path).query).get("since") or [""])[0]
            try:
                since = float(raw) if raw else None
            except ValueError:
                self._error(HTTPStatus.BAD_REQUEST, "since must be a number")
                return True
            payload = board_home(home.home(since, viewer))
            view = (parse_qs(urlparse(self.path).query).get("view") or [""])[0]
            self._json(glance_home(payload) if view == "glance" else payload)
        elif parts == ["api", "watches"]:
            listing = watches.listing(viewer)  # the boards read findings from /api/overview; keep this list slim
            self._json({**listing, **{k: [board_finding(f) for f in listing.get(k, [])] for k in ("findings", "closed", "later")}})
        elif parts == ["api", "settings"]:
            self._json(self._settings_for(viewer))
        elif len(parts) == 3 and parts[:2] == ["api", "findings"]:
            found = watches.get_finding(parts[2])
            if found and fleet.owns(viewer, watches.finding_owner(found)):
                self._json(watches.view(found))
            else:
                self._error(HTTPStatus.NOT_FOUND, "no such finding")
        elif parts == ["api", "digest"]:
            key = (parse_qs(urlparse(self.path).query).get("key") or [""])[0]
            if not digest.valid_key(key) or not self._key_is_mine(viewer, key):
                self._error(HTTPStatus.BAD_REQUEST, "bad key")
            else:
                self._json(digest.status(key, fleet.overview(viewer)))
        elif parts == ["api", "runs"]:
            page = self._runs_page(viewer)
            if page is not None:
                self._json(page)
        elif (len(parts) in (3, 4) or len(parts) == 5 and parts[3] == "media") and parts[:2] == ["api", "runs"] and (len(parts) == 3 or parts[3] in ("stream", "events", "media")):
            run = self._viewers_run(viewer, parts[2])
            if not run:
                return True
            if len(parts) > 3 and parts[3] == "media":
                self._run_media(run, viewer, unquote(parts[4]) if len(parts) == 5 else None)
            elif len(parts) == 4 and parts[3] == "events":  # dashboard v2: earlier events, a page at a time
                query = parse_qs(urlparse(self.path).query)
                try:
                    before = max(0, int((query.get("before") or ["0"])[0]))
                    n = min(500, max(1, int((query.get("n") or ["150"])[0])))
                except ValueError:
                    return self._error(HTTPStatus.BAD_REQUEST, "bad before or n") or True
                meta = run.meta()
                hide = None if owner else (lambda line: self._hidden_line(meta, line))
                path = run.dir / "events.jsonl"
                self._json(older_events(path, before, n, hide=hide) if path.exists() else {"from": 0, "events": []})
            elif len(parts) == 4:
                self._stream(run, person=not owner)
            else:
                meta = fresh_meta(run)
                card = None if not owner and is_a2a(meta) else cards.get(f"run:{run.id}")
                self._json({**page_run(meta, person=not owner), "card": card})
        else:
            return False
        return True

    def _run_media(self, run: Run, viewer: str | None, key: str | None):
        """The pictures, videos and pages of a run (cos/media.py), or one of them by its key, in ranges so a video can be
        sought. The caller checked that the viewer may open the run."""
        from . import media

        meta = run.meta()
        if not may_see_files(meta, viewer):
            return self._json({"media": []}) if key is None else self._error(HTTPStatus.NOT_FOUND, "file not found")
        if key is None:
            return self._json({"media": [media.public(r) for r in media.listing(run)]})
        try:
            found = media.fetch(run, key)
        except (OSError, RuntimeError, ValueError, http.client.HTTPException) as exc:
            log.warning("could not get %s of run %s: %s", key, run.id, exc)
            found = None
        if not found:
            return self._error(HTTPStatus.NOT_FOUND, "file not found")
        fh, content_type, name = found
        with fh:
            size = os.fstat(fh.fileno()).st_size
            try:
                part = media.byte_range(self.headers.get("Range"), size)
            except ValueError:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            first, last = part or (0, size - 1)
            self.send_response(HTTPStatus.PARTIAL_CONTENT if part else HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", (
                "default-src 'none'; sandbox" if content_type != media.PAGE_TYPE
                else media.PAGE_POLICY if self.headers.get("Sec-Fetch-Dest") == "iframe" else media.PAGE_ALONE_POLICY))
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Disposition", f"inline; filename*=UTF-8''{quote(name)}")
            self.send_header("Accept-Ranges", "bytes")
            if part:
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
            self.send_header("Content-Length", str(last - first + 1))
            self.send_header("Cache-Control", "private, no-store" if content_type == media.PAGE_TYPE
                             else "private, max-age=86400, immutable")  # a changed file has another key; a page's policy depends on who asks
            self.end_headers()
            fh.seek(first)
            left = last - first + 1
            try:
                while left > 0 and (chunk := fh.read(min(left, 1 << 18))):
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                self.close_connection = True  # the player moved on
        return None

    def _settings_for(self, viewer: str | None) -> dict:
        """The default engine is each person's own; pausing notifications is the owner's (their channel)."""
        from .people import is_owner, load

        if is_owner(viewer):
            return {"default_engine": default_engine(), "notifications": pause.state()}
        return {"default_engine": load(viewer).get("engine") or default_engine(), "notifications": None}

    def _viewers_run(self, viewer: str | None, run_id: str) -> Run | None:
        """The run, if the viewer may open it: a person only their own (anything else is "not found", so
        they can't tell it exists); the owner any, so a link someone sends them still opens."""
        from .people import is_owner

        run = self._run_or_404(run_id)
        if not run or is_owner(viewer):
            return run
        try:
            mine = run.meta().get("slack_user") == viewer
        except (OSError, ValueError):
            mine = False
        if not mine:
            self._error(HTTPStatus.NOT_FOUND, "run not found")
            return None
        return run

    @staticmethod
    def _key_is_mine(viewer: str | None, key: str) -> bool:
        """A card or digest key (run:<id>, or a live agent's) the viewer owns. Live agents are the owner's."""
        from .people import is_owner

        if is_owner(viewer):
            return True  # the owner's: any run's, as before people had dashboards (a link still opens)
        if key.startswith("run:"):
            run_id = key[4:]
            if not valid_run_id(run_id):
                return False
            try:
                meta = Run(run_id).meta()
            except (OSError, ValueError):
                return False
            # a card or digest of a run their neo did for someone else is written from that person's words
            return meta.get("slack_user") == viewer and not is_a2a(meta)
        return False

    def _a2a_local(self) -> bool:
        """A run's tools (neo-ask, neo-slack) reach neo only from this machine, never through Tailscale."""
        if not self._local_host() or "Tailscale-User-Login" in self.headers or self.headers.get("Tailscale-Funnel-Request"):
            self._error(HTTPStatus.FORBIDDEN, "neo-ask works from this machine only")
            return False
        return True

    def _a2a_run(self, run_id: str) -> dict | None:
        """The meta of the live run this request proves it is (its token, from its own account), or None
        after refusing. Who asks is the run's person, never what the request claims."""
        from . import broker

        if not valid_run_id(run_id) or not broker.verify(run_id, str(self.headers.get("X-Neo-Token") or "")):
            self._error(HTTPStatus.FORBIDDEN, "not a run of mine")
            return None
        meta = Run(run_id).meta()
        if meta.get("status") not in ("queued", "running"):
            self._error(HTTPStatus.FORBIDDEN, "that run has ended")  # a leaked token dies with its run
            return None
        if LINUX and self._peer_uid() != account_uid(meta.get("account")):
            self._error(HTTPStatus.FORBIDDEN, "not from that run's account")
            return None
        return meta

    def _a2a_upload(self):
        """neo-slack upload: post a file the run made into the Slack thread the run came from, with neo's bot.
        The bytes come in the body (neo can't read another account's files); the run is checked before
        any of them are read."""
        from . import slackread

        if not self._a2a_local():
            return None
        meta = self._a2a_run(str(self.headers.get("X-Neo-Run") or ""))
        if meta is None:
            return None
        refusal = upload_refusal(meta)
        if refusal:
            return self._json({"status": "refused", "text": refusal})
        channel = meta["slack_channel"]
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return self._error(HTTPStatus.BAD_REQUEST, "empty upload")
        if length > MAX_UPLOAD:
            return self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, f"files over {MAX_UPLOAD // (1024 * 1024)} MB can't be posted")
        name = os.path.basename(unquote(str(self.headers.get("X-Neo-Filename") or "")).replace("\\", "/")).strip()[:255]
        name = name or "file"
        title = unquote(str(self.headers.get("X-Neo-Title") or "")).strip()[:200] or None
        if not UPLOADS.acquire(blocking=False):
            return self._error(HTTPStatus.SERVICE_UNAVAILABLE, "neo is posting other files right now; try again in a minute")
        try:
            data = self.rfile.read(length)
            if len(data) != length:
                return self._error(HTTPStatus.BAD_REQUEST, "upload cut short")
            posted = slackread.upload(channel, meta.get("slack_thread"), name, data, title)
        except (RuntimeError, ValueError, OSError, http.client.HTTPException) as exc:
            return self._json({"status": "refused", "text": str(exc)})
        finally:
            UPLOADS.release()
        log.info("neo-slack upload: run %s posted %s (%d bytes) to %s/%s", meta.get("id"), name, length, channel,
                 meta.get("slack_thread"))
        return self._json({"status": "ok", **posted})

    def _a2a_file(self):
        """neo-ask --file: keep a file for this run's next ask (cos/a2a_files.py). Like _a2a_upload, the run
        is checked before any bytes are read."""
        from . import a2a_files, broker

        if not self._a2a_local():
            return None
        meta = self._a2a_run(str(self.headers.get("X-Neo-Run") or ""))
        if meta is None:
            return None
        if not broker.may_hand_on(meta):
            return self._json({"status": "refused", "text": "This run can't send files to anyone."})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return self._error(HTTPStatus.BAD_REQUEST, "empty file")
        if length > a2a_files.MAX_BYTES:
            return self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, f"files over {a2a_files.MAX_BYTES // (1024 * 1024)} MB can't be sent")
        if not UPLOADS.acquire(blocking=False):
            return self._error(HTTPStatus.SERVICE_UNAVAILABLE, "neo is handling other files right now; try again in a minute")
        try:
            data = self.rfile.read(length)
            if len(data) != length:
                return self._error(HTTPStatus.BAD_REQUEST, "file cut short")
            staged = a2a_files.stage(meta["id"], unquote(str(self.headers.get("X-Neo-Filename") or "")), data)
        except (ValueError, OSError) as exc:
            return self._json({"status": "refused", "text": str(exc)})
        finally:
            UPLOADS.release()
        return self._json({"status": "ok", **staged})

    def _a2a_ask(self):
        """neo-ask: one CoS asks another (cos/broker.py). Its own auth: the asking run's token, from the
        local machine only; who asks is the run's person, never what the request claims."""
        from . import broker

        if not self._a2a_local():
            return None
        body = self._read_json(MAX_ASK_BODY) or {}
        run_id = str(body.get("run_id") or "")
        meta = self._a2a_run(run_id)
        if meta is None:
            return None
        if body.get("mailbox"):
            from . import mailbox_connector
            request = {key: body.get(key) for key in ("mailbox", "peer", "question", "tried", "request_id")}
            return self._json(mailbox_connector.dispatch_outbound(meta, request))
        if body.get("slack"):
            return self._slack_read(meta, body)
        if "shared_drive" in body:
            from . import shared_drive
            return self._json(shared_drive.request(meta, body.get("shared_drive")))
        if body.get("status"):
            return self._json(broker.status(run_id, str(body.get("task") or "") or None))
        if body.get("inbox"):
            number = body.get("file")
            return self._json(broker.read_inbox(run_id, str(body.get("message") or "") or None, number if isinstance(number, int) else None))
        files = body.get("files") if isinstance(body.get("files"), list) else []
        if body.get("tell"):
            return self._json(broker.tell(run_id, str(body.get("question") or ""), str(body.get("to") or "") or None, files,
                                          str(body.get("task") or "") or None))
        if body.get("work"):
            return self._json(broker.delegate(run_id, str(body.get("question") or ""), str(body.get("tried") or ""),
                                              str(body.get("to") or "") or None, files=files))
        return self._json(broker.ask(run_id, str(body.get("question") or ""), str(body.get("tried") or ""),
                                     str(body.get("to") or "") or None, files=files))

    def _login_page(self):
        """GET of a sign-in link only shows a button; the POST it makes spends the link (so a link preview or
        scanner that fetches the URL can't take the session)."""
        token = (parse_qs(urlparse(self.path).query).get("t") or [""])[0]
        body = LOGIN_CONTINUE.replace(b"__TOKEN__", json.dumps(token).encode())
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _logout(self):
        from . import dashlink

        user = self._session()
        if user:
            dashlink.revoke(user)
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", "/")
        self.send_header("Set-Cookie", f"{dashlink.COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _login(self):
        """POST from the sign-in page: spend the link, set the session; an old or used link says so."""
        from . import dashlink

        if not self._same_origin_json():
            return self._error(HTTPStatus.FORBIDDEN, "cross-origin or non-JSON request refused")
        user = dashlink.redeem(str((self._read_json() or {}).get("t") or ""))
        if not user:
            body = EXPIRED_PAGE
            self.send_response(HTTPStatus.FORBIDDEN)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        secure = "; Secure" if dashlink.public_url().startswith("https://") else ""
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Set-Cookie", f"{dashlink.COOKIE}={dashlink.session_value(user)}; Path=/; "
                                       f"Max-Age={dashlink.SESSION_DAYS * 86400}; HttpOnly; SameSite=Lax{secure}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _person_get(self, user: str, parts: list):
        from . import me

        if self._scoped_get(user, parts):
            return
        if parts == ["api", "memory"]:
            from . import learn

            files = learn.all_files(user=user, everyone=False)
            return self._json({"files": [
                {"name": "personal" if f["name"].startswith("people/") else f["name"],
                 "scope": "personal" if f["name"].startswith("people/") else "shared",
                 "entries": [{"text": entry["text"]} for entry in f["entries"]]}
                for f in files
            ]})
        if parts == ["api", "work"]:
            return self._json(work.prs(who=user))  # their own pull requests, with their own GitHub login
        if parts == ["api", "me"]:
            return self._json(me.overview(user))
        if len(parts) == 4 and parts[:3] == ["api", "me", "runs"]:
            found = me.run_detail(user, parts[3])
            return self._json(found) if found else self._error(HTTPStatus.NOT_FOUND, "not found")
        return self._error(HTTPStatus.FORBIDDEN, "not on your dashboard")

    def _upload(self):
        """A file added to a message (cos/attachments.py): raw bytes, ?name= and what the message is for: ?run=, else ?cwd=; ?here=1 for a conversation that is reopened in neo's own account.
        application/octet-stream, like JSON, is a type another site cannot send here."""
        from . import accounts, attachments

        person = self._person()
        if not person and not self._authorized():
            return self._error(HTTPStatus.FORBIDDEN, "not allowed: use localhost, an allowed Tailscale login, or COS_TOKEN")
        if self.headers.get("Content-Type") != "application/octet-stream" or not self._same_origin():
            return self._error(HTTPStatus.FORBIDDEN, "cross-origin or wrong type of request refused")
        query = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if person:
            run = self._viewers_run(person, query["run"]) if query.get("run") else None
            if query.get("run") and not run:
                return None
            if not accounts.isolated(person):
                return self._error(HTTPStatus.FORBIDDEN, "files need your own account on this machine")
            account = accounts.for_user(person)
            if run and run.meta().get("account") != account:
                return self._error(HTTPStatus.FORBIDDEN, "this task does not run in your account")
        else:
            try:
                if query.get("here") == "1":
                    account = None  # as resume starts it
                elif query.get("run"):
                    run = self._run_or_404(query["run"])
                    if not run:
                        return None
                    account = run.meta().get("account")
                else:
                    account = attachments.account_for(query.get("cwd") or workdir())
            except ValueError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
        length = self.headers.get("Content-Length") or ""
        size = int(length) if length.isdigit() else 0
        if not size:
            return self._error(HTTPStatus.BAD_REQUEST, "that file is empty")
        if size > attachments.MAX_BYTES:
            return self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, f"files can be up to {attachments.MAX_BYTES // (1024 * 1024)} MB")
        if not PAGE_UPLOADS.acquire(timeout=30):
            return self._error(HTTPStatus.SERVICE_UNAVAILABLE, "neo is taking other files right now; try again in a minute")
        try:
            path = attachments.save(account, query.get("name") or "", self.rfile, size)
        except ValueError as exc:
            return self._error(HTTPStatus.BAD_REQUEST, str(exc))
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            log.exception("a file for a message was not saved")
            return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc)[:200])
        finally:
            PAGE_UPLOADS.release()
        return self._json({"path": path, "name": os.path.basename(path)}, HTTPStatus.CREATED)

    def _on_my_home(self, user: str, key: str) -> bool:
        """A person's own item of any kind: a reminder is kept under their name and shows them nothing, so the key only has to be sane."""
        return self._key_is_mine(user, key) or key.startswith(("loop:", "mention:"))

    def _later(self, viewer: str | None, body: dict):
        try:
            return self._json(reminders.put_off(viewer, body.get("items"), body.get("until")))
        except ValueError as exc:
            return self._error(HTTPStatus.BAD_REQUEST, str(exc))

    def _tasks_post(self, viewer: str | None, action: str, body: dict):
        """Close tasks, or put closed ones back on the list. viewer None: the owner, who alone may end live agents."""
        items = body.get("items")
        if not isinstance(items, list) or not 0 < len(items) <= 500 or not all(isinstance(i, dict) for i in items):
            return self._error(HTTPStatus.BAD_REQUEST, "items must be a list of 1 to 500 tasks")
        for item in items:
            run_id, live = item.get("id"), item.get("session") or item.get("pane")
            if live and (viewer or not fleet.valid_target(str(item.get("session")), str(item.get("pane")))):
                return self._error(HTTPStatus.BAD_REQUEST, "bad agent target")
            if not run_id and not live:
                return self._error(HTTPStatus.BAD_REQUEST, "a task needs an id")
            if run_id and not (self._viewers_run(viewer, str(run_id)) if viewer else self._run_or_404(str(run_id))):
                return None
        if action == "reopen":
            tasks.bring_back(viewer, [i["id"] for i in items if i.get("id")])
            return self._json({"ok": True})
        return self._json(tasks.close(viewer, items))

    def _person_post(self, user: str, parts: list, body: dict):
        """What a person may change on their own dashboard: their tasks, their watches and findings, their
        settings. Tasks start in their own account with their role (me.start), whatever the request says."""
        from . import me, people

        if parts in (["api", "runs"], ["api", "me", "runs"], ["api", "ask"]):
            try:
                me.check_rate(user)
                run = me.start(user, str(body.get("prompt") or body.get("question") or ""), str(body.get("engine") or "") or None)
            except (ValueError, PermissionError) as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            start_turn(run, None)
            found = watches.get_finding(str(body.get("finding") or ""))
            if found and watches.finding_owner(found) == user:
                self._mark_finding(body, {"run_id": run.id})
            return self._json({**person_run(run.meta()), "run_id": run.id}, HTTPStatus.CREATED)
        if len(parts) == 4 and parts[:2] == ["api", "runs"]:
            run = self._viewers_run(user, parts[2])
            if not run:
                return
            if parts[3] == "message":
                why = continue_refusal(user, run.meta())
                if why:
                    return self._error(HTTPStatus.FORBIDDEN, why)
                try:
                    me.check_rate(user)
                except ValueError as exc:
                    return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            return self._run_action(run, parts[3], body)
        if parts in (["api", "tasks", "close"], ["api", "tasks", "reopen"]):
            return self._tasks_post(user, parts[2], body)
        if parts == ["api", "home", "seen"]:
            home.mark_seen(user)
            return self._json({"ok": True})
        if parts == ["api", "home", "close"]:
            key = str(body.get("key") or "")
            if not self._key_is_mine(user, key):
                return self._error(HTTPStatus.NOT_FOUND, "not on your dashboard")
            return self._json(home.close_waiting(key))
        if parts == ["api", "home", "later"]:
            items = body.get("items") if isinstance(body.get("items"), list) else []
            if not all(isinstance(i, dict) and self._on_my_home(user, str(i.get("key") or "")) for i in items):
                return self._error(HTTPStatus.NOT_FOUND, "not on your dashboard")
            return self._later(user, body)
        if parts == ["api", "digest", "refresh"]:
            key = str(body.get("key") or "")
            if not digest.valid_key(key) or not self._key_is_mine(user, key):
                return self._error(HTTPStatus.BAD_REQUEST, "bad key")
            return self._json(digest.refresh(key, fleet.overview(user)), HTTPStatus.ACCEPTED)
        if parts == ["api", "watches"]:
            if body.get("id") and watches.watch_owner(str(body["id"])) != user:
                return self._error(HTTPStatus.NOT_FOUND, "no such watch")
            try:
                return self._json(watches.save({**body, "owner": user}), HTTPStatus.CREATED)
            except ValueError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
        if len(parts) == 4 and parts[:2] == ["api", "watches"] and parts[3] in ("run", "delete"):
            if not watches.get(parts[2]) or watches.watch_owner(parts[2]) != user:
                return self._error(HTTPStatus.NOT_FOUND, "no such watch")
            if parts[3] == "delete":
                watches.delete(parts[2])
                return self._json({"ok": True})
            if watch_checks_this_hour(user) >= PERSON_WATCH_CHECKS_PER_HOUR:
                return self._error(HTTPStatus.TOO_MANY_REQUESTS, "That's a lot of checks this hour; it runs on its schedule meanwhile.")
            return self._json(watches.start(parts[2], "dashboard"), HTTPStatus.ACCEPTED)
        if len(parts) == 4 and parts[:2] == ["api", "findings"] and parts[3] in ("dismiss", "reopen", "later"):
            found = watches.get_finding(parts[2])
            if not found or watches.finding_owner(found) != user:
                return self._error(HTTPStatus.NOT_FOUND, "no such finding")
            return self._set_finding(parts[2], parts[3], body)
        if parts == ["api", "mentions", "check"]:
            meta = mentions.start("dashboard", who=user)
            if not meta:
                return self._error(HTTPStatus.CONFLICT, "Your neo reads Slack with your own Claude and its Slack "
                                                        "connector: say *connect my claude* and *connect my slack* to neo.")
            return self._json(meta, HTTPStatus.ACCEPTED)
        if len(parts) == 4 and parts[:2] == ["api", "mentions"] and parts[3] in ("send", "neo", "dismiss"):
            try:  # their own mentions only: each person's are in their own store
                if parts[3] == "send":
                    return self._json(mentions.send(parts[2], str(body.get("text", "")), who=user), HTTPStatus.ACCEPTED)
                if parts[3] == "neo":
                    me.check_rate(user)
                    run = mentions.hand_to_neo(parts[2], who=user)
                    start_turn(run, None)
                    return self._json(person_run(run.meta()), HTTPStatus.CREATED)
                return self._json(mentions.dismiss(parts[2], who=user))
            except LookupError as exc:
                return self._error(HTTPStatus.NOT_FOUND, str(exc))
            except (ValueError, PermissionError) as exc:
                return self._error(HTTPStatus.CONFLICT, str(exc))
        if len(parts) == 3 and parts[:2] == ["api", "work"] and parts[2] in ("review", "fix", "merge"):
            listing = work.prs(who=user)
            pr = next((x for x in listing["mine"] if x["repo"] == body.get("repo") and x["number"] == body.get("number")), None)
            if not pr:
                return self._error(HTTPStatus.NOT_FOUND, "pull request not in your list; refresh and try again")
            if parts[2] == "merge":
                if people.role(user) != "full":
                    return self._error(HTTPStatus.FORBIDDEN, f"your role ({people.role(user)}) doesn't merge; ask a reviewer")
                try:
                    return self._json({"ok": True, "message": work.merge(pr, who=user)})
                except ValueError as exc:
                    return self._error(HTTPStatus.CONFLICT, str(exc))
            prompt = work.review_prompt(pr) if parts[2] == "review" else work.fix_ci_prompt(pr)
            try:
                me.check_rate(user)
                run = me.start(user, prompt, kind=f"pr-{parts[2]}")  # in their own account (live agents are the owner's)
            except (ValueError, PermissionError) as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            start_turn(run, None)
            return self._json({"run_id": run.id}, HTTPStatus.CREATED)
        if len(parts) == 4 and parts[:2] == ["api", "loops"] and parts[3] in LOOP_ACTIONS:
            loop = loops.STORE.read().get(parts[2])
            if not loop or loop.get("owner") != user:
                return self._error(HTTPStatus.NOT_FOUND, "no such follow-up")
            return self._json(loops.set_status(parts[2], LOOP_ACTIONS[parts[3]]))
        if parts == ["api", "settings"]:
            engine = body.get("default_engine")
            if engine is not None:
                if engine not in ENGINES:
                    return self._error(HTTPStatus.BAD_REQUEST, f"default_engine must be one of {', '.join(ENGINES)}")
                people.save(user, user, engine=engine)
            return self._json(self._settings_for(user))
        return self._error(HTTPStatus.FORBIDDEN, "not on your dashboard")

    def _slack_read(self, meta: dict, body: dict):
        """neo-slack: the conversation this run was started from, nothing else (cos/slackread.py)."""
        import base64
        from . import slackread

        channel = meta.get("slack_channel")
        asked = str(body.get("channel") or "").strip()
        hint = " Say \"connect my slack\" for instructions to use Slack in Claude."
        try:
            if asked:
                return self._json({"status": "refused", "text": "Your neo can only read the conversation this task came from." + hint})
            what = body.get("slack")
            if what == "search":
                return self._json({"status": "refused", "text": "Use Claude's Slack connector to search Slack." + hint})
            if what == "upload-check":  # neo-slack upload asks first, so a refusal arrives as words, not a reset
                refusal = upload_refusal(meta)
                return self._json({"status": "refused", "text": refusal} if refusal else {"status": "ok"})
            if what == "say":  # also work done for someone else, in the thread that asked for it
                from . import broker
                why = broker.say(meta, str(body.get("text") or ""))
                return self._json({"status": "refused", "text": why} if why else {"status": "ok"})
            if is_a2a(meta):  # its token is for neo-ask only
                return self._json({"status": "refused", "text": "A run helping another person's neo can't read Slack."})
            if what == "file":
                name, data = slackread.file(channel, str(body.get("file") or ""))
                return self._json({"status": "ok", "name": name, "data": base64.b64encode(data).decode()})
            if not channel:
                return self._json({"status": "refused", "text": "This task didn't start in Slack, so there's no conversation to read." + hint})
            if what == "history":
                return self._json({"status": "ok", "messages": slackread.history(channel, int(body.get("limit") or 100),
                                                                                  str(body.get("before") or "") or None)})
            if what == "thread":
                return self._json({"status": "ok", "messages": slackread.thread(channel, str(body.get("ts") or meta.get("slack_thread") or ""))})
        except (RuntimeError, PermissionError, ValueError, OSError) as exc:
            return self._json({"status": "refused", "text": str(exc)})
        return self._json({"status": "refused", "text": "unknown request"})

    def do_POST(self):
        if urlparse(self.path).path == "/api/a2a/ask":
            return self._a2a_ask()
        if urlparse(self.path).path == "/api/a2a/file":
            return self._a2a_file()
        if urlparse(self.path).path == "/api/a2a/upload":
            return self._a2a_upload()
        if urlparse(self.path).path == "/login":
            return self._login()
        if urlparse(self.path).path == "/api/uploads":
            return self._upload()
        person = self._person()
        if person:
            if not self._same_origin_json():
                return self._error(HTTPStatus.FORBIDDEN, "cross-origin or non-JSON request refused")
            return self._person_post(person, self._route(), self._read_json() or {})
        if not self._authorized():
            return self._error(HTTPStatus.FORBIDDEN, "not allowed: use localhost, an allowed Tailscale login, or COS_TOKEN")
        if not self._same_origin_json():
            return self._error(HTTPStatus.FORBIDDEN, "cross-origin or non-JSON request refused")
        parts = self._route()
        body = self._read_json()
        if len(parts) == 5 and parts[:2] == ["api", "agents"]:
            session, pane, action = unquote(parts[2]), unquote(parts[3]), parts[4]
            if not fleet.valid_target(session, pane) or action not in fleet.ACTIONS:
                return self._error(HTTPStatus.BAD_REQUEST, "bad agent target or action")
            keys = (body or {}).get("keys") or []
            if not isinstance(keys, list) or not all(isinstance(k, str) and 0 < len(k) < 32 and not k.startswith("-") for k in keys):
                return self._error(HTTPStatus.BAD_REQUEST, "keys must be a list of key names")
            try:
                fleet.act(session, pane, action, str((body or {}).get("text", "")), keys)
            except ValueError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            except HerdrError as exc:
                return self._error(HTTPStatus.CONFLICT if exc.code == "agent_blocked" else HTTPStatus.BAD_GATEWAY, str(exc))
            return self._json({"ok": True})
        if parts == ["api", "brief"]:
            return self._json(brief.start("dashboard"), HTTPStatus.ACCEPTED)
        if parts == ["api", "ask"]:
            question = str((body or {}).get("question", "")).strip()
            if not question:
                return self._error(HTTPStatus.BAD_REQUEST, "question required")
            try:
                run = Run.create("claude", question[:2000], workdir(), "readonly", source="dashboard",
                                 extra={"kind": "ask", "title": f"Ask: {question[:100]}",
                                        "system_prompt": ask.system_prompt(ask.current_snapshot()),
                                        "cli_args": watches.cli_args()[0]})
            except ValueError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            start_turn(run, None)
            return self._json(run.meta(), HTTPStatus.CREATED)
        if parts == ["api", "memory", "apply"]:
            from . import autonomy
            which, shown = (body or {}).get("which"), (body or {}).get("review")
            if not (which == "all" or (isinstance(which, list) and which
                                        and all(isinstance(n, int) and not isinstance(n, bool) and 0 < n < 100 for n in which))):
                return self._error(HTTPStatus.BAD_REQUEST, "which must be \"all\" or a list of proposal numbers")
            if not isinstance(shown, str) or not shown:
                return self._error(HTTPStatus.BAD_REQUEST, "the id of the review shown is required; reload the page")
            try:
                return self._json({"results": autonomy.apply_from_dashboard(which, shown), "review": autonomy.view()})
            except ValueError as exc:
                return self._error(HTTPStatus.CONFLICT, str(exc))
        if parts in (["api", "tasks", "close"], ["api", "tasks", "reopen"]):
            return self._tasks_post(None, parts[2], body or {})
        if parts == ["api", "home", "seen"]:
            home.mark_seen()
            return self._json({"ok": True})
        if parts == ["api", "mentions", "check"]:
            return self._json(mentions.start("dashboard"), HTTPStatus.ACCEPTED)
        if len(parts) == 4 and parts[:2] == ["api", "mentions"] and parts[3] in ("send", "neo", "dismiss"):
            try:
                if parts[3] == "send":
                    return self._json(mentions.send(parts[2], str((body or {}).get("text", ""))), HTTPStatus.ACCEPTED)
                if parts[3] == "neo":
                    run = mentions.hand_to_neo(parts[2])
                    start_turn(run, None)
                    return self._json(run.meta(), HTTPStatus.CREATED)
                return self._json(mentions.dismiss(parts[2]))
            except LookupError as exc:
                return self._error(HTTPStatus.NOT_FOUND, str(exc))
            except ValueError as exc:
                return self._error(HTTPStatus.CONFLICT, str(exc))
        if parts == ["api", "digest", "refresh"]:
            key = str((body or {}).get("key", ""))
            if not digest.valid_key(key):
                return self._error(HTTPStatus.BAD_REQUEST, "bad key")
            return self._json(digest.refresh(key, fleet.overview()), HTTPStatus.ACCEPTED)
        if parts == ["api", "home", "close"]:
            try:
                return self._json(home.close_waiting(str((body or {}).get("key", ""))))
            except ValueError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
        if parts == ["api", "home", "later"]:
            return self._later(None, body or {})
        if parts == ["api", "home", "do"]:
            try:
                return self._json(do_recommendation(str((body or {}).get("key", ""))), HTTPStatus.ACCEPTED)
            except LookupError as exc:
                return self._error(HTTPStatus.NOT_FOUND, str(exc))
            except (ValueError, HerdrError) as exc:
                return self._error(HTTPStatus.CONFLICT, str(exc))
        if len(parts) == 4 and parts[:2] == ["api", "loops"] and parts[3] in LOOP_ACTIONS:
            try:
                return self._json(loops.set_status(parts[2], LOOP_ACTIONS[parts[3]]))
            except ValueError as exc:
                return self._error(HTTPStatus.NOT_FOUND, str(exc))
        if parts == ["api", "settings"]:
            try:
                body = body or {}
                choice = body.get("notifications")
                if "notifications" in body and choice not in (None, "on", pause.FOREVER):
                    if not isinstance(choice, str):
                        raise ValueError("notifications must be \"on\", \"forever\" or a duration like \"2h\"")
                    pause.parse_duration(choice)  # validate before saving anything
                settings.save(**{k: v for k, v in body.items() if k in ("default_engine",)})
                if "notifications" in body:
                    pause.apply(choice)
            except ValueError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            return self._json({"default_engine": default_engine(), "notifications": pause.state()})
        if parts == ["api", "watches"]:
            try:
                return self._json(watches.save(body or {}), HTTPStatus.CREATED)
            except ValueError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
        if len(parts) == 4 and parts[:2] == ["api", "watches"] and parts[3] in ("run", "delete"):
            if not watches.get(parts[2]):
                return self._error(HTTPStatus.NOT_FOUND, "no such watch")
            if parts[3] == "delete":
                watches.delete(parts[2])
                return self._json({"ok": True})
            return self._json(watches.start(parts[2], "dashboard"), HTTPStatus.ACCEPTED)
        if len(parts) == 4 and parts[:2] == ["api", "system-watches"] and parts[3] in ("run", "on", "off"):
            from . import system_watches
            try:
                if parts[3] == "run":
                    return self._json(system_watches.run(parts[2]), HTTPStatus.ACCEPTED)
                return self._json(system_watches.set_on(parts[2], parts[3] == "on"))
            except ValueError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                return self._error(HTTPStatus.BAD_GATEWAY, str(exc))
        if len(parts) == 4 and parts[:2] == ["api", "findings"] and parts[3] in ("dismiss", "reopen", "later"):
            return self._set_finding(parts[2], parts[3], body or {})
        if parts == ["api", "session", "resume"]:
            body = body or {}
            path = Path(str(body.get("path", "")))
            engine = memory.engine_of(path) if body.get("path") else None
            prompt = str(body.get("prompt", "")).strip()
            if not engine or not prompt:
                return self._error(HTTPStatus.BAD_REQUEST, "a session and a message are required")
            info = memory.session_info(path, engine)
            if not info.get("session_id"):
                return self._error(HTTPStatus.BAD_REQUEST, "this session has no id to resume")
            cwd = info.get("cwd") if info.get("cwd") and os.path.isdir(info["cwd"]) else workdir()
            from .interactive import InteractiveRun

            try:
                irun = InteractiveRun.start(engine, prompt, cwd, label="resume", source="dashboard",
                                            # account None: the session is in neo's own home (cos/memory.py),
                                            # so it continues there; a person's account couldn't find it
                                            extra={"kind": "resume", "resumed_from": str(path), "title": f"Continued: {info['title']}",
                                                   "account": None},
                                            agent_args=memory.resume_args(engine, info["session_id"]), system=agent_brief(cwd))
            except (ValueError, HerdrError) as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            LIVE_RUNS.append(irun)
            meta = irun.run.meta()
            return self._json({"session": meta["herdr_session"], "pane_id": meta["herdr_pane"]}, HTTPStatus.CREATED)
        if len(parts) == 3 and parts[:2] == ["api", "work"] and parts[2] in ("review", "fix", "merge"):
            body = body or {}
            listing = work.prs()
            pr = next((x for x in listing["mine"]
                       if x["repo"] == body.get("repo") and x["number"] == body.get("number")), None)
            if not pr:
                return self._error(HTTPStatus.NOT_FOUND, "pull request not in your lists; refresh and try again")
            if parts[2] == "merge":
                if pr not in listing["mine"]:
                    return self._error(HTTPStatus.FORBIDDEN, "you can only merge your own pull requests from here")
                try:
                    return self._json({"ok": True, "message": work.merge(pr)})
                except ValueError as exc:
                    return self._error(HTTPStatus.CONFLICT, str(exc))
            cwd = work.repo_dir(pr["repo"]) or workdir()
            standing = agent_brief(cwd)
            # account None: the checkout is neo's own (work.repo_dir), so the review runs where it is, like live agents
            extra = {"kind": f"pr-{parts[2]}", "pr_url": pr["url"], "system_prompt": standing, "conclude": bool(standing),
                     "title": f"Review: {pr['title']}" if parts[2] == "review" else f"Fix CI: {pr['title']}", "account": None}
            try:
                if parts[2] == "review":
                    run = Run.create(default_engine(), work.review_prompt(pr), cwd, "full", source="dashboard", extra=extra)
                    start_turn(run, None)
                    return self._json({"run_id": run.id}, HTTPStatus.CREATED)
                from .interactive import InteractiveRun

                irun = InteractiveRun.start(default_engine(), work.fix_ci_prompt(pr), cwd, label=f"fix-{pr['repo_name']}-{pr['number']}",
                                            source="dashboard", system=agent_brief(cwd),
                                            # account None: neo's own checkout, like the review above
                                            extra={"kind": "pr-fix", "pr_url": pr["url"], "title": f"Fix CI: {pr['title']}", "account": None})
                LIVE_RUNS.append(irun)
                meta = irun.run.meta()
                return self._json({"run_id": meta["id"], "session": meta["herdr_session"], "pane_id": meta["herdr_pane"]}, HTTPStatus.CREATED)
            except (ValueError, HerdrError) as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
        if parts == ["api", "live"]:
            body = body or {}
            engine = str(body.get("engine", ""))
            if engine not in ENGINES:
                return self._error(HTTPStatus.BAD_REQUEST, f"engine must be one of {ENGINES}")
            try:
                from .interactive import InteractiveRun

                cwd, account, branch, standing = place_task(body)
                irun = InteractiveRun.start(
                    engine, str(body.get("prompt", "")), cwd,
                    label="dash", source="dashboard", system=standing,
                    extra={"branch": branch, "account": account},
                )
            except (ValueError, HerdrError) as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            except (RuntimeError, OSError, subprocess.SubprocessError) as exc:  # say why, rather than drop the request
                log.exception("a task from the dashboard did not start")
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, f"the task could not start: {str(exc)[:300]}")
            LIVE_RUNS.append(irun)
            meta = irun.run.meta()
            self._mark_finding(body, {"run_id": meta["id"], "session": meta["herdr_session"], "pane_id": meta["herdr_pane"]})
            return self._json({"run_id": meta["id"], "session": meta["herdr_session"], "pane_id": meta["herdr_pane"]}, HTTPStatus.CREATED)
        if parts == ["api", "runs"]:
            if body is None:
                return self._error(HTTPStatus.BAD_REQUEST, "JSON body required")
            try:
                cwd, account, branch, standing = place_task(body)
                run = Run.create(
                    engine=str(body.get("engine", "")),
                    prompt=str(body.get("prompt", "")),
                    cwd=cwd,
                    mode=str(body.get("mode", "readonly")),
                    source="dashboard",
                    extra={"system_prompt": standing, "conclude": bool(standing), "branch": branch, "account": account},
                )
            except ValueError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            except (RuntimeError, OSError, subprocess.SubprocessError) as exc:  # say why, rather than drop the request
                log.exception("a task from the dashboard did not start")
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, f"the task could not start: {str(exc)[:300]}")
            start_turn(run, None)
            self._mark_finding(body, {"run_id": run.id})
            return self._json(run.meta(), HTTPStatus.CREATED)

        if len(parts) == 4 and parts[:2] == ["api", "runs"]:
            run = self._run_or_404(parts[2])
            if not run:
                return
            return self._run_action(run, parts[3], body)
        self._error(HTTPStatus.NOT_FOUND, "not found")

    def _run_action(self, run: Run, action: str, body: dict | None):
        """Seen, rename, cancel or a follow-up message on one run (the caller checked whose it is)."""
        meta = fresh_meta(run)
        if action == "seen":
            fleet.mark_run_seen(run.id)
            return self._json({"ok": True})
        if action == "rename":
            try:
                title = fleet.clean_title((body or {}).get("title", ""))
            except ValueError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
            if not title:
                return self._error(HTTPStatus.BAD_REQUEST, "title is required")
            run.update_meta(title=title)
            return self._json({"ok": True})
        if action == "message" and reply_in_thread(meta):
            prompt = str((body or {}).get("prompt", "")).strip()
            if not prompt:
                return self._error(HTTPStatus.BAD_REQUEST, "prompt is required")
            try:
                send_reply(meta, prompt, str((body or {}).get("id") or ""))
            except TimeoutError:
                return self._error(HTTPStatus.GATEWAY_TIMEOUT, "Slack hasn't confirmed it yet; trying again won't send it twice")
            except Exception as exc:  # noqa: BLE001 - Slack said no
                log.exception("a reply to run %s did not reach its thread", run.id)
                return self._error(HTTPStatus.BAD_GATEWAY, f"your message did not reach the Slack thread: {str(exc)[:200]}")
            return self._json({"ok": True}, HTTPStatus.ACCEPTED)
        if meta.get("runtime", "headless") != "headless":
            return self._error(HTTPStatus.CONFLICT, "live runs are controlled from Slack or `herdr session attach`")
        if action == "cancel":
            if meta["status"] != "running":
                return self._error(HTTPStatus.CONFLICT, "run is not running")
            run.cancel()
            return self._json({"ok": True})
        if action == "message":
            prompt = str((body or {}).get("prompt", "")).strip()
            if not prompt:
                return self._error(HTTPStatus.BAD_REQUEST, "prompt is required")
            if meta["status"] == "running":
                return self._error(HTTPStatus.CONFLICT, "wait for the current turn to finish")
            if not meta.get("session_id"):
                return self._error(HTTPStatus.CONFLICT, "no session to continue")
            start_turn(run, prompt)
            return self._json({"ok": True}, HTTPStatus.ACCEPTED)
        self._error(HTTPStatus.NOT_FOUND, "not found")

    def _set_finding(self, fid: str, action: str, body: dict) -> None:
        if not watches.get_finding(fid):
            return self._error(HTTPStatus.NOT_FOUND, "no such finding")
        try:
            if action == "later":
                return self._json(watches.set_later(fid, body.get("until")))
            return self._json(watches.set_status(fid, "dismissed" if action == "dismiss" else "new"))
        except ValueError as exc:
            return self._error(HTTPStatus.BAD_REQUEST, str(exc))

    @staticmethod
    def _mark_finding(body: dict | None, work_ref: dict) -> None:
        """A task started from a watch finding: remember which agent is working on it."""
        fid = str((body or {}).get("finding") or "")
        if fid and watches.get_finding(fid):
            watches.set_status(fid, "working", work_ref)

    # ----------------------------------------------------------------- stream

    def _stream(self, run: Run, person: bool = False):
        """person: a teammate's own dashboard, which gets their run without neo's instructions or another
        person's words (person_run, hidden_from_person); event numbering stays the same either way."""
        fleet.mark_run_seen(run.id)  # you opened it: it no longer needs reading on the board
        stream_meta = run.meta() if person else {}  # its kind decides what a person's view leaves out
        query = parse_qs(urlparse(self.path).query)
        try:
            start = max(0, int((query.get("from") or ["0"])[0]))
        except ValueError:
            start = 0
        # tail=N (dashboard v2, first open): start at the last N drawn events and say where that is,
        # so a long run paints at once; the page fetches earlier ones from /events when scrolled up.
        tail = None
        if "from" not in query and (query.get("tail") or [""])[0].isdigit():
            path0 = run.dir / "events.jsonl"
            start = tail = tail_start(path0, int(query["tail"][0])) if path0.exists() else 0
        # lean=1 (dashboard v2): each event cut like the agent view and the stream gzipped, flushed in
        # sync points so every write can be read at once. Over Tailscale a long run went 940 KB -> ~100 KB.
        lean = (query.get("lean") or [""])[0] == "1"
        packer = zlib.compressobj(6, zlib.DEFLATED, 31) if lean and "gzip" in (self.headers.get("Accept-Encoding") or "") else None
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        if packer:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.end_headers()

        def write(data: bytes) -> None:
            self.wfile.write(packer.compress(data) if packer else data)

        def flush() -> None:
            if packer:
                self.wfile.write(packer.flush(zlib.Z_SYNC_FLUSH))
            self.wfile.flush()

        if tail is not None:
            write(f"event: window\ndata: {json.dumps({'from': tail})}\n\n".encode())
        path = run.dir / "events.jsonl"
        seq = 0
        unflushed = 0
        last_meta = None
        last_beat = time.monotonic()
        try:
            with path.open() as fh:
                while True:
                    line = fh.readline()
                    if line.endswith("\n"):
                        if seq >= start:
                            # a hidden step still takes its place (as an ignored "debug" event): the page
                            # resumes from the number of events it has, so numbering must not shift
                            data = HIDDEN_EVENT if person and self._hidden_line(stream_meta, line) else line.strip()
                            if lean:
                                data = lean_line(data)
                            write(f"event: timeline\ndata: {data}\n\n".encode())
                            unflushed += 1
                            if unflushed >= STREAM_BATCH:  # a long backlog still starts painting early
                                flush()
                                unflushed = 0
                        seq += 1
                        continue
                    if unflushed:  # caught up: send what we have in one write, not one per event
                        flush()
                        unflushed = 0
                    if line:  # partial line still being written
                        fh.seek(fh.tell() - len(line.encode()))
                    meta = fresh_meta(run)
                    snapshot = (meta["status"], meta.get("session_id"), meta.get("cost_usd"), meta.get("turns"), meta.get("continued_by"))
                    if snapshot != last_meta:
                        shown = page_run(meta, person)
                        write(f"event: meta\ndata: {json.dumps(shown)}\n\n".encode())
                        flush()
                        last_meta = snapshot
                    if time.monotonic() - last_beat > HEARTBEAT_SECONDS:
                        write(b": keep-alive\n\n")
                        flush()
                        last_beat = time.monotonic()
                    time.sleep(POLL_SECONDS)
        except (BrokenPipeError, ConnectionResetError):
            return

    @staticmethod
    def _hidden_line(meta: dict, line: str) -> bool:
        try:
            return hidden_from_person(meta, json.loads(line))
        except ValueError:
            return True  # unreadable: leave it out of someone's view rather than guess

    def _v2_static(self, rest: list):
        """Dashboard v2: the built web app under static/v2. Hashed assets are cached for good; any other
        path gets index.html, so a deep link opens the app. Nothing outside the folder is ever served."""
        root = (STATIC / "v2").resolve()
        path = root.joinpath(*rest).resolve() if rest else root / "index.html"
        if not path.is_relative_to(root) or not path.is_file():
            path = root / "index.html"
        if not path.is_file():
            return self._error(HTTPStatus.NOT_FOUND, "dashboard v2 is not built")
        body = path.read_bytes()
        content_type = V2_TYPES.get(path.suffix, "application/octet-stream")
        immutable = path.parent.name == "assets" and path.parent.parent == root
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        if (content_type.startswith(("text/", "application/javascript", "image/svg", "application/json"))
                and "gzip" in (self.headers.get("Accept-Encoding") or "")):
            body = gzip.compress(body, compresslevel=6)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if immutable else "no-store")
        if content_type.startswith("text/html"):
            from .media import FRAME_POLICY
            self.send_header("Content-Security-Policy", FRAME_POLICY)  # a page an agent made can't leave its frame for another site
        self.end_headers()
        self.wfile.write(body)

    def _static(self, name: str, content_type: str):
        body = (STATIC / name).read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        if content_type.startswith("text/") and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body = gzip.compress(body, compresslevel=6)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._remember_token()
        self.end_headers()
        self.wfile.write(body)

    def _remember_token(self):
        """Remember a good ?token= as a cookie, so a phone bookmark without it keeps working."""
        query_token = (parse_qs(urlparse(self.path).query).get("token") or [""])[0]
        if query_token and self._token_ok():
            from .dashlink import public_url
            secure = "; Secure" if public_url().startswith("https://") else ""
            self.send_header("Set-Cookie", f"cos_token={query_token}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Strict{secure}")

    def _to_default_dashboard(self):
        """/ opens dashboard v2 (the classic one is at /v1). The browser keeps the #fragment across the
        redirect, so old Slack links (#<run id>, #/agent/..., #/finding/...) still land, and ?token= leaves the address."""
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", DEFAULT_DASHBOARD)
        self.send_header("Cache-Control", "no-store")
        self._remember_token()
        self.send_header("Content-Length", "0")
        self.end_headers()


def adopt_orphans() -> list[str]:
    """After a restart, keep following every background run whose engine is still running."""
    adopted = []
    for meta in list_runs(200, include_running=True):
        if meta.get("runtime", "headless") != "headless" or meta.get("status") != "running":
            continue
        run = Run(meta["id"])
        if not pid_alive(meta.get("pid")):
            if not meta.get("pid") and meta.get("retry_owner") and not pid_alive(meta["retry_owner"]):
                # Waiting to auto-restart when the bot that owned it stopped: nobody will resume it.
                run.update_meta(status="failed", retry_owner=None, note="bot restarted during an auto-restart wait")
            continue

        def follow(run=run):
            with ACTIVE_LOCK:
                ACTIVE[run.id] = run
            try:
                run.adopt()
            finally:
                with ACTIVE_LOCK:
                    ACTIVE.pop(run.id, None)
            if run.meta().get("kind") == "watch":
                watches.checked(run)

        threading.Thread(target=follow, daemon=True, name=f"adopt-{run.id}").start()
        adopted.append(run.id)
    return adopted


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys

        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return  # a phone dropped the connection (sleep, network change): not an error
        super().handle_error(request, client_address)


def serve(host: str = "127.0.0.1", port: int = 8787) -> None:
    if host not in ("127.0.0.1", "localhost") and not os.environ.get("COS_TOKEN"):
        print("warning: listening beyond localhost without COS_TOKEN; anyone who can reach this port can run agents")
    adopted = adopt_orphans()
    if adopted:
        print(f"following {len(adopted)} run(s) started before this restart")
    # At boot launchd can start us before Tailscale has assigned its address; wait for it.
    for attempt in range(60):
        try:
            httpd = Server((host, port), Handler)
            break
        except OSError as e:
            if e.errno != errno.EADDRNOTAVAIL or attempt == 59:
                raise
            if attempt == 0:
                print(f"waiting for {host} to become available (Tailscale not up yet?)")
            time.sleep(5)
    print(f"cos dashboard on http://{host}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
