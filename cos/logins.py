"""Signing a person's own account in to Claude and Codex from Slack (`@neo login claude`).

The CLI's own sign-in runs in their account through neo-run, with nothing of the owner's lent, so the
login it saves is theirs (~/.claude, ~/.codex in their home) and their runs use it from then on:
  claude  `claude auth login` prints a link and waits for the code the browser shows; neo DMs the
          link and passes the code they reply with to the CLI's stdin.
  codex   `codex login --device-auth` prints a link and a one-time code; it finishes by itself once
          they enter the code in the browser.
  gh      `gh auth login --web` does the same for GitHub (and sets git up to use it over https).
  gcloud  `gcloud auth login --no-launch-browser` works like claude: a link, then the code pasted back
          (kubectl for GKE uses it through gke-gcloud-auth-plugin).
  doppler `doppler login` works like codex: a link and an auth code to enter there.
A sign-in that nobody finishes is stopped after WAIT_SECONDS.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import pty
import termios
import html
from urllib.parse import urlparse, parse_qs
from pathlib import Path
from typing import Optional

from . import accounts

TOOLS = ("claude", "codex", "gh", "gcloud", "doppler")
PASTE = ("claude", "gcloud")  # the browser shows a code they reply with; the others finish by themselves
WAIT_SECONDS = 15 * 60
ARGV = {
    ("claude", "login"): ["claude", "auth", "login"],
    ("claude", "logout"): ["claude", "auth", "logout"],
    ("claude", "status"): ["claude", "auth", "status"],
    ("claude", "mcp_slack"): ["claude", "mcp", "get", "claude.ai Slack"],
    ("claude", "mcp_plugin_slack"): ["claude", "mcp", "get", "plugin:slack:slack"],
    ("claude", "mcp_sentry"): ["claude", "mcp", "get", "claude.ai Sentry"],
    ("codex", "login"): ["codex", "login", "--device-auth"],
    ("codex", "logout"): ["codex", "logout"],
    ("codex", "status"): ["codex", "login", "status"],
    # workflow: without it git refuses any change under .github/workflows (CI fixes, release changes).
    ("gh", "login"): ["gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web",
                      "--scopes", "workflow"],
    ("gh", "logout"): ["gh", "auth", "logout", "--hostname", "github.com"],
    ("gh", "status"): ["gh", "auth", "status", "--hostname", "github.com"],
    ("gcloud", "login"): ["gcloud", "auth", "login", "--no-launch-browser", "--update-adc"],
    ("gcloud", "logout"): ["gcloud", "auth", "revoke", "--all", "--quiet"],
    ("gcloud", "status"): ["gcloud", "auth", "list", "--filter=status:ACTIVE", "--format=value(account)"],
    ("doppler", "login"): ["doppler", "login", "--yes", "--no-check-version"],
    ("doppler", "logout"): ["doppler", "logout", "--yes", "--no-check-version"],
    ("doppler", "status"): ["doppler", "me", "--no-check-version"],
    ("doppler", "token"): ["doppler", "configure", "get", "token", "--plain", "--no-check-version"],
}
SLACK_MCP_LOGIN = ["claude", "mcp", "login", "plugin:slack:slack", "--no-browser"]
DEVICE_CODE = {  # the one-time code a device sign-in shows, per tool
    "codex": re.compile(r"\b([A-Z0-9]{4}-[A-Z0-9]{4,6})\b"),
    "gh": re.compile(r"\b([A-Z0-9]{4}-[A-Z0-9]{4,6})\b"),
    "doppler": re.compile(r"auth code is:\s*([a-z]+(?:_[a-z]+){2,})"),
}
_URL = re.compile(r"https://[^\s<>\"']+")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_OSC = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def start(account: str, argv: list[str], stdin=subprocess.PIPE, terminal: bool = False) -> subprocess.Popen:
    """The CLI in this account, nothing lent, stdout piped (stderr joins it); stdin piped unless given."""
    # whose account it is decides whose tokens it gets: a person's own, never the owner's (accounts.user_of)
    meta = {"cwd": accounts.cwd_for(account, None), "lend": False, "slack_user": accounts.user_of(account)}
    spec = json.dumps(accounts.spec(meta, argv, {}, {})).encode()
    read_fd, write_fd = os.pipe()
    master = slave = None
    if terminal:
        master, slave = pty.openpty()
        attrs = termios.tcgetattr(slave)
        attrs[3] &= ~(termios.ECHO | termios.ECHONL)
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
    try:
        proc = subprocess.Popen(accounts.command(account, read_fd), cwd="/", stdin=slave if terminal else stdin,
                                stdout=slave if terminal else subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
                                pass_fds=(read_fd,), env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"})
    except BaseException:
        os.close(write_fd)
        if master is not None:
            os.close(master)
        raise
    finally:
        os.close(read_fd)
        if slave is not None:
            os.close(slave)
    if terminal:
        proc.stdout = os.fdopen(os.dup(master), "rb", buffering=0)
        proc.stdin = os.fdopen(master, "wb", buffering=0)
    with os.fdopen(write_fd, "wb") as fh:  # small: fits the pipe's buffer
        fh.write(spec)
    return proc


class Login:
    """One sign-in in progress. Reads the CLI's output on a thread; link() waits for what to show."""

    def __init__(self, user: str, tool: str, proc: subprocess.Popen) -> None:
        self.user, self.tool, self.proc = user, tool, proc
        self.started = time.monotonic()
        self._out: list[str] = []
        self._changed = threading.Condition()
        threading.Thread(target=self._read, daemon=True, name=f"login-{tool}").start()

    def _read(self) -> None:
        try:
            for line in iter(self.proc.stdout.readline, b""):
                with self._changed:
                    self._out.append(_ANSI.sub("", _OSC.sub("", line.decode(errors="replace"))))
                    self._changed.notify_all()
        except OSError:  # a PTY closes with EIO when its last slave exits
            pass
        self.proc.wait()
        for pipe in (self.proc.stdout, self.proc.stdin):
            try:
                pipe.close()
            except OSError:
                pass
        with self._changed:
            self._changed.notify_all()

    def output(self) -> str:
        with self._changed:
            return "".join(self._out)

    def _wait_for(self, test, timeout: float) -> bool:
        end = time.monotonic() + timeout
        with self._changed:
            while not test("".join(self._out)):
                left = end - time.monotonic()
                if left <= 0 or self.proc.poll() is not None:
                    return test("".join(self._out))
                self._changed.wait(min(left, 1.0))
            return True

    def link(self, timeout: float = 60) -> tuple[str, Optional[str]]:
        """(sign-in link, codex's one-time code or None). Raises RuntimeError when the CLI shows none."""
        device = DEVICE_CODE.get(self.tool)
        if device:
            found = self._wait_for(lambda text: _URL.search(text) and device.search(text), timeout)
        else:
            found = self._wait_for(lambda text: _URL.search(text), timeout)
        text = self.output()
        if not found:
            self.stop()
            raise RuntimeError(_tail(text) or "the sign-in didn't start")
        code = device.search(text) if device else None
        return _URL.search(text).group(0), (code.group(1) if code else None)

    def answer(self, code: str, timeout: float = 90) -> tuple[bool, str]:
        """Pass the browser's code to `claude auth login`. (signed in, what to tell them)."""
        before = len(self.output())
        try:
            self.proc.stdin.write(code.strip().encode() + b"\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):  # ValueError: closed after the CLI ended
            return False, "That sign-in had already ended. Start again with `@neo login claude`."
        rejected = lambda text: "invalid" in text[before:].lower()  # noqa: E731
        self._wait_for(lambda text: rejected(text) or self.proc.poll() is not None, timeout)
        if self.proc.poll() == 0:
            self._wait_for(lambda text: self.proc.stdout.closed, 5)
            return True, ""
        if rejected(self.output()):
            return False, "That code didn't work. Copy the whole code from the browser and reply with it again."
        if self.proc.poll() is None:
            return False, "Still waiting for Claude to confirm; reply with the code again if nothing happens."
        return False, _tail(self.output()[before:]) or "the sign-in failed"

    def wait(self, timeout: float = WAIT_SECONDS) -> bool:
        """For codex: True once they finished in the browser and the CLI saved the login."""
        try:
            ok = self.proc.wait(timeout=timeout) == 0
            self._wait_for(lambda text: self.proc.stdout.closed, 5)
            return ok
        except subprocess.TimeoutExpired:
            self.stop()
            return False

    def expired(self) -> bool:
        return time.monotonic() - self.started > WAIT_SECONDS

    def stop(self) -> None:
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, 15)  # sudo passes it to neo-run, which stops the CLI
            except (ProcessLookupError, PermissionError):
                pass


