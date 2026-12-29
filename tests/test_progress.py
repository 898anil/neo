"""What a running task is doing right now (cos/progress.py), and that the lists say it."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cos import fleet, home, progress, tasks  # noqa: E402
from cos.runner import runs_dir  # noqa: E402
from test_tasks import OTHER, OWNER, Base  # noqa: E402


def say(text, turn=1, **data):
    return {"kind": "text", "title": "Claude", "body": text, "data": data, "turn": turn, "ts": "T1"}


def call(name, turn=1, ts="T2", **given):
    return {"kind": "tool_call", "title": name, "body": next(iter(given.values()), ""), "data": {"input": given}, "turn": turn, "ts": ts}


NOISE = {"kind": "debug", "title": "tool_progress", "body": "", "data": {}, "turn": 1}


class EventsTest(unittest.TestCase):
    def test_the_step_it_is_on_wins_over_what_it_said_before(self):
        got = progress.of_events([say("Now the **tests**."), call("Bash", command="pytest", description="Run the tests"), NOISE])
        self.assertEqual((got["line"], got["said"], got["step"], got["step_at"]), ("Run the tests", "Now the **tests**.", "Run the tests", "T2"))

    def test_a_bare_command_does_not_replace_its_words(self):
        got = progress.of_events([say("Checking the **logs**."), call("Bash", command="cat x | grep y")])
        self.assertEqual((got["line"], got["step"]), ("Checking the logs.", "Bash: cat x | grep y"))

    def test_a_bare_command_is_better_than_nothing(self):
        self.assertEqual(progress.of_events([call("Bash", command="ls")])["line"], "Bash: ls")

    def test_words_after_a_step_end_it(self):
        got = progress.of_events([call("Read", file_path="/a/b.py"), say("Found it.")])
        self.assertEqual((got["line"], got["step"], got["step_at"]), ("Found it.", "", None))

    def test_names_files_searches_and_connected_tools(self):
        names = [progress.step_name(e)[0] for e in (call("Read", file_path="/a/b.py"), call("Edit", file_path="/a/c.py"), call("Grep", pattern="foo"), call("mcp__x__send_mail", to="z"))]
        self.assertEqual(names, ["Reading b.py", "Editing c.py", "Searching for foo", "Using send mail"])

    def test_an_earlier_turn_and_a_helper_do_not_speak_for_it(self):
        self.assertEqual(progress.of_events([say("Old answer"), {**NOISE, "turn": 2}]), {})
        self.assertEqual(progress.of_events([say("Old answer"), {"kind": "prompt", "body": "go"}]), {})
        self.assertEqual(progress.of_events([say("Mine"), say("helper", parent_tool_use_id="t")])["said"], "Mine")

    def test_a_step_that_answered_is_no_longer_now(self):
        def with_id(e, i):
            return {**e, "data": {**e["data"], "tool_use_id": i}}

        def answer(i):
            return {"kind": "tool_result", "title": "Tool output", "body": "ok", "data": {"tool_use_id": i}, "turn": 1}

        both = [with_id(call("Read", file_path="/a/b.py"), "1"), with_id(call("Read", file_path="/a/c.py"), "2")]
        self.assertEqual(progress.of_events([*both, answer("2")])["step"], "Reading b.py")
        done = progress.of_events([*both, answer("2"), answer("1")])
        self.assertEqual((done["step"], done["step_at"], done["line"]), ("", None, "Reading c.py"))

    def test_an_odd_event_does_not_break_the_list(self):
        self.assertEqual(progress.of_events([{"kind": "text", "body": "Hi", "data": ["x"]}, {"kind": "tool_call", "title": "Bash", "body": "ls", "data": "x"}])["line"], "Hi")


class ListsTest(Base):
    def write(self, run_id, *events, tail=""):
        (runs_dir() / run_id / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events) + tail)

    def running(self, **meta):
        return self.run_(status="running", pid=os.getpid(), **meta)

    def test_a_running_task_says_what_it_is_doing(self):
        run = self.running()
        with patch.object(fleet, "_engine_gone", return_value=False):
            self.write(run, say("Starting"), call("Bash", command="x", description="Deploy to dev"), tail='{"kind": "te')
            row = self.rows()[0]
            self.assertEqual((row["bucket"], row["line"], row["doing"]["step"]), ("running", "Deploy to dev", "Deploy to dev"))
            self.write(run, say("Starting"), call("Bash", command="x", description="Deploy to dev"), say("Dev is up"))
            self.assertEqual(self.rows()[0]["line"], "Dev is up")

    def test_a_run_that_wrote_nothing_yet_is_fine(self):
        self.running()
        with patch.object(fleet, "_engine_gone", return_value=False):
            self.assertEqual((self.rows()[0]["line"], self.rows()[0]["doing"]), ("", None))

    def test_a_long_output_does_not_hide_the_step(self):
        run = self.running()
        self.write(run, call("Bash", command="x", description="Read the log"), *[{**NOISE, "body": "z" * 1000} for _ in range(400)])
        self.assertEqual(progress.line_of(run), "Read the log")

    def test_a_finished_task_keeps_its_own_line(self):
        run = self.run_(conclusion={"state": "done", "line": "Shipped"})
        self.write(run, say("other words"))
        self.assertEqual((self.rows()[0]["line"], self.rows()[0]["doing"]), ("Shipped", None))

    def test_work_for_a_colleagues_neo_keeps_its_words(self):
        run = self.running(slack_user=OTHER, kind="a2a-work")
        self.write(run, say("private words"))
        with patch.object(fleet, "_engine_gone", return_value=False):
            row = next(r for r in self.rows(OTHER, automatic=True) if r["id"] == run)
        self.assertEqual((row["line"], row["doing"]), ("", None))

    def test_an_open_agent_that_works_says_its_step(self):
        agent = {"session": "neo", "pane_id": "p1", "status": "working", "title": "T", "last_text": "older", "doing": {"line": "Run the tests", "said": "older", "step": "Run the tests", "step_at": None}}
        self.assertEqual(tasks._agent_row(agent, None)["line"], "Run the tests")
        self.assertEqual(tasks._agent_row({**agent, "status": "idle"}, None)["doing"], None)
        self.assertEqual(tasks._agent_row({**agent, "doing": {}}, None)["line"], "older")

    def test_home_says_it_too(self):
        run = self.running()
        self.write(run, call("Bash", command="x", description="Deploy to dev"))
        built = home.build({"agents": [], "tasks": [{"id": run, "status": "running", "title": "T"}]}, [], {}, 0, self.now)
        self.assertEqual([r["line"] for r in built["in_flight"]], ["Deploy to dev"])

    def test_home_keeps_a_colleagues_words_out(self):
        run = self.running(slack_user=OTHER, kind="a2a-work")
        self.write(run, say("private words"))
        built = home.build({"agents": [], "tasks": [{"id": run, "status": "running", "kind": "a2a-work", "title": "T"}]}, [], {}, 0, self.now)
        self.assertNotIn("private words", json.dumps(built))


if __name__ == "__main__":
    unittest.main()
