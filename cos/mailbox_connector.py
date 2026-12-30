"""Optional mailbox integration for the reviewed Neo source revision."""

import asyncio
import json
import subprocess

from . import broker, people

PINNED_REVISION = "494d1b8ffc55209b5317d3e46bb194c862c31aef"


def check_version(source):
    """Refuse activation unless the checkout is the reviewed source."""
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=source,
            text=True, stderr=subprocess.DEVNULL, timeout=5,
        ).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("cannot verify Neo revision") from exc
    if revision != PINNED_REVISION:
        raise RuntimeError("Neo revision does not match the reviewed revision")


async def principal_for(peer, bindings, may_use):
    """Resolve a server-authenticated peer using local bindings and Neo's access check."""
    principal = bindings.get(peer)
    if not people.valid_user(principal) or people.role(principal) == "blocked":
        return None
    if not await may_use(principal):
        return None
    return principal


async def handle(item, bindings, may_use):
    """Process a pickup obtained directly from the authenticated mailbox client."""
    refused = {"status": "refused", "text": "Invalid or unauthorized mailbox request."}
    if not isinstance(item, dict) or not isinstance(item.get("peer"), str) or not isinstance(item.get("id"), str):
        return refused
    principal = await principal_for(item["peer"], bindings, may_use)
    if not principal:
        return refused
    try:
        data = json.loads(item.get("body", ""))
    except (TypeError, ValueError):
        return refused
    if not isinstance(data, dict) or set(data) - {"question", "tried", "to"}:
        return refused
    if not all(isinstance(data.get(key, ""), str) for key in ("question", "tried", "to")):
        return refused
    root = "mailbox:" + json.dumps([item["peer"], item["id"]], separators=(",", ":"))
    return await asyncio.to_thread(broker.ask_external, principal, root, data.get("question", ""),
                                   data.get("tried", ""), data.get("to") or None)
