"""Read-only copies of the team's repos for people whose neo has no GitHub login.

The service account keeps one bare mirror per repo in /srv/neo-code (made by
deploy/install-linux.sh: owned by neo, group neo-people, 2750), fetched every NEO_CODE_MIRROR_MINUTES
(10) with NEO_CODE_MIRROR_GH_TOKEN (a read-only token; NEO_SHARED_GH_TOKEN if unset). The token is
passed in the fetch's environment only: never on a command line (other accounts can list processes)
and never in the mirror's config (every account in neo-people can read it).

Each person's copy is made by neo-run, as them, at the start of a run (spec "code_mirror"): when their
account has no GitHub login of its own and none is lent to it, ~/code/<repo> is cloned from the mirror,
or fetched and fast-forwarded if it is a copy neo made and has nothing uncommitted. A folder they cloned
themselves is never touched. The copies have no GitHub remote, so they can be read, searched and
branched locally but never pushed.

NEO_CODE_MIRROR=0 turns it off. NEO_CODE_MIRROR_REPOS: owner/name, comma-separated.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

DEFAULT_REPOS = ("AnyTeamAI/anyteam-mobile", "AnyTeamAI/anyteam-deskie", "AnyTeamAI/anyteam-backie",
                 "AnyTeamAI/anyteam-design")
STAMP = "neo-synced.json"  # in each mirror, read by neo-run and the brief
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
FETCH_TIMEOUT = 900  # a first fetch of the largest repo (design, ~2.5 GB)

log = logging.getLogger(__name__)


def root() -> Path:
    """NEO_CODE_MIRROR_DIR is for tests: neo-run only reads /srv/neo-code."""
    return Path(os.environ.get("NEO_CODE_MIRROR_DIR") or "/srv/neo-code")


def enabled() -> bool:
    """On with per-person accounts, unless NEO_CODE_MIRROR=0; and only once the installer made the folder."""
    from . import accounts

    return accounts.enabled() and os.environ.get("NEO_CODE_MIRROR") != "0" and root().is_dir()


def repos() -> list[str]:
    raw = os.environ.get("NEO_CODE_MIRROR_REPOS")
    names = [r.strip() for r in raw.split(",")] if raw is not None else list(DEFAULT_REPOS)
    out, seen = [], set()
    for repo in names:
        name = repo.split("/", 1)[-1]
        if REPO_RE.match(repo) and ".." not in repo and name not in seen:  # one mirror per name: <name>.git
            out.append(repo)
            seen.add(name)
    return out


def minutes() -> int:
    try:
        return max(1, int(os.environ.get("NEO_CODE_MIRROR_MINUTES") or 10))
    except ValueError:
        return 10


def token() -> str:
    return os.environ.get("NEO_CODE_MIRROR_GH_TOKEN") or os.environ.get("NEO_SHARED_GH_TOKEN") or ""


def _env(tok: str) -> dict:
    """git's environment for a fetch: the token as an HTTP header, from the environment only."""
    header = base64.b64encode(f"x-access-token:{tok}".encode()).decode()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": "",
                "GIT_CONFIG_KEY_1": "http.https://github.com/.extraheader",
                "GIT_CONFIG_VALUE_1": f"AUTHORIZATION: basic {header}"})
    return env


def _git(path: Path, *args: str, env: Optional[dict] = None, timeout: int = 60) -> str:
    done = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=timeout,
                          env=env, umask=0o027)  # FETCH_HEAD etc. follow the umask, not --shared
    if done.returncode:
        raise RuntimeError(f"git {args[0]}: {(done.stderr or done.stdout).strip()[-300:]}")
    return done.stdout


def _ensure(path: Path, repo: str) -> None:
    """A bare repo that fetches branches and tags only (not GitHub's refs/pull/*), readable by the group,
    whose objects are never pruned: people's copies borrow them (git clone --shared)."""
    if (path / "HEAD").is_file():
        return
    path.mkdir(mode=0o750, exist_ok=True)  # the group comes from the root folder's setgid bit
    # 0640, never "group": group-writable hooks/ or config would let any person's account run code as neo
    _git(path, "init", "--quiet", "--bare", "--shared=0640")
    for key, value in (("remote.origin.url", f"https://github.com/{repo}.git"),
                       ("gc.pruneExpire", "never"), ("gc.reflogExpire", "never"),
                       ("gc.reflogExpireUnreachable", "never")):
        _git(path, "config", key, value)
    _git(path, "config", "remote.origin.fetch", "+refs/heads/*:refs/heads/*")
    _git(path, "config", "--add", "remote.origin.fetch", "+refs/tags/*:refs/tags/*")


def _clear_stale_locks(path: Path) -> None:
    """A fetch killed by a timeout or a restart leaves *.lock files that fail every later fetch.
    Only neo writes here, and one fetch at a time, so any lock older than a fetch can take is stale."""
    cutoff = time.time() - FETCH_TIMEOUT
    for lock in path.rglob("*.lock"):
        try:
            if lock.is_file() and lock.stat().st_mtime < cutoff:
                lock.unlink()
        except OSError:
            pass


