"""What became of a task's work: the pull requests it opened, and whether they are merged and live.

A finished task used to say "Done" whether its change was live, merged or still waiting in an open pull request.

Whose PR it is: many tasks read a PR, one opened it. That is the task whose tools first showed its link, when GitHub
created it during that step or up to OPENED_WITHIN seconds before its answer; or later (a background step), when it was
created while the task ran and by the login that opened that person's other PRs. Matching `gh pr create` commands
misses most (scripts, helpers).
When GitHub does not answer, a task is "checking": it is never called finished on a guess.
Live: only with proof. NEO_PROD_SELECTIONS ("owner/repo:folder") names the folder whose JSON files record the commit
production runs for each app; a merged PR is live when every app of its repo runs a commit that contains it. Without a record it is "unknown".

GitHub is read in a background thread; the lists only read what it left (COS_HOME/outcomes.json).
"""

from __future__ import annotations

import calendar
import json
import logging
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

from .loop_reconcile import DOCS, PR_URL, PROD_PATH, _repo, _repos
from .runner import Run, runs_dir
from .store import JsonStore

log = logging.getLogger(__name__)
STORE = JsonStore("outcomes.json")  # pr url -> what GitHub said, and "deploy"
LINK = re.compile(rb"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")
OPENED_WITHIN = 180
CLOCK_SLACK = 60
EVERY = 60  # seconds between two passes
OPEN_EVERY, MERGED_EVERY, UNREADABLE_EVERY = 120, 300, 3600
BATCH = 25
AT_ONCE = 4  # questions to GitHub at the same time
KEEP_DAYS = 45
SKIP_KINDS = {"mentions", "mention-send", "loops", "watch", "brief", "ask"}  # they read many PRs and open none
SHA = re.compile(r"^[0-9a-f]{40}$")
# Quotes inside a step's text are escaped, so these only match the line's own fields.
CALL_ID = re.compile(rb'"(?:tool_use_id|item_id|id)":\s*"([\w-]+)"')
STAMP = re.compile(rb'"(?:ts|timestamp)":\s*"?([^",}]+)')

_lock = threading.Lock()
_files: dict[str, dict] = {}  # path -> {"ino", "at": bytes read, "links", "calls": steps with no answer yet}
_seen: dict[str, tuple[tuple, dict]] = {}  # run id -> (its files' sizes when read, {url: (when that step began, when it answered)})
_started = 0.0
_running = False


