import os
import tempfile
import unittest
from unittest.mock import patch

from cos import runner


class SharedClaudeFallbackTest(unittest.TestCase):
    def test_shared_login_detection_uses_the_launchers_credential_choice(self):
        from cos import logins
        with patch.object(logins, "run", return_value=(1, 'neo-run: neo-ajay in /home/neo-ajay/code; logins claude=own gh=none codex=none\n{"loggedIn":false}')):
            self.assertFalse(logins.lacks_claude_login("neo-ajay"))
        with patch.object(logins, "run", return_value=(1, 'neo-run: neo-ajay in /home/neo-ajay/code; logins claude=none gh=none codex=none')):
            self.assertTrue(logins.lacks_claude_login("neo-ajay"))
        with patch.object(logins, "run", return_value=(1, "unknown error")):
            self.assertIsNone(logins.lacks_claude_login("neo-ajay"))

    def test_shared_quota_is_separate_from_personal_quota(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"COS_HOME": home}):
            rejected = {"status": "rejected", "unifiedWindows": {"five_hour": {"utilization": 1, "resetsAt": 2000}}}
            runner.save_rate_limits(rejected, shared=True)
            runner.save_rate_limits({"status": "allowed"})
            self.assertEqual(runner.claude_available(now=1000, shared=True), (False, 2000))
            self.assertEqual(runner.claude_available(now=2000, shared=True), (True, None))
            self.assertEqual(runner.claude_available(now=1000), (True, None))

    def test_fallback_only_for_shared_claude_full_role_and_enabled(self):
        from cos.fallback import use_codex
        with patch.dict(os.environ, {"NEO_CLAUDE_CODEX_FALLBACK": "1"}):
            self.assertTrue(use_codex("claude", "full", True, False))
            self.assertFalse(use_codex("claude", "prs-only", True, False))
            self.assertFalse(use_codex("claude", "read-only", True, False))
            self.assertFalse(use_codex("claude", "full", False, False))
            self.assertFalse(use_codex("codex", "full", True, False))
            self.assertFalse(use_codex("claude", "full", True, True))
        with patch.dict(os.environ, {"NEO_CLAUDE_CODEX_FALLBACK": "0"}):
            self.assertFalse(use_codex("claude", "full", True, False))


class SlackFallbackTest(unittest.IsolatedAsyncioTestCase):
    async def test_shared_quota_routes_to_a_fresh_codex_run_in_the_same_account(self):
        import app
        import sessions
        from pathlib import Path
        from tests.test_headless_background import FakeClient, FakeRun

        with tempfile.TemporaryDirectory() as home, \
                patch.dict(os.environ, {"COS_HOME": home, "NEO_CLAUDE_CODEX_FALLBACK": "1",
                                        "NEO_SHARED_CLAUDE_TOKEN": "shared"}), \
                patch.object(sessions, "_STORE_PATH", Path(home) / "sessions.json"), \
                patch.object(app.accounts, "enabled", return_value=True), \
                patch.object(app.accounts, "isolated", return_value=True), \
                patch.object(app.accounts, "ensure", return_value="neo-ajay"), \
                patch.object(app.accounts, "cwd_for", return_value=home), \
                patch.object(app.logins, "lacks_claude_login", return_value=True), \
                patch.object(app, "claude_available", return_value=(False, 2000)), \
                patch.object(app, "slack_user", return_value={}), \
                patch.object(app, "nudge_setup", return_value=None), \
                patch.object(app, "agent_brief", return_value=""), \
                patch.object(app.Run, "create", return_value=FakeRun()) as create:
            FakeRun.release.set()
            client = FakeClient()
            await app.run_headless(client, "C1", "1.0", None,
                                   app.commands.parse("claude do the thing"), "thread context", user="UAJAY01")
            self.assertEqual(create.call_args.args[0], "codex")
            self.assertEqual(create.call_args.kwargs["extra"]["account"], "neo-ajay")
            self.assertTrue(any("new Codex session" in message for message in client.posts))
