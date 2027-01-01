"""Parse @neo messages and render run progress for Slack. No Slack or I/O here.

Grammar (after the @neo mention is stripped):
    [live|headless:] [claude|codex] [cwd=<path>] <task>     start or continue a run
    stop | status | close | approve | deny         control the thread's run
    keys <key> [<key> ...]                        raw keys to a live agent (e.g. `keys 2 enter`)
    default [claude|codex]                        show or set the agent used when you name none
    watches                                       what your watches found
    pause [30m|2h|1d] | resume                    stop / restart the messages neo posts on its own
    settings | set my <field> [value]              your own settings (cos/people.py)
    set role <@user> <full|prs-only|read-only|blocked>    owner only
    watch add <name> every <minutes>: <what>      your own watch, findings to your DM
    watch remove <id>
    help
"""

from __future__ import annotations

import os
import re
from urllib.parse import quote
import time
from dataclasses import dataclass, field
from typing import Optional

from cos.autonomy import parse_apply
from cos.learn import parse_remember
from cos.pause import DURATION

ENGINES = ("claude", "codex")
CONTROL = ("stop", "status", "close", "approve", "deny", "help")
STEP_LINES = 8
SLACK_TEXT_MAX = 3800

HELP = (
    "*How to use me*\n"
    "`@neo <task>` run the default engine, with its steps in this thread. The owner's tasks start live (see below)\n"
    "`@neo claude <task>` / `@neo codex <task>` pick the engine\n"
    "`@neo live claude <task>` run it interactively in herdr; you can attach and take over. "
    "`@neo headless: <task>` runs it in the background instead\n"
    "`@neo cwd=~/path/to/repo <task>` choose the working folder\n"
    "`@neo default codex` / `@neo default claude` set the agent used when you name none\n"
    "`@neo watches` what your watches (Sentry, production errors, ...) found and haven't been handled\n"
    "`@neo pause` / `@neo pause 2h` stop the messages I post on my own (notifications, briefs, digests, "
    "watch findings, auto RCA) until `@neo resume`; replies to you still come through\n"
    "`@neo remember <rule>` your own rule (only your runs get it) / `@neo remember in <repo>: <rule>` a note "
    "for everyone working in that repo / `@neo remember for team: <rule>` (owner) everyone's runs; `@neo memory` show yours\n"
    "`@neo settings` your settings; `@neo set my style bullets, short` / `set my repos backie, deskie` / "
    "`set my channels eng` / `set my engine codex` / `set my model <id>` change one (no value clears it)\n"
    "The owner can say any of these about someone else's neo, or everyone's: \"turn on auto-accept for Kim\", "
    "\"everyone's digest at 19:00\", \"make Kim read-only\", \"show Kim's neo settings\"\n"
    "`@neo login claude` / `@neo login codex` sign your own workspace in to your own account (I DM you the link); "
    "`@neo logins` which ones you're signed in to; `@neo logout claude`\n"
    "`@neo set my brief 08:30` / `set my digest 19:00` your own morning brief and evening digest by DM "
    "(your Slack time zone; `off` stops one). The brief needs your own Claude login\n"
    "`@neo watch add <name> every 60: <what to check>` your own watch, findings to your DM; "
    "`@neo watch remove <id>`\n"
    "`@neo apply 1 3` / `@neo apply all` in the nightly autonomy review thread: save the proposals you pick\n"
    "In a thread: reply `@neo <message>` to continue, `@neo stop` to interrupt, "
    "`@neo status`, and for live runs `@neo approve` / `@neo deny` / `@neo keys ...` / `@neo close`.\n"
    "*On the go*: when any agent on the machine (yours included) needs approval, asks you something, "
    "or finishes a long task, I post it with links to the dashboard and the Claude app. Answer with "
    "`@neo <message>` in that thread and I bring the agent's reply back there."
)


