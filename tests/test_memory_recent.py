"""History hides the sessions Neo starts for itself (digest and card writers), however many there are."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from cos import memory


def _write(root: Path, name: str, cwd: str, text: str, at: float) -> None:
    folder = root / ("-" + cwd.strip("/").replace("/", "-"))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.jsonl"
    line = {"type": "user", "cwd": cwd, "sessionId": name, "message": {"role": "user", "content": text}}
    path.write_text(json.dumps(line) + "\n")
    os.utime(path, (at, at))


class RecentHidesNeoOwnTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / "claude"
        now = time.time()
        digest = str(Path(tempfile.gettempdir()) / "neo-digest")
        for i in range(50):
            _write(root, f"d{i}", digest, "You fill the digest for the deploy", now - i)
        _write(root, "real1", "/home/me/code/infrie", "fix the deploy workflow", now - 1000)
        _write(root, "real2", "/home/me/code/backie", "why is the deploy red", now - 2000)
        self.roots = mock.patch.object(memory, "roots", return_value={"claude": root, "codex": Path(self.tmp.name) / "none"})
        self.roots.start()

    def tearDown(self):
        self.roots.stop()
        self.tmp.cleanup()

    def test_recent_skips_neo_work_folders_even_when_they_are_newest(self):
        self.assertEqual([r["session_id"] for r in memory.recent(limit=30)], ["real1", "real2"])

    def test_search_skips_them_too(self):
        found = memory.search("deploy")
        self.assertEqual(sorted(r["session_id"] for r in found["results"]), ["real1", "real2"])


if __name__ == "__main__":
    unittest.main()
