"""Pictures, videos and pages of a run, for the dashboard: files attached in Slack, and files the agent made.

Nothing here serves a path a browser names. A run's page lists what the run itself mentions (refs()), and gets each
one by a key from that list. A file is shown only when it really is a picture or a video (its first bytes, not its
name), lies in the home of the account the run worked in, and is in no hidden folder. neo can't read another account's
files, so neo-run looks and reads as that account (deploy/linux/neo-run, media()), with the same rules as look() here.

A page is an HTML file the agent made to explain something (prompts/pages.md). Only a name ending in .neo.html counts, so
a repository's own HTML never shows, and the browser runs it cut off from the dashboard (PAGE_POLICY).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import stat
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

from .runner import Run, cos_home

log = logging.getLogger("cos.media")

MAX_BYTES = 300 * 1024 * 1024  # one file
MAX_PAGE_BYTES = 8 * 1024 * 1024
MAX_SLACK_BYTES = 100 * 1024 * 1024
MAX_REFS = 300  # the newest mentions looked at
MAX_SHOWN = 80
KEEP_BYTES = 2 * 1024 * 1024 * 1024  # copies kept in COS_HOME/media, the oldest go first
LIST_SECONDS = 4  # looking costs a process in the account; a page asks again as the run goes on
READ_SECONDS = 90
LOOK_BYTES = 4 * 1024 * 1024  # neo-run's answer about MAX_REFS files is far smaller
COPIES = threading.BoundedSemaphore(3)  # a page can ask for every video at once
SAID = ("prompt", "text")  # what a person or the agent wrote, as opposed to what a tool printed

PAGE = ".neo.html"
PAGE_TYPE = "text/html; charset=utf-8"
# Its own scripts and styles run, in an origin of its own: no cookies, no neo API, no requests. Links open in a new tab.
# This alone doesn't stop a page sending itself to another site, its text in the address. In the dashboard's frame,
# FRAME_POLICY on the dashboard does; opened on its own, a page gets no scripts (PAGE_ALONE_POLICY).
PAGE_POLICY = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
               "media-src data: blob:; font-src data:; form-action 'none'; base-uri 'none'; frame-ancestors 'self'; "
               "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox")
PAGE_ALONE_POLICY = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'; base-uri 'none'; sandbox"
FRAME_POLICY = "frame-src 'self'"

_EXT = r"(?:png|jpe?g|gif|webp|avif|mp4|m4v|mov|webm|neo\.html)"
# Not a web address's path (nothing before it may be ":" or "/"), and no spaces: a name with one can't be told from prose.
_PATH_RE = re.compile(rf"(?<![\w/.:@~+=,-])((?:~/|\.{{1,2}}/|/)?[\w.@+-]+(?:/[\w.@+=,-]+)*\.{_EXT})(?![\w/]|\.\w)", re.I)
_ATTACHED_RE = re.compile(r"(?:- ([^\n`]{1,130}): )?`?neo-slack file (F[A-Z0-9]{6,})")
_POSTED_RE = re.compile(r"slack\.com/files/\w+/(F[A-Z0-9]{6,})/([\w.%-]+)")
_CD_RE = re.compile(r"(?:^|&&|;|\n)\s*cd\s+([~/.\w@+-][^\s;&|]*)")
_VIDEO = (".mp4", ".m4v", ".mov", ".webm")
_ANY = re.compile(rf"\.{_EXT}|neo-slack file ", re.I)  # a quick look before the finer ones
_IS_MEDIA = re.compile(r"\.(?:png|jpe?g|gif|webp|avif|mp4|m4v|mov|webm)$", re.I)  # a page is never taken from Slack

_lock = threading.Lock()
_scan_lock = threading.Lock()
_lists: dict[str, tuple[float, list[dict]]] = {}
_known: dict[tuple[str, str], dict] = {}
_fetching: dict[str, threading.Lock] = {}


def sniff(head: bytes) -> Optional[str]:
    """The type of a picture or video from its first bytes, or None. Never SVG: it can carry scripts."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"\x1aE\xdf\xa3"):
        return "video/webm"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"avif", b"avis"):
            return "image/avif"
        if brand in (b"heic", b"heix", b"mif1", b"msf1", b"hevc"):
            return None  # browsers can't draw it
        return "video/quicktime" if brand == b"qt  " else "video/mp4"
    return None


def is_page(path: str, head: bytes, size: int) -> bool:
    return path.endswith(PAGE) and size <= MAX_PAGE_BYTES and head.lstrip(b"\xef\xbb\xbf \t\r\n")[:14].lower() == b"<!doctype html"


