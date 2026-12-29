"""The Sessions page's list (cos/tasks.py): every task a person started, where it stands, and search."""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")

from cos import fleet, tasks  # noqa: E402

OWNER, OTHER = "UOWNER1", "UOTHER1"


def iso(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"COS_HOME": self.tmp.name, "NEO_OWNER_USER": OWNER})
        self.env.start()
        self.agents = patch.object(fleet, "agents_checked", return_value=([], True))
        self.agents.start()
        self.now = time.time()
        self.n = 0

    def tearDown(self):
        self.agents.stop()
        self.env.stop()
        self.tmp.cleanup()

    def run_(self, hours=1.0, **meta):
        """One run, last touched `hours` ago."""
        from cos.runner import runs_dir

        self.n += 1
        at = self.now - hours * 3600
        run_id = f"{datetime.fromtimestamp(at, timezone.utc):%Y%m%d-%H%M%S}-{self.n:06x}"
        folder = runs_dir() / run_id
        folder.mkdir(parents=True)
        row = {"id": run_id, "engine": "claude", "status": "done", "runtime": "headless", "source": "slack", "slack_user": OWNER,
               "prompt": f"task {self.n}", "created_at": iso(at), "updated_at": iso(at), "cwd": "/home/x/code/shop", **meta}
        (folder / "meta.json").write_text(json.dumps(row))
        return run_id

    def rows(self, viewer=None, **kw):
        return tasks.listing(viewer, **kw)["rows"]


class ListingTest(Base):
    def test_a_slack_task_is_not_pushed_out_by_scheduled_runs(self):
        mine = self.run_(hours=30, title="Fix the export")
        for i in range(120):
            self.run_(hours=i / 60, source="schedule", kind="loops", slack_user=None)
        self.assertEqual([r["id"] for r in self.rows()], [mine])

    def test_alert_and_neo_to_neo_runs_are_automatic_and_shown_only_when_asked(self):
        self.run_(kind="alert-rca")
        self.run_(kind="a2a-answer", source="a2a")
        self.run_(kind="watch", source="schedule")
        self.assertEqual(self.rows(), [])
        self.assertEqual(len(self.rows(automatic=True)), 3)

    def test_the_closing_status_line_decides_where_a_finished_run_belongs(self):
        want = {"needs-you": "needs", "blocked": "needs", "failed": "failed", "waiting": "waiting", "done": "done", "answered": "done"}
        for state in want:
            self.run_(title=state, conclusion={"state": state, "line": f"why {state}"})
        got = {r["title"]: (r["bucket"], r["line"]) for r in self.rows()}
        self.assertEqual(got, {s: (b, f"why {s}") for s, b in want.items()})

    def test_a_run_whose_engine_died_is_failed_not_running(self):
        self.run_(status="running", pid=2 ** 22 + 12345)
        self.assertEqual(self.rows()[0]["bucket"], "failed")

    def test_a_closed_live_task_stays_in_the_list(self):
        self.run_(runtime="herdr", status="closed", agent_status="done", title="Live one")
        self.run_(runtime="herdr", status="closed", agent_status="working", title="Cut off")
        self.assertEqual({r["title"]: r["bucket"] for r in self.rows()}, {"Live one": "done", "Cut off": "failed"})

    def test_a_reopened_conversation_is_one_row(self):
        self.run_(runtime="herdr", status="closed", continued_by="later")
        now = self.run_(runtime="herdr", status="closed")
        self.assertEqual([r["id"] for r in self.rows()], [now])

    def test_a_live_task_whose_terminal_is_gone_does_not_read_as_running(self):
        self.run_(runtime="herdr", status="running", agent_status="working", herdr_session="neo", herdr_pane="w1:p1", herdr_agent="a1")
        row = self.rows()[0]
        self.assertEqual((row["bucket"], row["live"]), ("failed", False))

    def test_when_the_agents_cannot_be_listed_a_live_task_keeps_its_own_status(self):
        self.run_(runtime="herdr", status="running", agent_status="working", herdr_session="neo", herdr_pane="w1:p1", herdr_agent="a1")
        with patch.object(fleet, "agents_checked", return_value=([], False)):
            self.assertEqual(self.rows()[0]["bucket"], "running")

    def test_a_live_task_and_its_agent_are_one_row_that_opens_the_agent(self):
        run_id = self.run_(runtime="herdr", status="running", herdr_session="neo", herdr_pane="w1:p1", herdr_agent="a1", title="Live one",
                           slack_url="https://x.slack.com/archives/D1/p1")
        agent = {"session": "neo", "pane_id": "w1:p1", "name": "a1", "session_id": "s-1", "title": "t", "status": "working",
                 "last_active": self.now, "last_text": "Running the tests", "repo": "shop", "attention": "working"}
        stray = {**agent, "pane_id": "w2:p1", "name": "mine", "session_id": "s-2", "title": "Typed in a terminal", "status": "idle", "attention": "idle"}
        with patch.object(fleet, "agents_checked", return_value=([agent, stray], True)):
            rows = {r["title"]: r for r in self.rows()}
        self.assertEqual(set(rows), {"Live one", "Typed in a terminal"})
        row = rows["Live one"]
        self.assertEqual((row["id"], row["session"], row["pane"], row["sid"], row["bucket"], row["live"]), (run_id, "neo", "w1:p1", "s-1", "running", True))
        self.assertEqual((row["line"], row["slack"]), ("Running the tests", "https://x.slack.com/archives/D1/p1"))

    def test_a_row_says_where_the_task_is(self):
        self.run_(slack_url="https://x.slack.com/archives/D1/p1", cost_usd=1.5)
        row = self.rows()[0]
        self.assertEqual((row["source"], row["repo"], row["slack"], row["cost"]), ("slack", "shop", "https://x.slack.com/archives/D1/p1", 1.5))

    def test_neos_own_run_folder_is_not_a_repo(self):
        self.run_(cwd="/home/neo/slack-claude-bot/runs/20261229-000000-abcdef/work")
        self.assertEqual(self.rows()[0]["repo"], "")

    def test_a_person_sees_only_their_own(self):
        theirs = self.run_(slack_user=OTHER)
        self.run_()
        with patch.object(fleet, "agents_checked", side_effect=AssertionError("agents are the owner's")):
            self.assertEqual([r["id"] for r in self.rows(OTHER)], [theirs])

    def test_old_tasks_leave_the_list_and_newest_activity_leads(self):
        self.run_(hours=24 * 40)
        b, a = self.run_(hours=5), self.run_(hours=2)
        self.assertEqual([r["id"] for r in self.rows()], [a, b])


