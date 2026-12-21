"""Settle follow-up loops from GitHub alone, before (and far more often than) the model's check.

The model's check (loops.start_check) looks at 60 loops a pass and says "deployed" only with deploy
evidence, so loops that can never show such evidence sat at "merged" and asked for action for days:
a docs PR, or a PR in a repo whose merge is the deploy. These rules need no model:

- Every linked PR closed without merging: the loop is closed.
- Merged and docs only, or in a repo that never deploys (NEO_NO_DEPLOY_REPOS): done.
- Merged in a repo whose merge applies it (NEO_ON_MERGE_REPOS, e.g. a GitOps repo): your own PR is done;
  an alert's fix is in prod (from its merge time) when it touched a prod path, and otherwise left alone.
- Merged elsewhere while the loop still says "Fix PR open": moved to merged, at the real merge time.
- An alert loop that only has its RCA and has not fired for ALERT_QUIET_HOURS: closed. A new firing opens
  a new loop, so it comes back if it was not really over.

Only the owner's loops (their gh login reads the PRs). Repo settings are names, comma separated.
"""
from __future__ import annotations

import calendar
import json
import logging
import os
import re
import subprocess
import time
from dataclasses import dataclass
from typing import Callable, Optional

from . import loops
from .loops import STAGES

log = logging.getLogger(__name__)

ALERT_QUIET_HOURS = 48
MERGED = STAGES.index("merged")
PR_URL = re.compile(r"^https://github\.com/([^/]+)/([^/]+)/pull/(\d+)")
DOCS = re.compile(r"(^|/)docs?/|\.(md|mdx|rst|txt)$|(^|/)(README|CHANGELOG|LICENSE)[^/]*$", re.I)
PROD_PATH = re.compile(r"(^|/)envs/prod/|(^|/)selections/prod/")
BATCH = 40  # PRs per GraphQL query


@dataclass(frozen=True)
class PR:
    state: str  # OPEN, CLOSED or MERGED
    merged_at: Optional[float]
    files: tuple = ()


def _repos(name: str) -> set:
    return {r.strip().lower() for r in os.environ.get(name, "").split(",") if r.strip()}


def _repo(url: str) -> str:
    m = PR_URL.match(url)
    return m.group(2).lower() if m else ""


def plan(loop: dict, prs: dict, fired_at: Optional[float], now: float) -> Optional[dict]:
    """What GitHub alone says about one loop: {stage, at, close, note, evidence}, or None to leave it."""
    if loop.get("status") != "open" or loop.get("owner") or loop.get("regressed"):
        return None
    stage, kind = loop["stage"], loop.get("kind")
    if STAGES.index(stage) > MERGED:
        return None
    urls = [u for u in (loop.get("links") or {}).get("prs") or [] if PR_URL.match(u)]
    known = {u: prs[u] for u in urls if u in prs}
    if urls and len(known) < len(urls):
        return None  # a PR we could not read: say nothing rather than guess
    if known:
        if all(p.state == "CLOSED" for p in known.values()):
            return {"stage": stage, "at": None, "close": True, "note": "PR closed without merging",
                    "evidence": "GitHub: " + ", ".join(f"{u} closed, not merged" for u in known)}
        merged = sorted(((p.merged_at, u, p) for u, p in known.items() if p.state == "MERGED"), key=lambda x: x[0])
        if not merged or any(p.state == "OPEN" for p in known.values()):
            return None
        at, url, pr = merged[-1]
        when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(at))
        repo = _repo(url)
        if repo in _repos("NEO_NO_DEPLOY_REPOS") or (pr.files and all(DOCS.search(f) for f in pr.files)):
            return {"stage": "merged", "at": at, "close": True, "note": "Merged; nothing to deploy",
                    "evidence": f"GitHub: {url} merged {when}; " + ("docs only" if pr.files and all(DOCS.search(f) for f in pr.files)
                                                                     else f"{repo} does not deploy")}
        if repo in _repos("NEO_ON_MERGE_REPOS"):
            if kind == "alert" and not any(PROD_PATH.search(f) for f in pr.files):
                return None  # applied, but not to prod: the alert's fix is not there yet
            return {"stage": "deployed", "at": at, "close": kind != "alert", "note": "Applied on merge",
                    "evidence": f"GitHub: {url} merged {when}; {repo} applies a change when it merges"}
        if STAGES.index(stage) < MERGED:
            return {"stage": "merged", "at": at, "close": False, "note": "Merged",
                    "evidence": f"GitHub: {url} merged {when}"}
        return None
    if kind == "alert" and stage == "rca" and fired_at and now - fired_at >= ALERT_QUIET_HOURS * 3600:
        return {"stage": stage, "at": None, "close": True,
                "note": f"Quiet {int((now - fired_at) // 3600)}h since its last firing; it reopens if it fires again",
                "evidence": f"No firing of this alert since {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(fired_at))}"}
    return None