def code_from(text: str) -> str:
    """The sign-in code in someone's reply: without the @neo mention, Slack markup, backticks or other words.
    Claude's looks like "<code>#<state>"; Google's is one long token."""
    text = re.sub(r"<[^>]*>", " ", text or "")  # <@U123>, <https://...|...>
    words = [w.strip("`*_~'\".,;:()[]") for w in text.split()]
    words = [w for w in words if re.fullmatch(r"[A-Za-z0-9_\-#/.+=]{8,}", w)]
    if not words:
        return ""
    return next((w for w in words if "#" in w), max(words, key=len))


def begin(user: str, account: str, tool: str) -> Login:
    if tool not in TOOLS:
        raise ValueError(f"I can sign you in to {' or '.join(TOOLS)}")
    return Login(user, tool, start(account, ARGV[(tool, "login")]))


def install_slack_plugin(account: str) -> None:
    code, _ = run_argv(account, ["claude", "plugin", "install", "slack", "--scope", "user", "--json"], timeout=120)
    if code:
        raise RuntimeError("Could not install the Slack MCP plugin in your workspace")


def begin_slack_mcp(user: str, account: str) -> Login:
    return Login(user, "slack-mcp", start(account, SLACK_MCP_LOGIN, terminal=True))


def logout_slack_mcp(account: str) -> None:
    code, output = run_argv(account, ["claude", "mcp", "logout", "plugin:slack:slack"], timeout=30)
    if code and "No MCP server named" not in output and "not found" not in output.lower():
        raise RuntimeError("Could not disconnect Slack MCP")