@dataclass
class Request:
    command: str  # "run" or one of CONTROL or "keys"
    prompt: str = ""
    engine: Optional[str] = None
    live: bool = False
    headless: bool = False  # asked for by name: the owner's tasks are live by default
    cwd: Optional[str] = None
    keys: list[str] = field(default_factory=list)
    repo: Optional[str] = None  # for "remember in <repo>: ..." (learn.TEAM_REPO for "remember for team: ...")
    field: Optional[str] = None  # for "set <field> <value>" and "watch add/remove"
    target: Optional[str] = None  # for "set role <@user> <role>": that user's id


def parse(text: str) -> Request:
    words = text.strip().split()
    if not words:
        return Request("help")
    head = words[0].lower()
    if len(words) == 1 and head in CONTROL:
        return Request(head)
    if head == "keys":
        return Request("keys", keys=words[1:])
    if head == "default" and (len(words) == 1 or (len(words) == 2 and words[1].lower() in ENGINES)):
        return Request("default", engine=words[1].lower() if len(words) == 2 else None)
    if head == "watches" and len(words) == 1:
        return Request("watches")
    if head == "memory" and len(words) == 1:
        return Request("memory")
    if head == "settings" and len(words) == 1:
        return Request("settings")
    tools = {"claude": "claude", "codex": "codex", "gh": "gh", "github": "gh", "gcloud": "gcloud", "gcp": "gcloud",
             "doppler": "doppler", "sentry": "sentry", "slack": "slack"}
    if head in ("login", "logout") and len(words) <= 2 and (len(words) == 1 or words[1].lower() in tools):
        return Request(head, engine=tools[words[1].lower()] if len(words) == 2 else "claude")
    if head == "logins" and len(words) == 1:
        return Request("logins")
    setting = _parse_set(text)
    if setting:
        return setting
    watch = _parse_watch(text)
    if watch:
        return watch
    if head == "resume" and len(words) == 1:
        return Request("resume")
    if head == "pause" and len(words) == 1:
        return Request("pause")
    # `pause 2h`; anything else after `pause` is a task ("pause the deploy").
    if head == "pause" and 2 <= len(words) <= 3 and DURATION.match("".join(words[1:]).lower()):
        return Request("pause", prompt="".join(words[1:]).lower())  # `pause 2h`, `pause 2 hours`
    if parse_apply(text) is not None:  # `apply 1 3` in an autonomy review thread
        return Request("apply", prompt=text.strip())
    remembered = parse_remember(text)
    if remembered:
        return Request("remember", prompt=remembered[0], repo=remembered[1])

    live = headless = engine = cwd = None
    rest = list(words)
    while rest:
        token = rest[0]
        low = token.lower()
        if low == "live" and live is None:
            live = True
        elif headless is None and (low == "headless:" or low == "headless" and len(rest) > 1 and (
                rest[1].lower() in ENGINES or rest[1].lower().startswith("cwd="))):  # "headless chrome fails" is a task
            headless = True
        elif low in ENGINES and engine is None:
            engine = low
        elif low.startswith("cwd=") and cwd is None:
            cwd = os.path.expanduser(token[4:])
        else:
            break
        rest.pop(0)
    # Keep the task's original spacing and line breaks: cut the option words off the front.
    prompt = text.strip()
    for token in words[: len(words) - len(rest)]:
        prompt = prompt[len(token):].lstrip()
    return Request("run", prompt=prompt, engine=engine, live=bool(live), headless=bool(headless), cwd=cwd)


_SET_RE = re.compile(r"^\s*set\s+my\s+(?P<field>name|style|repos|channels|engine|model|brief|digest)\b(?P<value>.*)$", re.I | re.S)
_ROLE_RE = re.compile(r"^\s*set\s+role\s+<@(?P<user>[UW][A-Z0-9]+)(?:\|[^>]*)?>\s+(?P<role>\S+)\s*$", re.I)
_WATCH_ADD_RE = re.compile(r"^\s*watch\s+add\s+(?P<name>.+?)\s+every\s+(?P<every>\d+)\s*(?:m|min|mins|minutes)?\s*:\s*(?P<what>\S.*)$",
                           re.I | re.S)