class CloseTest(Base):
    AGENT = {"session": "neo", "name": "a1", "pane_id": "w1:p1", "session_id": "s1", "status": "idle", "title": "t"}

    def shown(self, **kw):
        return [(r["id"], bool(r.get("closed"))) for r in self.rows(**kw)]

    def touch(self, run_id, **meta):
        from cos.runner import Run

        Run(run_id).update_meta(**meta)

    def test_a_closed_task_leaves_the_list_until_something_happens_in_it(self):
        a, b = self.run_(hours=2, turns=1), self.run_(hours=3, turns=1)
        self.assertEqual(tasks.close(None, [{"id": a}]), {"closed": 1, "failed": []})
        self.assertEqual(self.shown(), [(b, False), (a, True)])
        self.assertEqual(tasks.listing(None)["total"], 1)
        self.touch(a, title="renamed")  # not activity
        self.assertIn((a, True), self.shown())
        self.touch(a, turns=2)
        self.assertIn((a, False), self.shown())

    def test_put_back(self):
        a = self.run_(turns=1)
        tasks.close(None, [{"id": a}])
        tasks.bring_back(None, [a])
        self.assertEqual(self.shown(), [(a, False)])

    def test_one_persons_close_is_not_anothers(self):
        a = self.run_(slack_user=OTHER)
        tasks.close(OTHER, [{"id": a}])
        self.assertEqual([bool(r.get("closed")) for r in self.rows(OTHER)], [True])
        self.assertEqual([bool(r.get("closed")) for r in self.rows(fleet.EVERYONE)], [False])

    def test_working_tasks_are_left_alone(self):
        a = self.run_(status="running", pid=os.getpid())
        self.assertEqual(tasks.close(None, [{"id": a}])["failed"], [{"key": a, "why": "it is working"}])
        with patch.object(fleet, "agent_now", return_value={**self.AGENT, "status": "working"}), patch.object(fleet, "act") as act:
            item = {"session": "neo", "pane": "w1:p1", "sid": "s1"}
            self.assertEqual(tasks.close(None, [item])["closed"], 0)
            for status, seen, ended in (("unknown", "done", 0), ("blocked", "done", 0), ("idle", "done", 1), ("blocked", "needs", 1)):
                act.reset_mock()
                with patch.object(fleet, "agent_now", return_value={**self.AGENT, "status": status}):
                    self.assertEqual(tasks.close(None, [{**item, "bucket": seen}])["closed"], ended, (status, seen))
                self.assertEqual(act.call_count, ended)
            act.reset_mock()
            self.assertEqual(tasks.close(None, [{**item, "working": True}])["closed"], 1)
            act.assert_called_once_with("neo", "w1:p1", "close")

    def test_an_idle_agent_is_ended_and_its_run_leaves_the_list(self):
        a = self.run_(runtime="herdr", status="waiting", turns=1)
        with patch.object(fleet, "agent_now", return_value={**self.AGENT, "run_id": a}), patch.object(fleet, "act") as act:
            tasks.close(None, [{"id": a, "session": "neo", "pane": "w1:p1", "sid": "s1"}])
        act.assert_called_once()
        self.touch(a, status="closed", closed_by="person")
        self.assertEqual(self.shown(), [(a, True)])

    def test_a_terminal_that_moved_on_is_not_closed(self):
        with patch.object(fleet, "agent_now", return_value=self.AGENT), patch.object(fleet, "act") as act:
            self.assertEqual(len(tasks.close(None, [{"session": "neo", "pane": "w1:p1", "sid": "old"}])["failed"]), 1)
        act.assert_not_called()
        a = self.run_(runtime="herdr", status="waiting")
        for now, item in (({"run_id": "another"}, {"id": a}), ({"run_id": None}, {"id": a}), ({"run_id": a, "session_id": "new"}, {"sid": "s1"}), ({"run_id": a, "session_id": None}, {}), ({"session_id": None}, {"sid": "s1"})):
            with patch.object(fleet, "agent_now", return_value={**self.AGENT, **now}), patch.object(fleet, "act") as act:
                self.assertEqual(tasks.close(None, [{"session": "neo", "pane": "w1:p1", "sid": None, **item}])["closed"], 0, (now, item))
            act.assert_not_called()
        with patch.object(fleet, "agent_now", return_value=None):
            self.assertEqual(tasks.close(None, [{"id": a, "session": "neo", "pane": "w1:p1"}])["closed"], 1)


    def test_a_task_whose_terminal_died_can_be_closed(self):
        a = self.run_(runtime="herdr", status="running", herdr_session="neo", herdr_agent="gone")
        self.assertEqual(self.rows()[0]["bucket"], "failed")
        self.assertEqual(tasks.close(None, [{"id": a}])["closed"], 1)

    def test_an_open_agent_whose_conversation_went_on_elsewhere_can_be_closed(self):
        a = self.run_(runtime="herdr", status="waiting", continued_by="x", herdr_session="neo", herdr_agent="a1")
        agent = {**self.AGENT, "run_id": a}
        with patch.object(fleet, "agents_checked", return_value=([agent], True)), patch.object(fleet, "agent_now", return_value=agent), \
                patch.object(fleet, "act") as act:
            row = self.rows()[0]
            self.assertEqual((row["id"], row["by_neo"]), (None, True))
            self.assertEqual(tasks.close(None, [row])["closed"], 1)
        act.assert_called_once()

    def test_an_agent_that_shares_its_window_is_not_closed(self):
        near = [{**self.AGENT, "pane_id": p} for p in ("w1:p1", "w1:p2")]
        with patch.object(fleet, "agent_now", return_value=self.AGENT), patch.object(fleet, "act") as act, \
                patch.object(fleet, "agents_checked", return_value=(near, True)):
            self.assertEqual(tasks.close(None, [{"session": "neo", "pane": "w1:p1", "sid": "s1"}])["closed"], 0)
        act.assert_not_called()


