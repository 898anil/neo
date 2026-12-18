"""The owner's control over other people's neos: "turn on auto-accept for Bryant", "set everyone's digest to 19:00".

The same requests about neo that people make for themselves (intent.py), with `who` naming whose neo. Only the
owner may (app.handle_intent checks the Slack id of whoever wrote the message; an agent's run can't get here).
Never anyone's sign-ins, memory or dashboard: those are theirs. Each change is told to the person it is for.
"""

from __future__ import annotations

import re
from typing import Optional

from . import accounts, broker, learn, people, watches

CHANGES = ("brief_time", "digest_time", "setting", "sharing", "auto_accept", "remember", "watch_add", "watch_remove", "settings")
THEIRS = ("connect", "disconnect", "connections", "memory", "dashboard", "watches")  # nobody else's to do or see
EVERYONE = {"everyone", "everybody", "all", "all neos", "every neo", "others", "other neos", "team", "the team"}
MAX_POLICY = 1500  # what broker.set_policy keeps
_MENTION = re.compile(r"<@([UW][A-Z0-9]+)(?:\|[^>]*)?>")


def display(user: str) -> str:
    """A name for a message that pings nobody: from their account, not one they chose."""
    if people.is_owner(user):
        return people.name(None)
    slug = str(accounts.everyone().get(user) or "").removeprefix("neo-")
    return slug.capitalize() or f"<@{user}>"


def resolve(who: list[str]) -> tuple[list[str], list[str]]:
    """(Slack ids, names that are nobody's or more than one person's). "everyone" is everyone but the owner."""
    known = accounts.everyone()
    owner = people.owner_id()
    found, unknown = [], []
    for said in who:
        name = re.sub(r"['’]s?$", "", str(said).strip().lower()).removeprefix("@").strip()
        mention = _MENTION.search(str(said).upper())
        if name in EVERYONE:
            match = [u for u in known if u != owner]
        elif mention or people.valid_user(str(said).strip()):
            match = [mention.group(1) if mention else str(said).strip()]
        elif name in ("me", "my", "mine") or (people.valid_user(owner) and name == people.name(None).lower().split()[0]):
            match = [owner]
        else:
            match = [u for u, account in known.items() if name in (str(account).lower(), str(account).lower().removeprefix("neo-"))]
            match = match or [u for u in known if name and name in (people.load(u).get("name", "").lower(),
                                                                    *people.load(u).get("name", "").lower().split()[:1])]
        if len(match) == 1 or (match and name in EVERYONE):
            found += [u for u in match if u not in found]
        else:
            unknown.append(str(said).strip())
    return found, unknown


def apply(owner: str, target: str, found: dict, source: str = "") -> tuple[str, Optional[dict]]:
    """Make one change to target's neo. (what it is now, what undo() needs or None). Raises ValueError or
    PermissionError, having changed nothing."""
    if not people.valid_user(owner) or owner != people.owner_id():
        raise PermissionError("only the owner can change someone else's neo")
    kind = found["intent"]
    role = kind == "setting" and found["field"] == "role"
    if target not in accounts.everyone() and not role:
        raise ValueError("has no neo yet")
    if kind in ("brief_time", "digest_time", "setting"):
        field = found["field"] if kind == "setting" else kind.split("_")[0]
        value = str((found.get("value") if kind == "setting" else found.get("time")) or "").strip()
        before = people.role(target) if role else people.load(target).get(field, "")
        after = people.save(target, owner, **{field: value}).get(field, "")
        shown = ", ".join(after) if isinstance(after, list) else after
        return f"{field}: {people.slack_safe(shown) if shown else '(cleared)'}", {"op": "set", "for": target, "field": field, "prev": before}
    if kind == "auto_accept":
        before = broker.auto_accepts(target)
        on = broker.set_auto_accept(target, found["on"])
        return ("auto-accept is on: it goes ahead with other neos' requests without asking first" if on
                else "auto-accept is off: it asks first when a request needs a yes"), {"op": "auto_accept", "for": target, "prev": before}
    if kind == "sharing":  # added to what they have, so one new rule never drops the limits already there
        before = (broker.STATE.read().get("policies") or {}).get(target, "")
        text = f"{broker.policy(target)} Newest rule, which wins over what comes before it: {' '.join(found['value'].split())}"
        if len(text) > MAX_POLICY:
            raise ValueError("their sharing policy would get too long; nothing was changed")
        broker.set_policy(target, text)
        return f"added to what it may share and do for others: {people.slack_safe(found['value'])}", {"op": "policy", "for": target, "prev": before}
    if kind == "remember":
        if not learn.add(found["what"], "rule", None, source, target):
            raise ValueError("already had that rule")
        return f"new rule for its runs: {people.slack_safe(found['what'])}", None
    if kind == "watch_add":
        every = min(watches.EVERY, key=lambda e: abs(e - int(found["every"])))
        watch = watches.save({"name": found["name"].strip()[:60], "instructions": found["what"].strip(), "every": every,
                              "hours": "work", "owner": target})
        return f"new watch `{watch['id']}`, every {watch['every']} min: {people.slack_safe(found['what'])}", {"op": "watch_delete", "for": target, "id": watch["id"]}
    if kind == "watch_remove":
        name = found["name"].strip().lower()
        mine = watches.owned_by(target)
        match = [w for w in mine if name in (w["id"], w["name"].lower())] or [w for w in mine if name in w["name"].lower()]
        if len(match) != 1:
            raise ValueError("which watch? Theirs: " + (", ".join(f"`{w['id']}`" for w in mine) or "none"))
        watches.delete(match[0]["id"])
        return f"watch removed: {people.slack_safe(match[0]['name'])}", {"op": "watch_removed", "for": target, "watch": match[0]}
    raise ValueError("can't be changed for someone else")


def undo(owner: str, item: dict) -> None:
    if not people.valid_user(owner) or owner != people.owner_id():
        raise PermissionError("only the owner can change someone else's neo")
    target, op = item["for"], item["op"]
    if op == "set":
        people.save(target, owner, **{item["field"]: item["prev"]})
    elif op == "auto_accept":
        broker.set_auto_accept(target, item["prev"])
    elif op == "policy":
        broker.set_policy(target, item["prev"])
    elif op == "watch_delete":
        watches.delete(item["id"])
    elif op == "watch_removed":
        watches.restore(item["watch"])


def describe(user: str) -> str:
    """Someone's settings, for the owner."""
    data = people.load(user)
    rows = [f"*{display(user)}'s neo* (role: {people.role(user)})",
            f"• auto-accept requests from other neos: {'on' if broker.auto_accepts(user) else 'off'}"]
    for field in ("name", "cos_name", "style", "repos", "channels", "engine", "model", "brief", "digest"):
        value = data.get(field)
        if value:
            rows.append(f"• {field}: {people.slack_safe(', '.join(value) if isinstance(value, list) else value)}")
    rows.append(f"• shares by this policy: {people.slack_safe(broker.policy(user))}")
    return "\n".join(rows)