_WATCH_REMOVE_RE = re.compile(r"^\s*watch\s+(?:remove|delete)\s+(?P<id>[a-z0-9-]+)\s*$", re.I)


def _parse_set(text: str) -> Optional[Request]:
    """`set my style <text>` (empty clears it) and `set role <@U..> <role>`. "my" keeps a task like
    "set style rules for the repo" or "set up the staging DB" a task."""
    m = _ROLE_RE.match(text)
    if m:
        return Request("set", field="role", target=m.group("user"), prompt=m.group("role").lower())
    m = _SET_RE.match(text)
    if not m or (m.group("value") and not m.group("value")[0].isspace()):
        return None
    if m.group("field").lower() in ("engine", "model", "brief", "digest") and len(m.group("value").split()) > 1:
        return None  # "set my model to opus and rerun" is a task
    return Request("set", field=m.group("field").lower(), prompt=m.group("value").strip())


def _parse_watch(text: str) -> Optional[Request]:
    m = _WATCH_ADD_RE.match(text)
    if m:
        return Request("watch", field="add", target=m.group("name").strip(), prompt=m.group("what").strip(),
                       keys=[m.group("every")])
    m = _WATCH_REMOVE_RE.match(text)
    if m:
        return Request("watch", field="remove", target=m.group("id").lower())
    return None


# ------------------------------------------------------------------ progress


def _one_line(text: str, limit: int = 90) -> str:
    text = re.sub(r"\s+", " ", text or "").strip().replace("`", "'")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def tool_label(name: str) -> str:
    """mcp__claude_ai_Sentry__get_sentry_resource -> Sentry · get_sentry_resource"""
    if name.startswith("mcp__"):
        parts = name[5:].split("__", 1)
        server = parts[0].removeprefix("claude_ai_").replace("_", " ")
        return f"{server} · {parts[1]}" if len(parts) == 2 else server
    return name


def _elapsed(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


class Progress:
    """Accumulates timeline events for one turn and renders a compact Slack message."""

    def __init__(self, engine: str, runtime: str, mode: str, run_id: str, dashboard_url: Optional[str] = None):
        self.engine, self.runtime, self.mode, self.run_id = engine, runtime, mode, run_id
        self.dashboard_url = dashboard_url
        self.started = time.monotonic()
        self.steps: list[str] = []
        self.step_count = 0
        self.latest = ""
        self.state = "working"
        self.cost: Optional[float] = None
        self.final = ""
        self.errors: list[str] = []

    def add(self, event: dict) -> None:
        kind, data = event["kind"], event.get("data") or {}
        if kind == "tool_call":
            self.step_count += 1
            self.steps.append(f"`{_one_line(tool_label(event['title']), 40)}` {_one_line(event['body'])}")
        elif kind == "tool_result" and data.get("is_error") and self.steps:
            self.steps[-1] += "  :x:"
        elif kind == "text":
            self.latest = event["body"]
            self.final = event["body"]
        elif kind == "result":
            if event.get("body"):
                self.final = event["body"]
            if data.get("cost_usd"):
                self.cost = data["cost_usd"]  # the conversation's running total, not this result's share (cos/costs.py)
        elif kind == "error":
            self.errors.append(f"{event['title']}: {_one_line(event.get('body', ''), 300)}")
        elif kind == "status":
            self.state = data.get("status", self.state)

    def summary(self, finished: str) -> str:
        """The one line left in the thread once a run has ended without a clean answer."""
        icon = {"failed": ":x:", "cancelled": ":no_entry_sign:", "blocked": ":raised_hand:"}.get(finished, ":white_check_mark:")
        line = f"{icon} `{finished}` · {_elapsed(time.monotonic() - self.started)}"
        if self.dashboard_url:
            line += f" · <{self.dashboard_url.rstrip('/')}/#{self.run_id}|trace>"
        return line

    def render(self, finished: Optional[str] = None) -> str:
        icon = {"done": ":white_check_mark:", "failed": ":x:", "cancelled": ":no_entry_sign:", "blocked": ":raised_hand:"}
        state = finished or self.state
        head = (
            f"{icon.get(state, ':hourglass_flowing_sand:')} *{self.engine}* · {self.runtime}"
            f"{'' if self.runtime == 'herdr' else ' · ' + self.mode} · `{state}` · "
            f"{_elapsed(time.monotonic() - self.started)} · {self.step_count} step{'s' if self.step_count != 1 else ''}"
        )
        if self.cost:
            head += f" · ${self.cost:.2f}"
        lines = [head]
        hidden = len(self.steps) - STEP_LINES
        if hidden > 0:
            lines.append(f"_…{hidden} earlier step{'s' if hidden != 1 else ''}_")
        lines += [f"• {s}" for s in self.steps[-STEP_LINES:]]
        if self.latest and not finished:
            lines.append(f"_latest:_ {_one_line(self.latest, 200)}")
        lines += [f":warning: {e}" for e in self.errors[-3:]]
        if self.dashboard_url:
            lines.append(f"<{self.dashboard_url.rstrip('/')}/#{self.run_id}|full trace>  ·  run `{self.run_id}`")
        else:
            lines.append(f"run `{self.run_id}`")
        return clip("\n".join(lines))


def clip(text: str, limit: int = SLACK_TEXT_MAX) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 20] + "\n…(truncated)"


