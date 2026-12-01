"""Opt-in routing of selected people's Slack requests to the owner's Codex."""

import json
import os

from . import accounts, people


def selected(user: str | None, role: str) -> bool:
    users = {value.strip() for value in os.environ.get("NEO_OWNER_FORWARD_USERS", "").split(",") if value.strip()}
    if not user or not people.valid_user(user) or people.is_owner(user) or role != "full":
        return False
    if user in users:
        return True
    if os.environ.get("NEO_OWNER_FORWARD_NEW_USERS") != "1":
        return False
    try:
        registry = json.loads(accounts.registry_path().read_text())
    except (OSError, ValueError):
        return False
    return isinstance(registry, dict) and user not in registry
