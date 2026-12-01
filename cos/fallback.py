"""Selection of the configured Codex fallback for shared Claude quota exhaustion."""

import os


def use_codex(engine: str, role: str, shared_claude: bool, claude_available: bool) -> bool:
    return (os.environ.get("NEO_CLAUDE_CODEX_FALLBACK") == "1" and engine == "claude"
            and role == "full" and shared_claude and not claude_available)
