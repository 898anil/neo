"""What a run cost (cos/costs.py): the engine reports the conversation's running total with every result."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cos import costs  # noqa: E402


def result(total, session="s1", kind="result", turn=1):
    return {"kind": kind, "turn": turn, "body": "x", "data": {"cost_usd": total, "session_id": session}}


class SpentTest(unittest.TestCase):
    def of(self, *totals):
        return costs.spent([("s1", t, turn) for turn, t in enumerate(totals)])

    def test_running_totals_are_not_added_up(self):
        self.assertEqual(self.of(14.8, 20.0, 28.8, 28.8, 40.7), 40.7)

    def test_a_restart_from_an_older_total_keeps_what_was_spent(self):
        self.assertEqual(self.of(18.4, 26.7, 18.4, 28.8), 37.1)  # 26.7, then 10.4 more from 18.4

    def test_a_count_that_starts_over_adds_on(self):
        self.assertEqual(self.of(8, 0.5, 1), 9)

    def test_two_conversations_in_one_run_add_up(self):
        self.assertEqual(costs.spent([("a", 2, 1), ("b", 3, 2), ("b", 4, 3)]), 6)

    def test_a_failure_that_reports_nothing_changes_nothing(self):
        self.assertEqual(self.of(10, 0, 12), 12)

    def test_results_read_twice_after_a_bot_restart_count_once(self):
        self.assertEqual(costs.spent([("s1", t, 1) for t in (5, 6, 5, 6, 7)]), 7)

    def test_nothing_reported(self):
        self.assertEqual(costs.spent([]), 0)


class PastRunsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runs = Path(tmp.name)

    def run_(self, name, recorded, *events, tail=""):
        folder = self.runs / name
        folder.mkdir()
        (folder / "meta.json").write_text(json.dumps({"id": name, "cost_usd": recorded, "updated_at": "2026-01-01"}))
        (folder / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events) + tail)
        return folder

    def test_corrects_only_what_is_wrong_and_nothing_else_in_it(self):
        wrong = self.run_("a", 6, result(1), {"kind": "text", "body": 'says "cost_usd"', "data": {}}, result(2), result(3, kind="error"), tail='{"cost_usd"')
        self.run_("b", 2, result(2))
        self.run_("c", 5, {"kind": "text", "body": "no totals", "data": {}})
        self.run_("d", 0, result(None))
        os.utime(wrong / "meta.json", (1000, 1000))
        found = costs.corrections(self.runs)
        self.assertEqual([(d.name, was, right) for d, was, right in found], [("a", 6, 3)])
        costs.write(wrong, 3)
        self.assertEqual(json.loads((wrong / "meta.json").read_text()), {"id": "a", "cost_usd": 3, "updated_at": "2026-01-01"})
        self.assertEqual((wrong / "meta.json").stat().st_mtime, 1000)
        self.assertEqual(sorted(p.name for p in wrong.iterdir()), ["events.jsonl", "meta.json"])
        self.assertEqual(costs.corrections(self.runs), [])

    def test_a_result_without_its_session_belongs_to_the_one_before(self):
        folder = self.run_("a", 0, {"kind": "session", "data": {"session_id": "s1"}}, {"kind": "result", "data": {"cost_usd": 1}}, result(3))
        self.assertEqual(costs.of_run(folder), 3)

    def test_refuses_files_of_another_user(self):
        folder = self.run_("a", 6, result(1))
        with patch("os.geteuid", return_value=os.geteuid() + 1), self.assertRaises(PermissionError):
            costs.write(folder, 1)
        self.assertEqual(json.loads((folder / "meta.json").read_text())["cost_usd"], 6)


if __name__ == "__main__":
    unittest.main()