def look(path: str, home: Path, extra: tuple = ()) -> Optional[tuple[int, dict]]:
    """(open fd, {path, size, mtime, type}) of a picture, video or page that may be shown, or None. extra: folders outside
    home that count too (the run's own). The caller closes the fd."""
    real = os.path.realpath(os.path.join(home, path[2:]) if path.startswith("~/") else path)
    for root in (home, *extra):
        root = os.path.realpath(root)
        if real.startswith(root + os.sep):
            inside = os.path.relpath(real, root).split(os.sep)
            break
    else:
        return None
    if inside[:2] == [".cache", "tmp"]:  # an account's own temporary folder (neo-run sets TMPDIR to it)
        inside = inside[2:]
    if any(part.startswith(".") for part in inside):
        return None
    try:
        fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        head = os.pread(fd, 32, 0) if stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_BYTES else b""
        kind = sniff(head) or ("text/html" if is_page(real, head, info.st_size) else None)
    except OSError:
        kind = None
    if not kind:
        os.close(fd)
        return None
    return fd, {"path": real, "size": info.st_size, "mtime": int(info.st_mtime), "type": kind}


# ---------------------------------------------------------------- what a run mentions


class Mentions:
    """The pictures and videos a run mentions, fed its events as they come. rows(), oldest first: {slack, name, said, refs}
    or {tries, name, said, refs}. said: a person or the agent named it, or a command worked on it; otherwise a tool only
    printed its name."""

    def __init__(self, prompt: str, cwd: str):
        self.found: dict[str, dict] = {}
        self.cwd = self.here = cwd
        self._scan(prompt or "", True)

    def feed(self, events: list[dict]) -> None:
        for event in events:
            kind, body = event.get("kind"), str(event.get("body") or "")
            if kind == "tool_call":
                for folder in _CD_RE.findall(body):
                    folder = folder.strip("'\"")
                    self.here = folder if folder.startswith(("/", "~/")) else os.path.normpath(os.path.join(self.here, folder))
            if kind in (*SAID, "tool_call", "tool_result"):
                self._scan(body, kind != "tool_result")
        while len(self.found) > 4 * MAX_REFS:
            self.found.pop(next(iter(self.found)))

    def _slack(self, file_id: str, name: str) -> None:
        if name and not _IS_MEDIA.search(name):
            return
        row = self.found.setdefault(file_id, {"slack": file_id, "name": name, "said": True, "refs": [file_id]})
        if name:
            row["name"] = name
            if name not in row["refs"]:
                row["refs"].append(name)

    def _scan(self, text: str, said: bool) -> None:
        if not _ANY.search(text):
            return
        for name, file_id in _ATTACHED_RE.findall(text):
            self._slack(file_id, name.strip())
        for file_id, name in _POSTED_RE.findall(text):
            self._slack(file_id, name)
        for match in _PATH_RE.finditer(text):
            ref = match.group(1)
            if ref.startswith(("/", "~/")):
                tries = [ref]
            else:
                tries = list(dict.fromkeys(os.path.normpath(os.path.join(base, ref)) for base in (self.here, self.cwd)))
            row = self.found.pop(tries[0], None) or {"tries": tries, "name": os.path.basename(ref), "said": False, "refs": []}
            row["said"] = row["said"] or said
            if ref not in row["refs"]:
                row["refs"].append(ref)
            self.found[tries[0]] = row  # its latest mention decides its place

    def rows(self) -> list[dict]:
        attached = {r["name"] for r in self.found.values() if "slack" in r}
        rows = [r for r in self.found.values() if r["name"] and ("slack" in r or r["name"] not in attached)]  # not its saved copy too
        return [{**r, "refs": list(r["refs"])} for r in rows[-MAX_REFS:]]


# run id -> what was read of it so far: a long run is read once, then only what is new.
_scans: dict[str, dict] = {}


