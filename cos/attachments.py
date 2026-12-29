"""Files a person adds to a message on the dashboard (pasted, dropped or picked): POST /api/uploads.

Each goes into its own new folder under ~/neo-files of the account the message is for, never into a repo, and the page
puts its path in the message. In an account neo-run writes it, as that account: neo cannot write there.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import threading
import time
from typing import Optional

from . import accounts, media
from .runner import cos_home

MAX_BYTES = 100 * 1024 * 1024
SECONDS = 600  # a phone on a slow line
FOLDER = "neo-files"


def clean_name(name: str) -> str:
    """A plain file name: the path in the message must survive a shell and Markdown."""
    name = os.path.basename(str(name or "").replace("\\", "/"))
    stem, dot, ext = re.sub(r"[^\w.-]+", "-", name).strip("-.").rpartition(".")
    return f"{stem[:80]}{dot}{ext[:12]}".strip("-.") or "file"


def save(account: Optional[str], name: str, src, size: int) -> str:
    """Reads exactly size bytes from src and returns the saved file's path. ValueError when it was cut short."""
    if not 0 < size <= MAX_BYTES:
        raise ValueError("bad size")
    where = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}/{clean_name(name)}"
    if account:
        return _send(account, where, src, size)
    path = cos_home() / FOLDER / where
    path.parent.mkdir(parents=True, mode=0o700)
    left = size
    try:
        with open(path, "xb") as out:
            while left and (chunk := src.read(min(left, 1 << 20))):
                out.write(chunk)
                left -= len(chunk)
        if left:
            raise ValueError("the upload was cut short")
    except BaseException:
        path.unlink(missing_ok=True)
        path.parent.rmdir()
        raise
    return str(path)


def _send(account: str, where: str, src, size: int) -> str:
    read_fd, write_fd = os.pipe()
    try:
        with os.fdopen(write_fd, "wb") as fh:
            fh.write(json.dumps({"argv": ["media"], "media": {"save": where, "size": size}}).encode())  # fits the pipe's buffer
        proc = subprocess.Popen(accounts.command(account, read_fd), cwd="/", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, pass_fds=(read_fd,), start_new_session=True,
                                env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"})
    finally:
        os.close(read_fd)
    late = threading.Timer(SECONDS, media.stop, (proc,))
    late.daemon = True
    late.start()
    left, until = size, time.monotonic() + SECONDS
    try:
        try:
            while left and time.monotonic() < until and (chunk := src.read(min(left, 1 << 20))):
                proc.stdin.write(chunk)
                left -= len(chunk)
        except BrokenPipeError:
            raise RuntimeError("the file could not be saved in your account") from None
        finally:
            try:
                proc.stdin.close()  # neo-run drops a file that ends early
            except BrokenPipeError:
                pass
        answer = proc.stdout.read(4096)
        code = proc.wait(timeout=30)
    finally:
        late.cancel()
        proc.stdout.close()
        if proc.poll() is None:
            media.stop(proc)
    if left:
        raise ValueError("the upload was cut short")
    path = answer.decode("utf-8", "replace").strip()
    if code or not path.endswith("/" + where):
        raise RuntimeError("the file could not be saved in your account")
    return path


def account_for(cwd: str) -> Optional[str]:
    """Whose account a new task or a terminal in this folder runs in, as place_task decides it. ValueError: someone else's."""
    if not accounts.enabled():
        return None
    cwd = os.path.normpath(os.path.expanduser(cwd or "/"))
    mine = accounts.owner_account()
    for account in {mine, *accounts.everyone().values()}:
        root = accounts.home(account)
        if cwd == root or cwd.startswith(root + "/"):
            if account != mine:
                raise ValueError(f"{cwd} is in someone else's account")
            return account
    return None