def sync_one(repo: str, tok: str, base: Optional[Path] = None) -> dict:
    """Fetch one mirror and stamp it. Returns the stamp."""
    path = (base or root()) / (repo.split("/", 1)[1] + ".git")
    _ensure(path, repo)
    _clear_stale_locks(path)
    env = _env(tok)
    head = _git(path, "ls-remote", "--symref", "origin", "HEAD", env=env)
    match = re.search(r"^ref: refs/heads/(\S+)\s+HEAD", head, re.M)
    branch = match.group(1) if match else "main"
    _git(path, "fetch", "--quiet", "--prune", "origin", env=env, timeout=FETCH_TIMEOUT)
    _git(path, "symbolic-ref", "HEAD", f"refs/heads/{branch}")
    stamp = {"repo": repo, "branch": branch, "head": _git(path, "rev-parse", "HEAD").strip(),
             "synced_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    tmp = path / f".{STAMP}.tmp"
    tmp.write_text(json.dumps(stamp) + "\n")
    os.chmod(tmp, 0o640)
    tmp.replace(path / STAMP)
    return stamp


def sync_all() -> dict:
    """Every mirror once; a repo that fails keeps its last copy (and stamp) and is logged."""
    tok = token()
    if not tok:
        log.warning("code mirror: no NEO_CODE_MIRROR_GH_TOKEN or NEO_SHARED_GH_TOKEN; not syncing")
        return {}
    done = {}
    for repo in repos():
        try:
            done[repo] = sync_one(repo, tok)
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            log.warning("code mirror: %s did not sync: %s", repo, str(exc).replace(tok, "***"))
    return done


def stamps(base: Optional[Path] = None) -> dict:
    """repo -> when its mirror last synced (UTC, "YYYY-MM-DD HH:MM"), for the mirrors that have."""
    out = {}
    for repo in repos():
        try:
            when = json.loads(((base or root()) / (repo.split("/", 1)[1] + ".git") / STAMP).read_text())["synced_at"]
            out[repo] = datetime.fromisoformat(str(when)).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def brief() -> str:
    """The run's note about the copies, or "" when there are none. Names come from neo's settings,
    never from the mirror's files."""
    if not enabled():
        return ""
    have = stamps()
    if not have:
        return ""
    names = ", ".join(f"`~/code/{repo.split('/', 1)[1]}`" for repo in have)
    return ("- If this account has no GitHub login (its own or lent), neo keeps read-only copies of the team's "
            f"code for you: {names}, default branch, mirrored from GitHub at {min(have.values())} UTC or later. "
            "neo brings them up to date at the start of each run; a copy made for the first time appears a "
            "few minutes into the run, so if one is missing, look again shortly. Read, search, `git log`, "
            "`blame` and local branches work. Don't `git fetch` or `pull` in them (neo updates them, and may "
            "while you read). They have no GitHub remote, so nothing can be pushed and no PR opened from "
            "them. Say how current the code is when it matters.")


def github_brief() -> str:
    """The run's note on answering from the team's code through GitHub (the person's own login or one
    neo lends). The run checks for itself whether GitHub works, so this holds for every role; without it,
    brief() covers neo's read-only copies."""
    names = repos()
    if not names:
        return ""
    listed = ", ".join(f"`{repo}`" for repo in names)
    first = names[0]
    folder = first.split("/", 1)[1]
    return ("## Your team's code\n"
            "- Questions about the product (what it does, whether a feature or integration exists, how something "
            "works, what changed lately): answer from the code, not from memory or a guess. Say which repo you "
            "looked in and how recent it is, in plain words for the person asking.\n"
            "- Check GitHub first with `gh auth status`. If it works (their own login or one neo lends):\n"
            "  - A repo you need that isn't in `~/code` yet: clone it, e.g. "
            f"`gh repo clone {first} ~/code/{folder} -- --filter=blob:none` (fast: file contents download as "
            "they're read). Clone only what the question needs.\n"
            "  - A copy already there whose `origin` is GitHub: if `git -C ~/code/<name> status --porcelain` "
            "prints nothing, `git -C ~/code/<name> pull --ff-only` before reading. If it has changes, read it "
            "as it is and never discard them.\n"
            f"  - The team's repos: {listed}. Others the person names are fine too.\n"
            "- If GitHub doesn't work, use the read-only copies below if there are any; otherwise answer as well "
            "as you can, say the code wasn't checked, and that saying \"connect my github\" to neo gives better "
            "answers.")


async def scheduler() -> None:
    """Sync every NEO_CODE_MIRROR_MINUTES, for the life of the process."""
    while True:
        started = time.monotonic()
        try:
            done = await asyncio.to_thread(sync_all)
            log.info("code mirror: %d/%d repos synced", len(done), len(repos()))
        except Exception:  # noqa: BLE001 - try again next time
            log.exception("code mirror sync failed")
        await asyncio.sleep(max(60.0, minutes() * 60 - (time.monotonic() - started)))