def code_block(text: str, limit: int = 2800) -> str:
    text = (text or "").replace("```", "'''")
    if len(text) > limit:
        text = "…" + text[-limit:]
    return f"```{text}```"


_LOCAL_LINK = re.compile(r"\[([^\]]+)\]\((/[^)\s]+)\)")


_PAGE_PATH = r"(?:~/|\.{1,2}/|/)?(?:[\w.@+=,-]+/)*([\w.@+=,-]+\.neo\.html)"
# In order: a code block, a Markdown link, code, a web address (all kept unless they are just a page's path), a bare path.
_PAGE = re.compile(rf"```[\s\S]*?(?:```|$)|\[([^\]\n]{{0,300}})\]\(([^()\s]{{0,1000}})\)|`([^`\n]{{1,1000}})`|\w+://\S+"
                   rf"|(?<![\w/.:@~+=,-]){_PAGE_PATH}(?![\w/]|\.\w)")
_ONLY_PAGE = re.compile(_PAGE_PATH)


def page_links(text: str, dashboard_url: Optional[str], run_id: str) -> str:
    """Where an answer names a page the agent made (cos/media.py), a link that opens it on the dashboard."""
    if not dashboard_url or ".neo.html" not in text:
        return text

    def link(m: re.Match) -> str:
        label, target, code, bare = m.groups()
        alone = _ONLY_PAGE.fullmatch(target or code or "")
        name = bare or (alone and alone.group(1))
        if not name:
            return m.group(0)
        label = label or name.removesuffix(".neo.html").replace("-", " ")
        return f"[{label}]({dashboard_url.rstrip('/')}/#/run/{run_id}/page/{quote(name, safe='')})"

    return _PAGE.sub(link, text)


def slack_markdown(text: str) -> str:
    """Agent Markdown, made readable in Slack: local file links (useless off the machine neo runs on)
    become `path:line` in code format."""
    from cos.config import workdir

    root = os.path.join(os.path.abspath(workdir()), "")
    home = os.path.join(os.path.expanduser("~"), "")

    def local(match: re.Match) -> str:
        label, path = match.group(1), match.group(2)
        # Relative to the agents' working directory, else to the home folder.
        short = path[len(root):] if path.startswith(root) else "~/" + path[len(home):] if path.startswith(home) else path
        return f"{label} (`{short}`)" if label.strip("` ") not in short else f"`{short}`"

    return _LOCAL_LINK.sub(local, text)