def _mentions(meta: dict, run: Run) -> list[dict]:
    from . import fleet

    with _scan_lock:
        path = Path(meta.get("transcript_path") or "")
        live = meta.get("runtime") == "herdr" and bool(meta.get("transcript_path")) and path.exists()
        state = _scans.get(run.id)
        if live:
            events = fleet.transcript_events(meta.get("engine") or "claude", path)
            size = len(events)
        else:
            path = run.dir / "events.jsonl"
            size = path.stat().st_size if path.exists() else 0
        if state is None or state["live"] != live or size < state["at"] or state["prompt"] != meta.get("prompt"):
            if len(_scans) > 100:
                _scans.clear()
            state = _scans[run.id] = {"live": live, "at": 0, "prompt": meta.get("prompt"), "seen": Mentions(meta.get("prompt") or "", meta.get("cwd") or "")}
        if live:
            state["seen"].feed(events[state["at"]:])
            state["at"] = size
        elif size > state["at"]:
            with path.open("rb") as fh:
                fh.seek(state["at"])
                for line in fh:
                    if not line.endswith(b"\n"):
                        break  # still being written
                    state["at"] += len(line)
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict):
                        state["seen"].feed([event])
        return state["seen"].rows()


def _started(meta: dict) -> float:
    from .fleet import _iso_ts

    return _iso_ts(meta.get("created_at")) or 0


def listing(run: Run) -> list[dict]:
    """[{key, name, type, size, mtime, refs}] for a run's page, newest mention last. The caller checked whose run it is."""
    with _lock:
        held = _lists.get(run.id)
        if held and time.monotonic() - held[0] < LIST_SECONDS:
            return held[1]
    meta = run.meta()
    wanted = _mentions(meta, run)
    files = [r for r in wanted if "tries" in r]
    seen = _stat(meta, [t for r in files for t in r["tries"]]) if files else {}
    started = _started(meta)
    rows: dict[str, dict] = {}
    for r in wanted:
        if "slack" in r:
            kind = "video" if r["name"].lower().endswith(_VIDEO) else "image"
            row = {"key": r["slack"], "slack": r["slack"], "name": r["name"], "type": kind, "size": None, "mtime": None, "refs": r["refs"]}
        else:
            info = next((seen[t] for t in r["tries"] if t in seen), None)
            if not info or not r["said"] and info["mtime"] < started:
                continue  # gone, not ours to show, or a listing of files that were there before
            key = hashlib.sha256(f"{meta.get('account')}|{info['path']}|{info['mtime']}|{info['size']}".encode()).hexdigest()[:20]
            row = {"key": key, "path": info["path"], "name": r["name"], "type": "page" if info["type"] == "text/html" else info["type"].split("/")[0], "size": info["size"],
                   "mtime": info["mtime"], "refs": r["refs"]}
            if key in rows:
                row["refs"] = list(dict.fromkeys(rows.pop(key)["refs"] + row["refs"]))
        rows[row["key"]] = row
    shown = list(rows.values())[-MAX_SHOWN:]
    with _lock:
        if len(_lists) > 200:
            _lists.clear()
        if len(_known) > 5000:
            _known.clear()
        _lists[run.id] = (time.monotonic(), shown)
        _known.update({(run.id, r["key"]): r for r in shown})
    return shown


def public(row: dict) -> dict:
    return {k: row[k] for k in ("key", "name", "type", "size", "mtime", "refs")}


# ---------------------------------------------------------------- reading


def stop(proc: subprocess.Popen) -> None:
    """neo-run runs under sudo, as another user, where neo's signal may be refused: closing its pipes ends it too."""
    try:
        proc.terminate()
    except PermissionError:
        pass


