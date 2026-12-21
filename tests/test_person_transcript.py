"""Live agents in a person's account: trace, cards and digests read neo-run's copy of the transcript."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

LINE = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "Found the bug in the retry loop."}]}}
RUN_ID = "20261218-092306-82914b"


class PersonTranscriptTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.env = patch.dict(os.environ, {"COS_HOME": self.home})
        self.env.start()
        from cos import cards, digest, fleet
        self.cards, self.digest, self.fleet = cards, digest, fleet
        run = Path(self.home) / "runs" / RUN_ID
        run.mkdir(parents=True)
        self.copy = run / "transcript.jsonl"
        self.copy.write_text(json.dumps(LINE) + "\n")
        (run / "meta.json").write_text(json.dumps({"id": RUN_ID, "runtime": "herdr", "account": "neo-anil",
                                                   "session_id": "s-1", "transcript_path": str(self.copy)}))
        self.row = {"engine": "claude", "session_id": "s-1", "cwd": "/home/neo-anil/code", "run_id": RUN_ID,
                    "pane_id": "w4:p1", "name": "a1", "title": "t", "last_active": 5.0, "prompts": 1, "attention": "idle"}

    def tearDown(self):
        self.env.stop()

    def nowhere(self):
        # neo's own folders cannot see a person's account: the lookup by session finds nothing
        return patch.object(self.fleet, "_transcript_for", return_value=None)

    def test_digest_target_reads_the_runs_copy(self):
        with self.nowhere(), patch.object(self.fleet, "_seen_key", return_value="agent:s-1"):
            target = self.digest.target_for("agent:s-1", {"agents": [self.row]})
            bodies = [e.get("body", "") for e in self.cards.load_events(target)]
        self.assertTrue(any("retry loop" in b for b in bodies), bodies)

    def test_pending_cards_carry_the_run(self):
        with self.nowhere(), patch.object(self.fleet, "_seen_key", return_value="agent:s-1"):
            target = next(t for t in self.cards.pending({"agents": [self.row]}) if t["kind"] == "agent")
            bodies = [e.get("body", "") for e in self.cards.load_events(target)]
        self.assertTrue(any("retry loop" in b for b in bodies), bodies)

    def test_trace_reads_the_runs_copy(self):
        class FakeHerdr:
            def __init__(self, session): pass
            def get(self, pane): return {"agent": "claude", "agent_status": "idle", "pane_id": pane, "name": "a1"}
            def read(self, pane, lines=0, source=""): return ""
        run = {"id": RUN_ID, "account": "neo-anil", "session_id": "s-1", "transcript_path": str(self.copy), "remote_url": "x"}
        with self.nowhere(), patch.object(self.fleet, "Herdr", FakeHerdr), \
             patch.object(self.fleet, "_run_index", return_value={("neo", "a1"): run}):
            detail = self.fleet.agent_detail("neo", "w4:p1")
        bodies = [e.get("body", "") for e in detail["events"]]
        self.assertTrue(any("retry loop" in b for b in bodies), bodies)

    def test_agents_in_neos_own_account_still_use_the_lookup(self):
        own = Path(self.home) / "own.jsonl"
        own.write_text(json.dumps(LINE) + "\n")
        target = {"kind": "agent", "engine": "claude", "session_id": "s-2", "cwd": "/home/neo/x", "run_id": None}
        with patch.object(self.fleet, "_transcript_for", return_value=own) as lookup:
            self.assertTrue(self.cards.load_events(target))
        lookup.assert_called_once_with("claude", "s-2", "/home/neo/x")


if __name__ == "__main__":
    unittest.main()
