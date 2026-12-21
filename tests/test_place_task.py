import unittest
from unittest.mock import patch

from cos import accounts, runner, server

HOMES = {"neo-owner": "/home/neo-owner", "neo-ajay": "/home/neo-ajay"}


class PlaceTaskTest(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(accounts, "enabled", return_value=True),
                  patch.object(accounts, "owner_account", return_value="neo-owner"),
                  patch.object(accounts, "everyone", return_value={"U1": "neo-owner", "U2": "neo-ajay"}),
                  patch.object(accounts, "home", side_effect=lambda a: HOMES[a]),
                  patch.object(accounts, "brief", return_value="WHERE"),
                  patch.object(server, "agent_brief", return_value="BRIEF"),
                  patch.object(server, "workdir", return_value="/home/neo/code")):
            p.start()
            self.addCleanup(p.stop)

    def test_the_owners_folder_runs_in_the_owners_account(self):
        cwd, account, branch, system = server.place_task({"cwd": "/home/neo-owner/code", "prompt": "x"})
        self.assertEqual((cwd, account, branch), ("/home/neo-owner/code", "neo-owner", None))
        self.assertIn("WHERE", system)

    def test_a_branch_there_is_made_by_the_agent(self):
        with patch.object(server.work, "new_worktree") as made:
            _, account, _, system = server.place_task({"cwd": "/home/neo-owner/code/r", "prompt": "x", "branch": True})
        made.assert_not_called()
        self.assertEqual(account, "neo-owner")
        self.assertIn("worktree", system)

    def test_neos_own_folder_stays_neos(self):
        self.assertEqual(server.place_task({"cwd": "/home/neo/code/r", "prompt": "x"})[:3], ("/home/neo/code/r", None, None))
        self.assertEqual(server.place_task({"cwd": "/home/neo-owner2/x", "prompt": "x"})[1], None)

    def test_someone_elses_folder_is_refused(self):
        for cwd in ("/home/neo-ajay/code", "/home/neo-owner/../neo-ajay/code"):
            with self.assertRaises(ValueError):
                server.place_task({"cwd": cwd, "prompt": "x"})

    def test_a_closed_folder_is_an_error_not_a_crash(self):
        with patch.object(runner.Path, "is_dir", side_effect=PermissionError(13, "Permission denied")):
            self.assertIn("can't open", runner.validate_request("claude", "x", "/home/neo-ajay/code", "full"))

    def test_the_rules_survive_a_closed_folder(self):
        from cos import learn
        with patch.object(learn.Path, "is_dir", side_effect=PermissionError(13, "Permission denied")):
            self.assertIsNone(learn.repo_of("/home/neo-owner/code"))