def slack_redirect_from(text: str) -> str:
    match = re.search(r"https?://[^\s<>|]+", html.unescape(text or ""))
    if not match:
        return ""
    candidate = match.group(0).rstrip('`.,')
    try:
        url = urlparse(candidate)
        query = parse_qs(url.query)
        if url.scheme != "http" or url.hostname not in ("localhost", "127.0.0.1") or url.port != 3118:
            return ""
        if url.username or url.password or url.fragment or not query.get("code") or not query.get("state"):
            return ""
    except ValueError:
        return ""
    return candidate


def slack_mcp_status(account: str) -> str:
    try:
        code, output = run(account, "claude", "mcp_plugin_slack", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if re.search(r"Status:.*\bConnected\b", output, re.I):
        return "connected"
    if re.search(r"No MCP server named|not found", output, re.I):
        return "missing"
    if re.search(r"needs authentication|failed to connect|disconnected", output, re.I):
        return "unavailable"
    return "unknown"


def run(account: str, tool: str, action: str, timeout: float = 60) -> tuple[int, str]:
    """A quick logout/status command in the account: (exit code, output)."""
    return run_argv(account, ARGV[(tool, action)], timeout)


def run_argv(account: str, argv: list[str], timeout: float = 60) -> tuple[int, str]:
    """A command neo built (never one a person typed) in the account, nothing lent: (exit code, output)."""
    proc = start(account, argv, stdin=subprocess.DEVNULL)
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, 15)
        try:
            out, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, 9)
            out, _ = proc.communicate()
    return proc.returncode, _ANSI.sub("", out.decode(errors="replace"))


