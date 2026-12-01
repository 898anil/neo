import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class OwnerForwardTest(unittest.IsolatedAsyncioTestCase):
    async def test_selected_person_is_forwarded_to_owner_codex_without_login_checks(self):
        import app
        import sessions
        from tests.test_headless_background import FakeClient, FakeRun

        with tempfile.TemporaryDirectory() as home, \
                patch.dict(os.environ, {"COS_HOME": home, "NEO_OWNER_USER": "UOWNER1",
                                        "NEO_OWNER_FORWARD_USERS": "UAJAY01"}), \
                patch.object(sessions, "_STORE_PATH", Path(home) / "sessions.json"), \
                patch.object(app.accounts, "enabled", return_value=True), \
                patch.object(app.accounts, "owner_account", return_value="neo-owner"), \
                patch.object(app.accounts, "ensure", side_effect=AssertionError("requester login must not be checked")), \
                patch.object(app.accounts, "cwd_for", return_value=home), \
                patch.object(app.logins, "lacks_claude_login", side_effect=AssertionError("no login check")), \
                patch.object(app, "slack_user", return_value={}), \
                patch.object(app, "nudge_setup", return_value=None), \
                patch.object(app, "agent_brief", return_value=""), \
                patch.object(app.Run, "create", return_value=FakeRun()) as create:
            FakeRun.release.set()
            client = FakeClient()
            await app.run_headless(client, "C1", "1.0", None,
                                   app.commands.parse("what is 2 + 2?"), "what is 2 + 2?", user="UAJAY01")
            self.assertEqual(create.call_args.args[0], "codex")
            self.assertEqual(create.call_args.kwargs["extra"]["account"], "neo-owner")
            self.assertEqual(create.call_args.kwargs["extra"]["slack_user"], "UAJAY01")
            self.assertTrue(any("owner's Codex" in message for message in client.posts))

    def test_only_configured_full_role_people_are_forwarded(self):
        from cos.owner_forward import selected
        with patch.dict(os.environ, {"NEO_OWNER_USER": "UOWNER1", "NEO_OWNER_FORWARD_USERS": "UAJAY01, UYOSH01"}):
            self.assertTrue(selected("UAJAY01", "full"))
            self.assertFalse(selected("UAJAY01", "read-only"))
            self.assertFalse(selected("UAJAY01", "prs-only"))
            self.assertFalse(selected("UOWNER1", "full"))
            self.assertFalse(selected("UNOTSET", "full"))

    def test_new_people_can_be_forwarded_without_creating_or_checking_a_model_login(self):
        from cos.owner_forward import selected
        from cos import accounts
        import json
        with patch.dict(os.environ, {"NEO_OWNER_USER": "UOWNER1", "NEO_OWNER_FORWARD_USERS": "",
                                     "NEO_OWNER_FORWARD_NEW_USERS": "1"}), \
                tempfile.TemporaryDirectory() as home, \
                patch.object(accounts, "registry_path", return_value=Path(home) / "accounts.json"):
            (Path(home) / "accounts.json").write_text(json.dumps({"UEXIST1": "neo-existing"}))
            self.assertTrue(selected("UNEW001", "full"))
            self.assertFalse(selected("UEXIST1", "full"))
            self.assertFalse(selected("UNEW001", "read-only"))
            (Path(home) / "accounts.json").unlink()
            self.assertFalse(selected("UNEW001", "full"))