class SearchTest(Base):
    def test_search_covers_every_task_however_old_and_more_than_the_title(self):
        old = self.run_(hours=24 * 200, title="Quarterly numbers", prompt="pull revenue from the warehouse")
        self.run_(title="Something else")
        for q in ("quarterly", "WAREHOUSE revenue", "shop numbers", old):
            self.assertEqual([r["id"] for r in self.rows(q=q)], [old] if q != "shop numbers" else [old], q)
        self.assertEqual(self.rows(q="quarterly nothing"), [])

    def test_search_reads_the_conclusion(self):
        run = self.run_(conclusion={"state": "done", "line": "merged #1234"})
        self.assertEqual([r["id"] for r in self.rows(q="#1234")], [run])

    def test_a_person_cannot_find_what_someone_else_asked_their_neo(self):
        self.run_(slack_user=OTHER, kind="a2a-answer", source="a2a", prompt="the secret plan", title="Question from a colleague")
        self.run_(slack_user=OTHER, kind="a2a-work", source="a2a", title="For Kim: rotate the secret key", conclusion={"state": "done", "line": "secret rotated"})
        self.assertEqual(self.rows(OTHER, q="secret", automatic=True), [])
        rows = self.rows(OTHER, automatic=True)
        self.assertEqual({r["title"] for r in rows}, {"Work for a colleague's neo", "Answer to a colleague's neo"})
        self.assertNotIn("secret", json.dumps(rows))

    def test_a_long_list_says_there_is_more(self):
        with patch.object(tasks, "SHOWN", 2):
            for _ in range(3):
                self.run_()
            got = tasks.listing(None)
        self.assertEqual((len(got["rows"]), got["total"]), (2, 3))


class OverviewWindowTest(Base):
    def test_home_still_gets_a_task_from_earlier_today_behind_many_scheduled_runs(self):
        mine = self.run_(hours=10, conclusion={"state": "needs-you", "line": "pick A or B"})
        for i in range(100):
            self.run_(hours=i / 60, source="schedule", kind="loops", slack_user=None)
        with patch.object(fleet, "agents", return_value=[]):
            self.assertIn(mine, [t["id"] for t in fleet.overview(None)["tasks"]])


if __name__ == "__main__":
    unittest.main()
