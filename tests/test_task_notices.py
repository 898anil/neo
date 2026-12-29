"""The owner is told when a task they started stops without being finished (cos/task_notices.py)."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")

from tests.test_tasks import OTHER, Base  # noqa: E402
from cos import fleet, task_notices  # noqa: E402

MIN = 1 / 60


class NoticeTest(Base):
    def setUp(self):
        super().setUp()
        task_notices._gone_since.clear()
        task_notices.due(self.now - 3600)  # neo has been up for an hour

    def due(self, later=0):
        return task_notices.due(self.now + later, "https://neo.example")

    def test_tells_once_what_stopped_with_both_links(self):
        run = self.run_(hours=5 * MIN, title="Fix <export>", conclusion={"state": "needs-you", "line": "pick A & B"},
                        slack_url="https://x.slack.com/archives/D1/p1")
        got = self.due()
        self.assertEqual(len(got), 1)
        text = got[0]["text"]
        for want in ("Needs you", "Fix &lt;export&gt;", "pick A &amp; B", f"https://neo.example/#/run/{run}", "https://x.slack.com/archives/D1/p1"):
            self.assertIn(want, text)
        self.assertEqual(len(self.due()), 1)  # not posted yet: still due
        task_notices.mark_told(got, self.now)
        self.assertEqual(self.due(), [])

    def test_every_way_of_not_finishing(self):
        cases = {
            "failed": dict(status="failed", note="No credits left"),
            "blocked": dict(conclusion={"state": "blocked", "line": "x"}),
            "waiting": dict(conclusion={"state": "waiting", "line": "CI"}),
            "said failed": dict(conclusion={"state": "failed", "line": "x"}),
            "engine died": dict(status="running", pid=2 ** 22 + 12345),
            "approval": dict(status="blocked", runtime="herdr"),
            "cut off": dict(status="closed", runtime="herdr", agent_status="working"),
        }
        ids = {self.run_(hours=5 * MIN, title=name, herdr_session="neo", herdr_agent=name, **meta): name for name, meta in cases.items()}
        with self.up("approval"):
            self.assertEqual({ids[n["run_id"]] for n in self.due()}, set(cases))

    def up(self, *names):
        rows = [{"session": "neo", "name": n, "pane_id": "w1:p1", "session_id": f"s-{n}", "prompts": 3, "last_active": self.now, "status": "idle"} for n in names]
        return patch.object(fleet, "agents_checked", return_value=(rows, True))

    def test_an_agent_missing_after_a_restart_gets_time_to_come_back(self):
        self.run_(hours=5 * MIN, runtime="herdr", status="running", herdr_session="neo", herdr_agent="a")
        self.assertEqual(task_notices.due(self.now, None, agents_back=False), [])
        self.assertEqual(self.due(), [])  # first seen missing
        with self.up("a"):
            self.assertEqual(self.due(later=100), [])  # back
        self.assertEqual(self.due(later=200), [])
        self.assertEqual(len(self.due(later=400)), 1)

    def test_a_conversation_that_went_on_elsewhere_is_not_told(self):
        self.run_(hours=5 * MIN, runtime="herdr", status="closed", agent_status="working", closed_by="lost")
        self.run_(hours=5 * MIN, runtime="herdr", status="closed", agent_status="working", continued_by="x")
        self.run_(hours=5 * MIN, runtime="herdr", status="failed", auto_live=True, never_started=True)  # ran in the background instead
        self.assertEqual(self.due(), [])

    def test_an_open_agents_waiting_ping_is_not_sent_as_well(self):
        from cos import urgent

        self.run_(hours=5 * MIN, runtime="herdr", status="waiting", herdr_session="neo", herdr_agent="a", conclusion={"state": "needs-you", "line": "x"})
        with self.up("a"):
            task_notices.mark_told(self.due(), self.now)
        row = {"key": "agent:s-a", "kind": "agent", "at": self.now, "prompts": 3, "age": 3600, "urgent": True, "title": "t"}
        self.assertEqual(urgent.due({"decide": [row]}, self.now), [])

    def test_quiet_when_it_finished_or_the_person_stopped_it(self):
        self.run_(hours=5 * MIN, conclusion={"state": "done", "line": "x"})
        self.run_(hours=5 * MIN, conclusion={"state": "answered", "line": "x"})
        self.run_(hours=5 * MIN)
        self.run_(hours=5 * MIN, status="cancelled")
        self.run_(hours=5 * MIN, status="closed", runtime="herdr", agent_status="working", closed_by="person")
        self.run_(hours=5 * MIN, status="running", pid=os.getpid())
        self.assertEqual(self.due(), [])

    def test_quiet_for_automatic_runs_and_other_peoples(self):
        self.run_(hours=5 * MIN, status="failed", kind="watch", source="schedule")
        self.run_(hours=5 * MIN, status="failed", kind="alert-rca")
        self.run_(hours=5 * MIN, status="failed", slack_user=OTHER)
        self.assertEqual(self.due(), [])

    def test_waits_a_moment_so_a_quick_reply_is_not_followed_by_a_notice(self):
        self.run_(hours=0.5 * MIN, conclusion={"state": "needs-you", "line": "x"})
        self.assertEqual(self.due(), [])
        self.assertEqual(len(self.due(later=180)), 1)

    def test_the_next_turn_can_be_told_again(self):
        from cos.runner import Run

        run = self.run_(hours=5 * MIN, turns=1, conclusion={"state": "needs-you", "line": "x"})
        task_notices.mark_told(self.due(), self.now)
        Run(run).update_meta(turns=2)
        self.assertEqual(len(self.due(later=300)), 1)

    def test_the_first_start_says_nothing_about_what_is_already_there(self):
        task_notices.STORE.path().unlink()
        self.run_(hours=5 * MIN, status="failed")
        self.assertEqual(self.due(), [])
        self.assertEqual(self.due(), [])

    def test_the_older_waiting_ping_does_not_repeat_it(self):
        from cos import fleet, urgent
        from cos.runner import Run

        run = self.run_(hours=5 * MIN, status="failed")
        task_notices.mark_told(self.due(), self.now)
        at = fleet._iso_ts(Run(run).meta()["updated_at"])
        row = {"key": f"run:{run}", "kind": "run", "at": at, "age": 3600, "urgent": True, "title": "t"}
        self.assertEqual(urgent.due({"decide": [row]}, self.now), [])


class IdleLiveTest(Base):
    def test_only_finished_default_live_tasks_left_idle_are_closed(self):
        done = {"state": "done", "line": "x"}
        live = dict(runtime="herdr", status="waiting", auto_live=True)
        old = self.run_(hours=13, conclusion=done, **live)
        self.run_(hours=2, conclusion=done, **live)
        self.run_(hours=13, conclusion={"state": "needs-you", "line": "x"}, **live)
        self.run_(hours=13, conclusion=done, **{**live, "auto_live": False})
        self.run_(hours=13, conclusion=done, **{**live, "status": "running"})
        self.assertEqual([m["id"] for m in task_notices.idle_live(self.now)], [old])

    def test_zero_hours_turns_it_off(self):
        self.run_(hours=99, runtime="herdr", status="waiting", auto_live=True, conclusion={"state": "done", "line": ""})
        with patch.dict(os.environ, {"NEO_LIVE_IDLE_HOURS": "0"}):
            self.assertEqual(task_notices.idle_live(self.now), [])


if __name__ == "__main__":
    unittest.main()
