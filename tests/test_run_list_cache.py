"""list_runs keeps each run's parsed meta.json and rereads it only when the file changes."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cos import runner  # noqa: E402


class RunListCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"COS_HOME": self.tmp.name})
        self.env.start()
        runner._META_CACHE.clear()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def make(self, n: int) -> list:
        return [runner.Run.create("claude", f"task {i}", self.tmp.name, "readonly") for i in range(n)]

    def count_parses(self):
        calls = []
        real = json.loads

        def counting(text, *a, **kw):
            calls.append(1)
            return real(text, *a, **kw)

        return calls, patch.object(runner.json, "loads", side_effect=counting)

    def test_second_listing_parses_nothing(self):
        self.make(5)
        runner.list_runs(include_running=True)
        calls, p = self.count_parses()
        with p:
            runs = runner.list_runs(include_running=True)
        self.assertEqual(len(runs), 5)
        self.assertEqual(calls, [])

    def test_a_changed_run_is_read_again(self):
        first, second = self.make(2)
        runner.list_runs()
        first.update_meta(status="done", title="new title")
        calls, p = self.count_parses()
        with p:
            runs = {m["id"]: m for m in runner.list_runs()}
        self.assertEqual(len(calls), 1)
        self.assertEqual(runs[first.id]["title"], "new title")

    def test_another_process_writing_meta_is_seen(self):
        (run,) = self.make(1)
        runner.list_runs()
        meta = run.meta()
        meta["status"] = "running"
        (run.dir / "meta.json").write_text(json.dumps(meta))  # in place, as another writer might
        self.assertEqual(runner.list_runs()[0]["status"], "running")

    def test_old_run_resumed_is_still_found_as_running(self):
        runs = sorted(self.make(6), key=lambda r: r.id)
        runner.list_runs(2, include_running=True)
        runs[0].update_meta(status="running")
        found = [m["id"] for m in runner.list_runs(2, include_running=True)]
        self.assertIn(runs[0].id, found)
        self.assertEqual(len(found), 3)

    def test_callers_cannot_change_the_cache(self):
        self.make(1)
        runner.list_runs()[0]["status"] = "tampered"
        self.assertNotEqual(runner.list_runs()[0]["status"], "tampered")

    def test_nested_changes_do_not_reach_the_cache(self):
        (run,) = self.make(1)
        run.update_meta(extra={"tags": ["a"]})
        runner.list_runs()[0]["extra"]["tags"].append("tampered")
        self.assertEqual(runner.list_runs()[0]["extra"], {"tags": ["a"]})

    def test_deleted_runs_are_dropped(self):
        a, b = self.make(2)
        runner.list_runs()
        import shutil
        shutil.rmtree(a.dir)
        self.assertEqual([m["id"] for m in runner.list_runs()], [b.id])
        self.assertNotIn(a.id, runner._META_CACHE)

    def test_broken_meta_is_skipped(self):
        a, b = self.make(2)
        (a.dir / "meta.json").write_text("{not json")
        self.assertEqual([m["id"] for m in runner.list_runs()], [b.id])

    def test_before_and_match_page_through_runs(self):
        runs = self.make(5)
        newest_first = sorted((r.id for r in runs), reverse=True)
        page = runner.list_runs(2, before=newest_first[1])
        self.assertEqual([m["id"] for m in page], newest_first[2:4])
        odd = {r.id for r in runs[::2]}
        page = runner.list_runs(2, match=lambda m: m["id"] in odd)
        self.assertEqual([m["id"] for m in page], [i for i in newest_first if i in odd][:2])


if __name__ == "__main__":
    unittest.main()
