"""History (dashboard v2) pages back through past sessions: /api/sessions?before=<mtime> and next_before."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from cos import memory
from tests.test_everyone_dashboard import Scoped
from tests.test_dashboard_people import OWNER
from tests.test_memory_recent import _write


class SessionPagesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / "claude"
        self.now = time.time()
        for i in range(7):
            _write(root, f"s{i}", f"/home/me/code/repo{i}", f"task {i}", self.now - 100 * i)
        self.roots = mock.patch.object(memory, "roots", return_value={"claude": root, "codex": Path(self.tmp.name) / "none"})
        self.roots.start()

    def tearDown(self):
        self.roots.stop()
        self.tmp.cleanup()

    def test_pages_walk_back_with_no_gaps_or_repeats(self):
        seen, before = [], None
        for _ in range(5):
            page = memory.recent_page(limit=3, before=before)
            seen += [r["session_id"] for r in page["results"]]
            before = page["next_before"]
            if before is None:
                break
        self.assertEqual(seen, [f"s{i}" for i in range(7)])

    def test_recent_is_still_the_first_page(self):
        self.assertEqual([r["session_id"] for r in memory.recent(limit=2)], ["s0", "s1"])


class SessionPagesApiTest(Scoped):
    def test_api_passes_the_cursor_and_refuses_junk(self):
        page = {"results": [], "next_before": None}
        with mock.patch.object(memory, "recent_page", return_value=page) as rp:
            status, data = self.get("/api/sessions?before=1797000000.5", user=OWNER)
        self.assertEqual(status, 200)
        rp.assert_called_once_with(before=1797000000.5)
        self.assertIsNone(data["next_before"])
        self.assertEqual(self.get("/api/sessions?before=soon", user=OWNER)[0], 400)


if __name__ == "__main__":
    unittest.main()