def last_fired(rows: list) -> dict:
    """Each alert loop's newest firing: a firing opens a loop, so the newest loop of the same alert, open or not."""
    from .home import _title_shape

    def shape(title) -> str:  # "(1)" is how many alerts the notification grouped, not which firing
        return _title_shape(re.sub(r"\s*\(\d+\)\s*$", "", str(title or "")))

    newest: dict = {}
    for l in rows:
        if l.get("kind") == "alert":
            newest[shape(l.get("title"))] = max(newest.get(shape(l.get("title")), 0), l.get("created_at") or 0)
    return {l["id"]: newest[shape(l.get("title"))] for l in rows if l.get("kind") == "alert"}


def fetch(urls: list) -> dict:
    """The state, merge time and changed files of each PR, many per GitHub query; unreadable ones are left out."""
    out: dict = {}
    for i in range(0, len(urls), BATCH):
        chunk = [(u, PR_URL.match(u)) for u in urls[i:i + BATCH]]
        parts = [f'p{n}: repository(owner: {json.dumps(m.group(1))}, name: {json.dumps(m.group(2))}) '
                 f'{{ pullRequest(number: {int(m.group(3))}) {{ state mergedAt files(first: 100) {{ nodes {{ path }} }} }} }}'
                 for n, (_, m) in enumerate(chunk)]
        try:
            done = subprocess.run(["gh", "api", "graphql", "-f", "query={ " + " ".join(parts) + " }"],
                                  capture_output=True, text=True, timeout=60)
            data = (json.loads(done.stdout or "{}").get("data") or {})
        except (OSError, subprocess.SubprocessError, ValueError):
            log.warning("loop reconcile: GitHub query failed")
            continue
        for n, (url, _) in enumerate(chunk):
            p = ((data.get(f"p{n}") or {}).get("pullRequest")) or None
            if not p or p.get("state") not in ("OPEN", "CLOSED", "MERGED"):
                continue
            merged = p.get("mergedAt")
            out[url] = PR(p["state"], calendar.timegm(time.strptime(merged, "%Y-%m-%dT%H:%M:%SZ")) if merged else None,
                          tuple(f["path"] for f in ((p.get("files") or {}).get("nodes") or [])))
    return out


def run(now: Optional[float] = None, fetch: Callable[[list], dict] = fetch) -> list:
    """Settle what GitHub can settle; returns [{id, stage, close, note}] for the loops changed."""
    now = time.time() if now is None else now
    rows = list(loops.STORE.read().values())
    todo = [l for l in rows if l.get("status") == "open" and not l.get("owner") and not l.get("pr_open")
            and STAGES.index(l["stage"]) <= MERGED]
    urls = sorted({u for l in todo for u in (l.get("links") or {}).get("prs") or [] if PR_URL.match(u)})
    prs = fetch(urls) if urls else {}
    fired = last_fired(rows)
    plans = {l["id"]: p for l in todo if (p := plan(l, prs, fired.get(l["id"]), now))}
    if not plans:
        return []

    def write(data: dict) -> list:
        done = []
        for lid, p in plans.items():
            l = data.get(lid)
            if not l or l.get("status") != "open":
                continue
            if p["stage"] != l["stage"]:
                l.update(stage=p["stage"], stage_at=p["at"] or now)
            if p["close"]:
                l["status"] = "closed"
            l.setdefault("history", []).append({"at": now, "stage": l["stage"], "note": p["note"][:300],
                                                "evidence": p["evidence"][:500], "by": "github"})
            l["history"] = l["history"][-50:]
            l["updated_at"] = now
            done.append({"id": lid, "stage": l["stage"], "close": p["close"], "note": p["note"]})
        return done
    done = loops.STORE.update(write)
    log.info("loop reconcile: %d settled from GitHub (%d closed)", len(done), sum(1 for d in done if d["close"]))
    return done
