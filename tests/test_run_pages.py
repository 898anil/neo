"""History pages: GET /api/runs?limit=&before= returns slim rows, a viewer's own only, and a cursor."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cos import watches  # noqa: E402
from cos.runner import Run  # noqa: E402
from tests.test_dashboard_people import AJAY, OWNER  # noqa: E402
from tests.test_everyone_dashboard import Scoped  # noqa: E402


class RunPagesTest(Scoped):
    def setUp(self):
        super().setUp()
        self.more = [Run.create("claude", f"owner task {i}", str(self.dir), "full", source="slack",
                                extra={"slack_user": OWNER, "system_prompt": "x" * 5000}) for i in range(4)]

    def test_pages_walk_back_through_history(self):
        status, first = self.get("/api/runs?limit=3", user=OWNER)
        self.assertEqual(status, 200)
        owners = sorted((r.id for r in [self.owners, *self.more]), reverse=True)
        self.assertEqual([r["id"] for r in first["runs"]], owners[:3])
        self.assertEqual(first["next_before"], owners[2])
        status, second = self.get(f"/api/runs?limit=3&before={first['next_before']}", user=OWNER)
        self.assertEqual([r["id"] for r in second["runs"]], owners[3:])
        self.assertIsNone(second["next_before"])

    def test_rows_are_slim_and_titled(self):
        _, page = self.get("/api/runs?limit=1", user=OWNER)
        row = page["runs"][0]
        self.assertNotIn("system_prompt", row)
        self.assertNotIn("cli_args", row)
        self.assertIn("title", row)

    def test_a_person_pages_through_only_their_runs(self):
        _, page = self.get("/api/runs?limit=10")
        self.assertEqual([r["id"] for r in page["runs"]], [self.mine.id])
        self.assertIsNone(page["next_before"])

    def test_bad_paging_is_refused(self):
        for q in ("limit=abc", "limit=0", "before=../../etc"):
            self.assertEqual(self.get(f"/api/runs?{q}", user=OWNER)[0], 400, q)

    def test_watch_listing_sends_slim_findings(self):
        found = {"id": "f1", "watch_id": "w1", "watch": "ci", "status": "new", "severity": "high", "title": "CI red",
                 "what": "y" * 2000, "evidence": "z" * 5000, "next_step": "fix it", "first_seen": "2026-12-21T00:00:00Z",
                 "last_seen": "2026-12-21T00:00:00Z", "times_seen": 1}
        with patch.object(watches, "open_findings", return_value=[{**found, "task": "t" * 9000}]):
            _, listing = self.get("/api/watches", user=OWNER)
        row = listing["findings"][0]
        self.assertEqual(row["id"], "f1")
        for heavy in ("task", "evidence", "next_step"):
            self.assertNotIn(heavy, row)
        self.assertLessEqual(len(row["what"]), 400)


if __name__ == "__main__":
    unittest.main()