def connector_status(account: str, connector: str) -> str:
    """Check a Claude connector in this account; distinguish missing from an inconclusive check."""
    if connector not in ("slack", "sentry"):
        raise ValueError("unsupported connector")
    try:
        code, output = run(account, "claude", "mcp_" + connector, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if re.search(r"Status:.*\bConnected\b", output, re.I):
        return "connected"
    current = ("missing" if "No MCP server named" in output else
               "unavailable" if re.search(r"Status:.*(?:Needs authentication|Failed to connect|Disconnected)", output, re.I)
               else "unknown")
    return current


def doppler_token(account: str) -> str:
    """Obtain the account's CLI token without writing it to logs or disk."""
    try:
        code, output = run(account, "doppler", "token", timeout=15)
    except (OSError, subprocess.SubprocessError):
        return ""
    lines = [line.strip() for line in output.splitlines() if line.strip() and not line.startswith("neo-run:")]
    return lines[0] if code == 0 and len(lines) == 1 and re.fullmatch(r"[A-Za-z0-9_.-]+", lines[0]) else ""


def lacks_claude_login(account: str) -> Optional[bool]:
    """Ask neo-run whether it has stored Claude credentials, as its launcher does.

    An expired personal credential still takes precedence over the lent one, even
    when `claude auth status` says logged out. Unknown launcher output fails closed.
    """
    try:
        _, out = run(account, "claude", "status", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"^neo-run: .*; logins claude=(own|none)\b", out, re.M)
    return (match.group(1) == "none") if match else None


def signed_in(account: str, tool: str) -> Optional[bool]:
    """Whether the account has its own login for this tool; None when that can't be told."""
    return status(account, tool)[0]


_GH_ACCOUNT = re.compile(r"Logged in to \S+ account (\S+)")
_CODEX_EMAIL = re.compile(r"^neo-run: codex account (\S+@\S+)\s*$", re.M)  # neo-run reads it from the id token


def status(account: str, tool: str) -> tuple[Optional[bool], str]:
    """(own login: True, False or None when that can't be told; who it is signed in as, or "").
    Who is an email for Claude, Codex and Google Cloud, a username for GitHub; Doppler doesn't say."""
    try:
        code, out = run(account, tool, "status")
    except (OSError, subprocess.SubprocessError):
        return None, ""
    lines = [l.strip() for l in out.splitlines() if l.strip() and not l.startswith("neo-run:")]
    if tool == "gcloud":
        if code != 0:
            return None, ""
        who = next((l for l in lines if "@" in l), "")
        return bool(who), who
    if tool == "doppler":
        return code == 0 and "error" not in out.lower(), ""
    if tool == "claude":
        match = re.search(r"\{.*\}", out, re.S)
        try:
            data = json.loads(match.group(0)) if match else None
        except json.JSONDecodeError:
            data = None
        if not isinstance(data, dict):
            return None, ""
        own = bool(data.get("loggedIn"))
        return own, str(data.get("email") or "") if own else ""
    if "not logged in" in out.lower() or "not logged into" in out.lower():
        return False, ""
    if not (code == 0 and "logged in" in out.lower()):
        return None, ""
    found = (_GH_ACCOUNT if tool == "gh" else _CODEX_EMAIL if tool == "codex" else None)
    match = found.search(out) if found else None
    return True, match.group(1) if match else ""


def _tail(text: str) -> str:
    lines = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith("neo-run:")]
    return " ".join(lines[-3:])[:300]


def stop_orphans() -> int:
    """Sign-ins a previous neo process started and lost track of (neo restarted while one waited): stop them,
    so an old link's code can't be pasted into a new sign-in's thread. Each one's sudo (still ours by real
    uid) gets the signal, which neo-run passes on, as Login.stop does."""
    logins = {tuple(argv) for (_, action), argv in ARGV.items() if action == "login"} | {tuple(SLACK_MCP_LOGIN)}
    stopped = 0
    for pid in [p for p in os.listdir("/proc") if p.isdigit()] if os.path.isdir("/proc") else []:
        try:
            argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        words = tuple(os.path.basename(a.decode(errors="replace")) if i == 0 else a.decode(errors="replace")
                      for i, a in enumerate(argv) if a)
        if words not in logins:
            continue
        sudo = _sudo_above(int(pid))
        if sudo:
            try:
                os.killpg(os.getpgid(sudo), 15)
                stopped += 1
            except (ProcessLookupError, PermissionError):
                pass
    return stopped


def _sudo_above(pid: int):
    """The sudo neo started this process under (walking up its parents), if neo owns it."""
    for _ in range(4):
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            ppid = int(stat.rsplit(")", 1)[1].split()[1])
            status = Path(f"/proc/{ppid}/status").read_text()
            comm = Path(f"/proc/{ppid}/comm").read_text().strip()
        except (OSError, ValueError, IndexError):
            return None
        real_uid = int(next(l.split()[1] for l in status.splitlines() if l.startswith("Uid:")))
        if comm == "sudo" and real_uid == os.getuid():
            return ppid
        pid = ppid
    return None
