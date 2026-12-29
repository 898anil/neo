#!/usr/bin/python3 -I
"""Claude Code hook on neo's accounts: tells a run when something of its account was stopped, and why.

neo_guard.py writes the notices to /var/lib/neo-notices/<account>. Each session hears each one once: after its next
tool call, or with the next message when it is picked up again. A session's first call only looks back 10 minutes.
"""
import json
import os
import pwd
import re
import sys
import time
from pathlib import Path

NOTICES = Path("/var/lib/neo-notices")
FIRST_LOOK = 600
KILLED = re.compile(r"exit code 1(37|43)|\bKilled\b|\bTerminated\b", re.IGNORECASE)


def unseen(path: Path, since: float) -> list:
    out = []
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            row = json.loads(line)
            if row["at"] > since:
                out.append(row)
        except (ValueError, KeyError, TypeError):
            continue
    return out


def look(event: dict, notices: Path, seen_dir: Path, now: float, sleep=time.sleep) -> str:
    """What to tell this session now ("" for nothing)."""
    session = re.sub(r"[^A-Za-z0-9-]", "", str(event.get("session_id") or ""))[:80]
    if not session:
        return ""
    mark = seen_dir / session
    try:
        since = float(mark.read_text())
    except (OSError, ValueError):
        since = now - FIRST_LOOK
    result = json.dumps([event.get("tool_response"), event.get("error")]) if event.get("tool_name") == "Bash" else ""
    rows = unseen(notices, since)
    for _ in range(6 if KILLED.search(result) else 0):  # the kernel's kills are written down a moment later
        if rows:
            break
        sleep(0.5)
        rows = unseen(notices, since)
    seen_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    mark.write_text(repr(max([since] + [row["at"] for row in rows])))
    parts = [str(row.get("text", "")) for row in rows[-5:]]
    if not parts:
        return ""
    return ("[neo guard] " + "\n".join(parts) + "\nThis may be from another run on the same account: check whether it was "
            "yours. If it was, treat its output as incomplete, change the method instead of repeating the command, and "
            "say what happened in your reply.")


def main() -> None:
    account = pwd.getpwuid(os.getuid())
    if not account.pw_name.startswith("neo-"):
        return
    event = json.load(sys.stdin)
    text = look(event, NOTICES / account.pw_name, Path(account.pw_dir) / ".cache/neo-guard", time.time())
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event.get("hook_event_name"), "additionalContext": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - never get in the way of a run
        print(f"neo-notice-hook: {exc!r}", file=sys.stderr)
