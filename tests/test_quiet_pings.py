"""Neo pings and "needs you" only when the owner has to act: not for offers, short turns or alerts nobody must act on."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

NOW = 1_790_000_000.0


class AsksTest(unittest.TestCase):
    """A reply ending in "?" is a question for the owner only when its Status line does not say otherwise."""

    def row(self, last_text):
        from cos import fleet
        with patch.object(fleet, "_transcript_for", return_value=Path("/nonexistent")), \
             patch.object(fleet, "_last_text_for", return_value=(last_text, True, 1)), \
             patch("pathlib.Path.exists", return_value=True), patch("pathlib.Path.stat") as st:
            st.return_value.st_mtime = 100.0
            return fleet._agent_row("neo", {"agent": "claude", "agent_status": "idle", "pane_id": "w1:p1", "name": "a1",
                                            "cwd": "/x/repo", "agent_session": {"kind": "id", "value": "s-1"}}, {})

    def test_an_offer_with_a_done_status_is_not_a_question(self):
        row = self.row("Page updated.\nWant me to also publish it?\n\nStatus: done — page updated")
        self.assertFalse(row["asks"])
        self.assertNotEqual(row["attention"], "reply")

    def test_waiting_on_others_is_not_a_question_for_the_owner(self):
        self.assertFalse(self.row("Shall I check again later?\n\nStatus: waiting for the CI run")["asks"])

    def test_needs_you_status_with_a_question_is_a_question(self):
        row = self.row("Which database should I use?\n\nStatus: needs-you — pick the database")
        self.assertTrue(row["asks"])
        self.assertEqual(row["attention"], "reply")

    def test_without_a_status_line_a_question_mark_still_counts(self):
        self.assertTrue(self.row("Should I merge it?")["asks"])


class FinishedPingTest(unittest.TestCase):
    """While the owner is driving an agent (its turn started under 15 minutes ago) nothing pings."""

    def test_short_turns_never_ping(self):
        from cos import notify_judge
        self.assertIsNone(notify_judge.finished_ping(asks=True, worked=14 * 60))
        self.assertIsNone(notify_judge.finished_ping(asks=False, worked=5 * 60))

    def test_long_turns_ask_directly_or_go_to_the_judge(self):
        from cos import notify_judge
        self.assertEqual(notify_judge.finished_ping(asks=True, worked=15 * 60), "asks")
        self.assertEqual(notify_judge.finished_ping(asks=False, worked=40 * 60), "judge")

    def test_the_judge_is_not_told_to_ping_for_offers_or_mentions_of_people(self):
        from cos import notify_judge
        notify_part = notify_judge.PROMPT.split("Do not notify")[0]
        self.assertNotIn("offers options", notify_part)
        self.assertNotIn("other people", notify_part)


def payload(decide):
    return {"since": NOW - 3600, "now": NOW, "decide": decide, "unfinished": [], "regressed": [], "moved": [],
            "moved_more": 0, "in_flight": [], "quiet": 0, "counts": {}}


def waiting_agent(at, prompts):
    return {"key": "agent:s-1", "kind": "agent", "title": "LF dashboard", "question": "Asked you a question",
            "recommend": "", "age": 1900, "at": at, "href": "#/x", "urgent": True, "prompts": prompts}


class WaitingReminderTest(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"COS_HOME": tempfile.mkdtemp()})
        self.env.start()
        from cos import urgent
        self.urgent = urgent

    def tearDown(self):
        self.env.stop()

    def test_one_reminder_until_the_owner_sends_something(self):
        first = self.urgent.due(payload([waiting_agent(NOW - 2000, prompts=3)]), NOW)
        self.assertEqual(len(first), 1)
        self.urgent.mark_sent(first, NOW)
        # The agent ran again on its own (a background check) and ended with another question.
        self.assertEqual(self.urgent.due(payload([waiting_agent(NOW - 100, prompts=3)]), NOW + 3600), [])
        # The owner answered and it asks again: that is a new question.
        self.assertEqual(len(self.urgent.due(payload([waiting_agent(NOW - 50, prompts=4)]), NOW + 7200)), 1)


class RcaNobodyMustActTest(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"COS_HOME": tempfile.mkdtemp()})
        self.env.start()
        from cos import loops
        self.loops = loops
        self.loop = loops.open_loop("alert", "slack:C1:1.1", "HighErrorRate api", {"source": "u"}, now=NOW)

    def tearDown(self):
        self.env.stop()

    def meta(self, state):
        return {"id": "r1", "status": "done", "slack_channel": "C1", "slack_thread": "1.1",
                "conclusion": {"state": state, "line": "x"} if state else None}

    def state(self):
        return next(l for l in self.loops.listing(NOW + 30 * 3600) if l["id"] == self.loop["id"])

    def test_an_rca_that_says_nobody_must_act_closes_the_loop(self):
        for state in ("done", "answered"):
            with self.subTest(state=state):
                self.setUp()
                self.loops.rca_from_run(self.meta(state), NOW)
                loop = next(l for l in self.loops.listing(NOW + 3600) if l["id"] == self.loop["id"])
                self.assertEqual(loop["status"], "closed")
                self.assertIsNone(loop["stalled"])
                # a day on it is gone, instead of sitting in Decide as "RCA done, no doc or fix"
                self.assertNotIn(self.loop["id"], [l["id"] for l in self.loops.listing(NOW + 30 * 3600)])

    def test_an_rca_that_needs_someone_stays_open(self):
        for state in ("needs-you", "blocked", "waiting", None):
            with self.subTest(state=state):
                self.setUp()
                self.loops.rca_from_run(self.meta(state), NOW)
                self.assertEqual(self.state()["status"], "open")

    def test_a_loop_already_past_the_rca_is_not_closed(self):
        self.loops.apply_update(self.loop["id"], {"stage": "fix_pr", "evidence": "PR 1"}, NOW)
        self.loops.rca_from_run(self.meta("done"), NOW + 10)
        self.assertEqual(self.state()["status"], "open")


if __name__ == "__main__":
    unittest.main()