def _ask(meta: dict, request: dict, out, timeout: float, limit: int) -> bool:
    """neo-run's media mode in the run's account, its answer written to the file `out`. Never more than limit bytes:
    what runs there is the account's, and this is neo's disk."""
    from . import accounts

    spec = json.dumps({"argv": ["media"], "cwd": meta.get("cwd") or "", "media": request}).encode()
    read_fd, write_fd = os.pipe()
    try:
        proc = subprocess.Popen(accounts.command(meta["account"], read_fd), cwd="/", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, pass_fds=(read_fd,), start_new_session=True,
                                env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"})
    except BaseException:
        os.close(write_fd)
        raise
    finally:
        os.close(read_fd)
    late = threading.Timer(timeout, stop, (proc,))
    late.daemon = True
    late.start()
    try:
        try:
            with os.fdopen(write_fd, "wb") as fh:
                fh.write(spec)
        except OSError:
            pass  # it stopped before reading: its exit code says so
        while chunk := proc.stdout.read(1 << 20):
            limit -= len(chunk)
            if limit < 0:
                stop(proc)
                return False
            out.write(chunk)
        return proc.wait(timeout=10) == 0
    except subprocess.TimeoutExpired:
        stop(proc)
        return False
    finally:
        late.cancel()
        proc.stdout.close()  # one that is still writing stops here
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            log.warning("neo-run did not stop after sending files of run %s", meta.get("id"))


def _roots(meta: dict) -> tuple[Path, tuple]:
    """Without accounts, neo's own home and the run's folder."""
    return Path.home(), tuple(filter(None, (meta.get("cwd"),)))


def _stat(meta: dict, paths: list[str]) -> dict[str, dict]:
    paths = list(dict.fromkeys(paths))
    if meta.get("account"):
        with tempfile.TemporaryFile() as out:
            try:
                if not _ask(meta, {"look": paths}, out, 20, LOOK_BYTES):
                    return {}
                out.seek(0)
                rows = json.loads(out.read() or b"{}")
            except (OSError, ValueError) as exc:
                log.warning("could not look for the files of run %s: %s", meta.get("id"), exc)
                return {}
        return rows if isinstance(rows, dict) else {}
    found = {}
    home, extra = _roots(meta)
    for path in paths:
        seen = look(path, home, extra)
        if seen:
            os.close(seen[0])
            found[path] = seen[1]
    return found


def _copy(meta: dict, row: dict, target: Path) -> bool:
    """The file's bytes into target; False when it is gone or changed since it was listed."""
    with target.open("wb") as out:
        if row.get("slack"):
            from . import slackread

            slackread.file(meta.get("slack_channel"), row["slack"], limit=MAX_SLACK_BYTES, out=out)
        elif meta.get("account"):
            if not _ask(meta, {"read": row["path"], "size": row["size"], "mtime": row["mtime"]}, out, READ_SECONDS, row["size"]):
                return False
        else:
            seen = look(row["path"], *_roots(meta))
            if not seen:
                return False
            if (seen[1]["size"], seen[1]["mtime"]) != (row["size"], row["mtime"]):
                os.close(seen[0])
                return False
            with os.fdopen(seen[0], "rb") as src:
                left = row["size"]
                while left > 0 and (chunk := src.read(min(left, 1 << 20))):
                    out.write(chunk)
                    left -= len(chunk)
    return row.get("size") is None or target.stat().st_size == row["size"]


def fetch(run: Run, key: str) -> Optional[tuple]:
    """(neo's copy, open, its type, its name) of one listed file, or None. The caller closes it."""
    row = _known.get((run.id, key)) or next((r for r in listing(run) if r["key"] == key), None)
    if not row:
        return None
    root = cos_home() / "media"
    root.mkdir(mode=0o700, exist_ok=True)
    held = root / hashlib.sha256(f"{run.id if row.get('slack') else ''}|{key}".encode()).hexdigest()
    with _lock:
        busy = _fetching.setdefault(held.name, threading.Lock())
    with busy:  # a player asks for several ranges at once: one copy
        if not held.exists():
            part = held.with_suffix(".part")
            try:
                with COPIES:
                    copied = _copy(run.meta(), row, part)
                if not copied:
                    with _lock:  # it changed: the next listing has its new key
                        _lists.pop(run.id, None)
                        _known.pop((run.id, key), None)
                    return None
                os.replace(part, held)
            finally:
                part.unlink(missing_ok=True)
            _sweep(root, held)
        fh = held.open("rb")  # open before the lock goes: a sweep may delete it, but not from under a reader
    kind = PAGE_TYPE if row["type"] == "page" else sniff(fh.read(32))
    if not kind:
        fh.close()
        return None
    return fh, kind, row["name"]


def _sweep(root: Path, keep: Path) -> None:
    rows = []
    for path in root.iterdir():
        try:
            info = path.stat()
        except OSError:
            continue
        if path.suffix == ".part":
            if time.time() - info.st_mtime > 600:
                path.unlink(missing_ok=True)  # neo stopped while copying it
            continue
        rows.append((info.st_mtime, info.st_size, path))
    total = sum(size for _, size, _ in rows)
    for _, size, path in sorted(rows, key=lambda r: r[0]):
        if total <= KEEP_BYTES:
            return
        if path != keep:
            path.unlink(missing_ok=True)
            total -= size


def byte_range(header: Optional[str], size: int) -> Optional[tuple[int, int]]:
    """(first, last) of a "bytes=a-b" request; None for the whole file. ValueError when it can't be met."""
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", (header or "").strip())
    if not match or match.groups() == ("", ""):
        return None
    first, last = match.groups()
    if not first:
        start, end = max(0, size - int(last)), size - 1
    else:
        start, end = int(first), min(int(last), size - 1) if last else size - 1
    if start > end or start >= size:
        raise ValueError("range")
    return start, end