def _ts(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(calendar.timegm(time.strptime(str(value)[:19], "%Y-%m-%dT%H:%M:%S")))
    except ValueError:
        return 0.0


def _paths(meta: dict) -> list[Path]:
    """A background run keeps its steps in events.jsonl, a live one in the engine's own transcript."""
    out = [runs_dir() / meta["id"] / "events.jsonl"]
    return out + [Path(meta["transcript_path"])] if meta.get("transcript_path") else out


def _sizes(meta: dict) -> tuple:
    out = []
    for path in _paths(meta):
        try:
            out.append(path.stat().st_size)
        except OSError:
            out.append(-1)
    return tuple(out)


def _links(path: Path) -> dict:
    """{pr url: (when the step that first showed it began, when it answered)}. Only what was added since the last pass is read."""
    try:
        st = path.stat()
    except OSError:
        return {}
    known = _files.get(str(path))
    if not known or known["ino"] != st.st_ino or st.st_size < known["at"]:
        known = {"ino": st.st_ino, "at": 0, "links": {}, "calls": {}}
    if st.st_size > known["at"]:
        links, calls = dict(known["links"]), dict(known["calls"])
        try:
            with path.open("rb") as fh:
                fh.seek(known["at"])
                data = fh.read()
        except OSError:
            return known["links"]
        whole = data[: data.rfind(b"\n") + 1]  # the last line may still be being written
        for line in whole.splitlines():
            answer = b"tool_result" in line
            if not answer and b"tool_call" not in line and b"tool_use" not in line:
                continue
            stamp = STAMP.search(line)
            at = _ts(stamp.group(1).decode(errors="replace")) if stamp else 0.0
            ids = [i.decode() for i in CALL_ID.findall(line)]
            if not answer:
                calls.update({i: at for i in ids if at})
                continue
            began = min((calls.pop(i) for i in ids if i in calls), default=at)
            if at and b"/pull/" in line:
                for url in {u.decode() for u in LINK.findall(line)} - links.keys():
                    links[url] = (began, at)
        known = {"ino": st.st_ino, "at": known["at"] + len(whole), "links": links, "calls": calls}
    _files[str(path)] = known
    return known["links"]


def _read_runs(metas: list[dict]) -> None:
    for meta in metas:
        sizes = _sizes(meta)
        links: dict = {}
        for path in _paths(meta):
            for url, when in _links(path).items():
                links[url] = min(when, links.get(url, when), key=lambda w: w[1])
        with _lock:
            _seen[meta["id"]] = (sizes, links)


def _query(text: str) -> tuple[dict, set]:
    """(GitHub's answer, the fields it said do not exist or are not ours to see). Any other empty field got no answer."""
    try:
        done = subprocess.run(["gh", "api", "graphql", "-f", f"query={text}"], capture_output=True, text=True, timeout=60)
        answer = json.loads(done.stdout or "{}")
        found = answer.get("data")
        missing = {str((e.get("path") or [""])[0]) for e in answer.get("errors") or [] if e.get("type") == "NOT_FOUND"}
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError, IndexError):
        found, missing = None, set()
    if not isinstance(found, dict):
        log.warning("outcomes: a GitHub query failed")
        return {}, set()
    return found, missing


def _ask(urls: list[str], fields: str) -> dict:
    """{url: GitHub's answer for that PR, None when it says there is no such PR for us}; one it did not answer for is left out."""
    def ask(chunk: list) -> dict:
        data, missing = _query("{ " + " ".join(
            f"p{n}: repository(owner: {json.dumps(m.group(1))}, name: {json.dumps(m.group(2))}) {{ pullRequest(number: {int(m.group(3))}) {{ {fields} }} }}"
            for n, (_, m) in enumerate(chunk)) + " }")
        said = {url: (data.get(f"p{n}") or {}).get("pullRequest") for n, (url, _) in enumerate(chunk)}
        return {url: p for n, (url, p) in enumerate(said.items()) if p or f"p{n}" in missing}

    pairs = [(u, PR_URL.match(u)) for u in urls]
    out: dict = {}
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for part in pool.map(ask, [pairs[i:i + BATCH] for i in range(0, len(pairs), BATCH)]):
            out.update(part)
    return out


def created(urls: list[str]) -> dict:
    """{url: (when the PR was created, by which login)}; (0, "") for one GitHub will not show."""
    return {u: (_ts((p or {}).get("createdAt")), ((p or {}).get("author") or {}).get("login") or "")
            for u, p in _ask(urls, "createdAt author { login }").items()}


def fetch(urls: list[str]) -> dict:
    """What GitHub says about each PR. One it will not show is {"state": None}."""
    out: dict = {}
    for url, p in _ask(urls, "state isDraft createdAt mergedAt reviewDecision changedFiles mergeCommit { oid } files(first: 100) { nodes { path } } "
                             "commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }").items():
        if not p:
            out[url] = {"state": None}
            continue
        paths = [f["path"] for f in ((p.get("files") or {}).get("nodes") or [])]
        commits = (p.get("commits") or {}).get("nodes") or []
        rollup = ((commits[0].get("commit") or {}).get("statusCheckRollup") or {}) if commits else {}
        out[url] = {"state": p["state"], "draft": bool(p.get("isDraft")), "created": _ts(p.get("createdAt")),
                    "merged": _ts(p.get("mergedAt")) or None, "review": p.get("reviewDecision"), "ci": rollup.get("state"),
                    "sha": (p.get("mergeCommit") or {}).get("oid"),
                    "docs": bool(paths) and len(paths) == p.get("changedFiles") and all(DOCS.search(f) for f in paths),
                    "prod_files": any(PROD_PATH.search(f) for f in paths)}
    return out


def production() -> dict:
    """{"owner/repo" in lower case: [commits production runs]}, from the folder NEO_PROD_SELECTIONS names."""
    where, _, folder = os.environ.get("NEO_PROD_SELECTIONS", "").strip().partition(":")
    owner, _, name = where.partition("/")
    if not (owner and name and folder):
        return {}
    data, _ = _query(f"{{ repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ object(expression: {json.dumps('HEAD:' + folder.strip('/'))}) "
                  "{ ... on Tree { entries { name object { ... on Blob { text } } } } } } }")
    out: dict = {}
    for entry in ((data.get("repository") or {}).get("object") or {}).get("entries") or []:
        try:
            record = json.loads((entry.get("object") or {}).get("text") or "")
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        source = record.get("source") if isinstance(record.get("source"), dict) else {}
        repo = str(source.get("repository") or record.get("source_repository") or "").lower()
        sha = str(source.get("sha") or record.get("source_sha") or "")
        if repo and SHA.match(sha):
            out.setdefault(repo, []).append(sha)
    return out


def contains(repo: str, sha: str, newer: str) -> Optional[bool]:
    """Whether commit `newer` has `sha` in its history. None when GitHub did not say."""
    try:
        done = subprocess.run(["gh", "api", f"repos/{repo}/compare/{sha}...{newer}?per_page=1", "--jq", ".status"],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    status = done.stdout.strip() if done.returncode == 0 else ""
    return status in ("ahead", "identical") if status in ("ahead", "identical", "behind", "diverged") else None


def _never_deploys(pr: dict) -> bool:
    return bool(pr.get("docs")) or _repo(pr["url"]) in _repos("NEO_NO_DEPLOY_REPOS")


def deployed(url: str, pr: dict, prod: dict, contains: Callable = contains) -> str:
    """live | none (nothing to deploy) | waiting (production runs an older commit) | unknown (no proof either way)"""
    repo = _repo(url)
    if _never_deploys({**pr, "url": url}):
        return "none"
    if repo in _repos("NEO_ON_MERGE_REPOS"):
        return "live" if pr.get("prod_files") else "none"
    m = PR_URL.match(url)
    full = f"{m.group(1)}/{m.group(2)}"
    commits = prod.get(full.lower())
    if not commits or not SHA.match(pr.get("sha") or ""):
        return "unknown"
    answers = [contains(full, pr["sha"], commit) for commit in commits]
    return "waiting" if False in answers else "unknown" if None in answers else "live"


def _settled(pr: dict) -> bool:
    return pr.get("state") == "CLOSED" or (pr.get("state") == "MERGED" and pr.get("deploy") in ("live", "none"))


def _due(pr: dict, now: float) -> bool:
    if not pr.get("owner"):
        return False  # some task read it; none opened it
    every = UNREADABLE_EVERY if not pr.get("state") else OPEN_EVERY if pr["state"] == "OPEN" else MERGED_EVERY
    return not _settled(pr) and now - pr.get("checked", 0) >= every


def _first(url: str) -> Optional[tuple]:
    """(the run whose tools showed this link first, when that step began, when it answered)"""
    with _lock:
        found = min(((links[url][1], run_id, links[url][0]) for run_id, (_, links) in _seen.items() if url in links), default=None)
    return (found[1], found[2], found[0]) if found else None


def _claims(when: dict, known: dict, metas: list[dict]) -> tuple[dict, dict]:
    """({url: the run that opened it}, {url: the run that may have}) for the PRs in `when` (see created()). It may have
    when it was the first to have a PR created while it ran, and no login of its person is known yet to compare."""
    people = {m["id"]: m.get("slack_user") for m in metas}
    started = {m["id"]: _ts(m.get("created_at")) for m in metas}
    logins = {(people[p["owner"]], p["author"]) for p in known.values() if p.get("author") and p.get("owner") in people}
    out, unsure, late = {}, {}, []
    for url, (at, author) in when.items():
        first = _first(url)
        if not first or not at:
            continue
        run_id, began, answered = first
        if began - CLOCK_SLACK <= at <= answered + CLOCK_SLACK or 0 <= answered - at <= OPENED_WITHIN:
            out[url] = run_id
            if author and run_id in people:
                logins.add((people[run_id], author))
        else:
            late.append((url, run_id, at, author))
    late = [(url, run_id, author) for url, run_id, at, author in late if run_id in people and at >= started[run_id] > 0]
    for url, run_id, author in late + [(u, p["unsure"], p.get("author")) for u, p in known.items() if p.get("unsure")]:
        if run_id not in people:
            unsure[url] = run_id  # off the list for now
            continue
        if (people[run_id], author) in logins:
            out[url] = run_id
        elif not any(person == people[run_id] for person, _ in logins):
            unsure[url] = run_id
    return out, unsure


RUN_FIELDS = ("owner", "unsure", "hidden")  # a PR's run: it opened it, may have opened it, or was the first with one we can't read


def _latest(run_id: str, listed: set) -> str:
    """The run its conversation went on in, if it was reopened."""
    for _ in range(20):
        if run_id in listed or not (runs_dir() / run_id / "meta.json").exists():
            break
        later = Run(run_id).meta().get("continued_by")
        if not later:
            break
        run_id = later
    return run_id


def _moved_on(known: dict, listed: set) -> dict:
    """The PRs whose conversation was reopened since: they go with it to its latest run."""
    out = {}
    for url, pr in known.items():
        new = {f: _latest(pr[f], listed) for f in RUN_FIELDS if pr.get(f)}
        if any(pr[f] != run_id for f, run_id in new.items()):
            out[url] = {**pr, **new}
    return out


def check(metas: list[dict], now: Optional[float] = None) -> None:
    """One pass: read what the runs did since the last one, then ask GitHub about the PRs that can still change."""
    now = time.time() if now is None else now
    _read_runs(metas)
    known = STORE.read()
    moved = _moved_on(known, {m["id"] for m in metas})
    known.update(moved)
    with _lock:
        urls = {u for _, links in _seen.values() for u in links}
    # Most links are PRs a task only read: when they were created settles that, and they are not asked about again.
    fresh = {}
    ask = [u for u in urls if u not in known or (known[u].get("hidden") and now - known[u]["checked"] >= UNREADABLE_EVERY)]
    when = created(sorted(ask))
    claims, unsure = _claims(when, known, metas)
    # One that may be a task's own is looked at again each time: a later PR can tell its person's login.
    when.update({u: (p["created"], p.get("author") or "") for u, p in known.items() if p.get("unsure") and unsure.get(u) != p["unsure"]})
    for url, (at, author) in when.items():
        fresh[url] = {"state": None, "created": at, "author": author, "owner": claims.get(url), "checked": 0 if at else now,
                      **({} if at else {"hidden": (known.get(url) or {}).get("hidden") or (_first(url) or ("",))[0]}), **({"unsure": unsure[url]} if url in unsure else {})}
    ask = [u for u, p in {**known, **fresh}.items() if _due(p, now)]
    for url, pr in fetch(sorted(ask)).items():
        before = fresh.get(url) or known[url]
        # One that was there and is not shown now keeps what was last known of it.
        before.pop("unsure", None)
        fresh[url] = {**before, **(pr if pr.get("state") else {}), "checked": now}
    merged = {u: p for u, p in fresh.items() if p["state"] == "MERGED" and p.get("owner")}
    if merged:
        prod = production()
        with ThreadPoolExecutor(AT_ONCE) as pool:
            for (url, pr), answer in zip(merged.items(), pool.map(lambda item: deployed(*item, prod), merged.items())):
                pr["deploy"] = answer

    def write(data: dict) -> None:
        data.update({**moved, **fresh})
        for url in [u for u, p in data.items() if u not in urls and now - p.get("checked", 0) > KEEP_DAYS * 86400]:
            del data[url]

    if fresh or moved:
        STORE.update(write)


def refresh() -> None:
    """Start a pass in the background if the last one is older than EVERY."""
    global _started, _running
    with _lock:
        if _running or time.time() - _started < EVERY:
            return
        _running, _started = True, time.time()

    def work() -> None:
        global _running
        try:
            from .tasks import worth_checking

            check(worth_checking())
        except Exception:  # noqa: BLE001 - the lists keep what the last pass found
            log.exception("outcomes: the pass failed")
        finally:
            with _lock:
                _running = False

    threading.Thread(target=work, daemon=True, name="task-outcomes").start()


def of_run(meta: dict, known: dict) -> dict:
    """{"prs": those this run opened, "checked": whether that is everything up to its last step, "hidden": it may have
    opened one that GitHub does not show us, "unsure": it may have opened one (see _claims)}. known: STORE.read()."""
    with _lock:
        sizes, links = _seen.get(meta["id"], (None, {}))
    mine = [{"url": u, **p} for u, p in known.items() if p.get("owner") == meta["id"]]
    prs = sorted((p for p in mine if p.get("state")), key=lambda p: p.get("created") or 0)
    # One GitHub will not show may be this task's own (another login, a private repo) if it was the first to have it.
    hidden, unsure = (any(p.get(f) == meta["id"] for p in known.values()) for f in ("hidden", "unsure"))
    return {"prs": prs, "hidden": hidden, "unsure": unsure, "checked": sizes == _sizes(meta) and len(prs) == len(mine) and all(u in known for u in links)}


def place(bucket: str, found: Optional[dict]) -> tuple[str, str]:
    """(group, words) for one task. group: you (it needs the person), progress (nothing to do yet) or close (finished)."""
    if bucket == "idle":  # an open agent whose question you closed: nothing to do, but not for "close all" to end
        return "progress", "Open, idle"
    if bucket in ("needs", "failed", "stopped"):
        return "you", {"needs": "Your answer", "failed": "Failed", "stopped": "Stopped early"}[bucket]
    if bucket in ("running", "waiting"):
        return "progress", {"running": "Working", "waiting": "Waiting on others"}[bucket]
    if found is None:
        return "progress", "Open, idle"  # nothing to tell from
    prs = found["prs"]
    is_open = [p for p in prs if p["state"] == "OPEN"]
    if is_open:
        if any(p.get("ci") in ("FAILURE", "ERROR") for p in is_open):
            return "you", "CI failing"
        if any(p.get("review") == "CHANGES_REQUESTED" for p in is_open):
            return "you", "Changes requested"
        if all(p.get("draft") for p in is_open):
            return "you", "Draft PR"
        if any(p.get("ci") in ("PENDING", "EXPECTED") for p in is_open):
            return "progress", "CI running"
        return "you", "Ready to merge" if all(p.get("review") == "APPROVED" for p in is_open) else "PR to review"
    if not found["checked"]:
        return "progress", "Checking its PRs"
    merged = [p for p in prs if p["state"] == "MERGED"]
    deploys = {p.get("deploy") for p in merged}
    if "waiting" in deploys:
        return "progress", "Merged, not live yet"
    if deploys - {"live", "none"}:
        return "progress", "Merged, deploy not confirmed"
    if found.get("unsure"):
        return "progress", "May have an open PR"
    if found.get("hidden"):
        return "progress", "Has a PR neo can't read"
    if merged:
        return "close", "Live" if "live" in deploys else "Merged"
    return "close", "PR closed" if prs else "Done"


def shown(prs: list[dict]) -> list[dict]:
    """What the page needs of each PR, newest first."""
    return [{"url": p["url"], "number": int(p["url"].rsplit("/", 1)[1]), "repo": p["url"].split("/")[4], "state": p["state"],
             "ci": p.get("ci"), "deploy": p.get("deploy") or ("none" if _never_deploys(p) else None),
             **({"draft": True} if p.get("draft") else {}), **({"review": p["review"]} if p.get("review") else {})} for p in reversed(prs)]
