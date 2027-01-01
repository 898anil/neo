"""How long a watch's finding lives: what closes it, what brings it back, and what interrupts the person."""

import asyncio
import json
import os
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")
os.environ.setdefault("SLACK_APP_TOKEN", "xapp-test")

import chief  # noqa: E402
from cos import brief, loops, system_watches, watches  # noqa: E402
from cos.runner import Run  # noqa: E402
from tests.test_watches import WatchTestCase  # noqa: E402

W = {"id": "production", "name": "Production"}


def ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def found(key, severity="medium", **more):
    return {"key": key, "title": f"T {key}", "severity": severity, "what": "w", "evidence": "e", "link": "", "repo": "", "next_step": "n", **more}


class FindingsTest(WatchTestCase):
    def setUp(self):
        super().setUp()
        for p in (patch.object(system_watches, "listing", return_value=[]),):
            p.start()
            self.addCleanup(p.stop)

    def check(self, *findings, rechecked=None):
        asked = [f["id"] for f in watches.to_recheck(watches._known(W["id"]))]
        run = Run.create("claude", "x", str(self.home / "work"), "readonly", extra={"kind": "watch", "watch_id": W["id"], "watch_asked": asked})
        answer = {"summary": "s", "findings": list(findings), **({"rechecked": rechecked} if rechecked is not None else {})}
        (run.dir / "raw.jsonl").write_text(json.dumps({"type": "result", "structured_output": answer}) + "\n")
        return [f["key"] for f in watches.finish(W, run, run.meta()["created_at"])]

    def age(self, key, days, **more):
        store = watches._findings()
        f = self.get(key, store)
        f.update(last_seen=ago(days), **more)
        watches._write("findings.json", store)
        return f["id"]

    def get(self, key, store=None):
        return next(f for f in (store or watches._findings()).values() if f["key"] == key)

    def status(self, key):
        return self.get(key)["status"]

    # --- closing

    def test_low_and_medium_close_after_two_quiet_weeks_and_high_does_not(self):
        self.check(found("low", "low"), found("mid"), found("high", "high"), found("fresh"), found("busy"))
        for key, days in (("low", 15), ("mid", 15), ("high", 90), ("fresh", 13)):
            self.age(key, days, looked_at=ago(1))
        self.age("busy", 30, status="working", status_at=ago(2))  # an agent started two days ago
        self.assertEqual(watches.sweep(force=True), 2)
        self.assertEqual([self.status(k) for k in ("low", "mid", "high", "fresh", "busy")], ["resolved", "resolved", "new", "new", "working"])
        self.assertEqual(self.get("low")["closed_why"], "Not seen for 14 days")
        listing = watches.listing()
        self.assertEqual((len(listing["findings"]), listing["closed_total"]), (3, 2))

    def test_nobody_looked_is_not_the_same_as_not_seen(self):
        self.check(found("a"))
        self.age("a", 90)
        self.assertEqual(watches.sweep(force=True), 0)  # the watch is off, or its checks fail
        self.check()  # asked, no answer
        self.assertEqual(watches.sweep(force=True), 0)
        for state, closes in (("unknown", 0), ("not_seen", 1)):  # could not read the source; read it and it was not there
            self.age("a", 90, rechecked_at=None)
            self.check(rechecked=[{"key": "a", "state": state, "proof": "Looked at the last 3 days"}])
            self.assertEqual(watches.sweep(force=True), closes, state)

    def test_sweep_leaves_a_reopened_and_a_put_off_one_alone(self):
        self.check(found("again"), found("later"))
        fid = self.age("again", 30, looked_at=ago(1))
        watches.sweep(force=True)
        watches.set_status(fid, "new")
        self.age("later", 30, looked_at=ago(1), later=time.time() - 60)  # its time came a minute ago
        self.assertEqual(watches.sweep(force=True), 0)
        self.assertEqual([self.status(k) for k in ("again", "later")], ["new", "new"])

    def test_sweep_closes_a_system_finding_only_when_its_job_is_gone(self):
        self.check(found("here"), found("gone"))
        (self.home / "neo" / "db").mkdir(parents=True)
        self.age("here", 30, watch_id="system:db")
        self.age("gone", 30, watch_id="system:old")
        with patch.object(system_watches, "neo_dir", return_value=self.home / "neo"):  # the listing itself is empty
            watches.sweep(force=True, unchecked=True)
        self.assertEqual([self.status(k) for k in ("here", "gone")], ["new", "resolved"])

    def test_the_one_time_cleanup_leaves_high_ones(self):
        self.check(found("a"), found("h", "high"))
        self.age("a", 30), self.age("h", 30)
        self.assertEqual(watches.sweep(force=True, unchecked=True), 1)
        self.assertEqual(self.status("h"), "new")

    def test_sweep_runs_at_most_once_an_hour(self):
        self.check(found("a"))
        watches.sweep(force=True)
        self.age("a", 30, looked_at=ago(1))
        self.assertEqual(watches.sweep(), 0)
        self.assertEqual(self.status("a"), "new")

    # --- looking again

    def test_old_ones_are_looked_at_again_worst_and_oldest_first(self):
        self.check(found("mid"), *[found(f"h{i}", "high") for i in range(9)], found("new", "high"))
        self.age("mid", 10)
        for i in range(9):
            self.age(f"h{i}", 20 + i)
        asked = [f["key"] for f in watches.to_recheck(list(watches._findings().values()))]
        self.assertEqual(asked, [f"h{i}" for i in range(8, 0, -1)])
        text = watches.prompt({**W, "instructions": "look"})
        self.assertIn('Answer for each in "rechecked"', text)
        self.assertEqual(text.count("- h8: "), 1)  # not also among the known ones

    def test_it_closes_only_what_the_recheck_proved_fixed(self):
        self.check(*[found(k, "high") for k in ("fixed", "still", "unknown", "noproof", "both", "unasked")])
        for k in ("fixed", "still", "unknown", "noproof", "both"):
            self.age(k, 20)
        self.check(found("both", "high"), rechecked=[
            {"key": "fixed", "state": "fixed", "proof": "The fix is live"}, {"key": "still", "state": "still", "proof": "12 today"},
            {"key": "unknown", "state": "unknown", "proof": "No access"}, {"key": "noproof", "state": "fixed", "proof": ""},
            {"key": "both", "state": "fixed", "proof": "x"}, {"key": "nobody", "state": "fixed", "proof": "x"}, {"key": "unasked", "state": "fixed", "proof": "x"}, "junk"])
        self.assertEqual([self.status(k) for k in ("fixed", "still", "unknown", "noproof", "both")], ["resolved", "new", "new", "new", "new"])
        self.assertIn("The fix is live", self.get("fixed")["closed_why"])
        self.assertEqual(self.status("unasked"), "new")  # seen yesterday, and not one it was asked about
        self.assertEqual(watches.to_recheck(watches._known(W["id"])), [])  # each had its turn
        self.assertIn("closed as fixed", brief._findings_summary())

    def recheck(self, key, state):
        self.check(rechecked=[{"key": key, "state": state, "proof": "Read 7 days"}])
        return self.status(key)

    def test_a_serious_one_closes_after_two_clean_rechecks_a_week_apart(self):
        self.check(found("a", "high"))
        self.age("a", 20)
        self.assertEqual(self.recheck("a", "not_seen"), "new")  # one is not enough
        self.age("a", 20, rechecked_at=ago(6), clean_at=ago(6))
        self.assertEqual(self.recheck("a", "not_seen"), "new")  # not its turn yet
        self.age("a", 20, rechecked_at=ago(8), clean_at=ago(8))
        self.assertEqual(self.recheck("a", "unknown"), "new")  # it could not look
        self.age("a", 20, rechecked_at=ago(8))
        self.assertEqual(self.recheck("a", "not_seen"), "resolved")
        self.assertIn("Two clean checks at least 7 days apart", self.get("a")["closed_why"])

    def test_a_clean_recheck_from_before_this_rule_counts_as_the_first(self):
        self.check(found("a", "high"))
        self.age("a", 20, looked_at=ago(8), rechecked_at=ago(8))
        self.assertEqual(self.recheck("a", "not_seen"), "resolved")

    def test_seeing_it_again_starts_the_count_over(self):
        for again in (lambda: self.check(found("a", "high")), lambda: self.recheck("a", "still")):
            self.check(found("a", "high"))
            self.age("a", 20, rechecked_at=ago(8), looked_at=ago(8), clean_at=ago(8))
            again()
            self.assertNotIn("clean_at", self.get("a"))
            self.age("a", 7.5, rechecked_at=ago(7.2), looked_at=ago(8))
            self.assertEqual(self.recheck("a", "not_seen"), "new")
            watches._write("findings.json", {})

    # --- blind

    def blind_check(self, blind):
        run = Run.create("claude", "x", str(self.home / "work"), "readonly", extra={"kind": "watch", "watch_id": W["id"]})
        answer = {"summary": "s", "findings": [], "blind": blind}
        (run.dir / "raw.jsonl").write_text(json.dumps({"type": "result", "structured_output": answer}) + "\n")
        watches.finish(W, run, run.meta()["created_at"])
        return run.meta()["watch_blind"], watches.get(W["id"])

    def test_a_check_that_could_not_see_says_so_and_the_next_covers_its_time(self):
        watches._update(W["id"], last_ok_at="2026-01-01T00:00:00")
        said, watch = self.blind_check("Billing was refused")
        self.assertEqual((said, watch["blind"], watch["last_ok_at"]), ("Billing was refused", "Billing was refused", "2026-01-01T00:00:00"))
        said, watch = self.blind_check("")
        self.assertEqual((said, watch["blind"]), ("", ""))
        self.assertGreater(watch["last_ok_at"], "2026-01-01T00:00:00")

    def test_extra_tools_only_for_the_owners_watches(self):
        tools = lambda w: watches.cli_args(w)[0][1]
        self.assertNotIn("neo-billing", tools(None))
        self.assertIn("Bash(neo-billing:*)", tools({**W, "tools": ["billing", "anything"]}))
        self.assertNotIn("anything", tools({**W, "tools": ["billing", "anything"]}))
        self.assertNotIn("neo-billing", tools({**W, "owner": "U0OTHER", "tools": ["billing"]}))
        saved = watches.save({"name": "Mine", "instructions": "x", "tools": ["billing"]})
        self.assertNotIn("tools", saved)

    # --- coming back

    def test_a_closed_one_that_is_back_is_news(self):
        self.check(found("a"))
        self.age("a", 30, looked_at=ago(1))
        watches.sweep(force=True)
        self.assertEqual(self.check(found("a")), ["a"])
        self.assertEqual((self.status("a"), self.get("a").get("closed_why")), ("new", None))

    def test_an_ignored_one_is_back_only_when_it_got_worse(self):
        self.check(found("a"))
        watches.set_status(self.get("a")["id"], "dismissed")
        self.assertEqual(self.check(found("a")), [])
        self.assertEqual(self.status("a"), "dismissed")
        self.assertEqual(self.check(found("a", worse=True)), ["a"])
        watches.set_status(self.get("a")["id"], "dismissed")
        self.assertEqual(self.check(found("a", "high")), ["a"])
        watches.set_status(self.get("a")["id"], "dismissed")
        self.assertEqual(self.check(found("a", "high")), [])  # as bad as when it was ignored

    def test_a_known_one_is_news_again_only_when_it_gets_worse(self):
        self.check(found("a"))
        self.assertEqual(self.check(found("a")), [])
        watches.set_status(self.get("a")["id"], "working")
        self.age("a", 0, severity="medium")
        self.assertEqual(self.check(found("a", "high")), ["a"])  # an agent being on it does not make it silent
        self.assertEqual(self.status("a"), "working")

    def test_two_processes_do_not_lose_each_others_changes(self):
        import subprocess
        code = ("import sys; sys.path.insert(0, %r)\nfrom cos import watches as w\n"
                "for i in range(40):\n with w._locked():\n  d = w._findings(); d[sys.argv[1] + str(i)] = {}; w._write('findings.json', d)" % str(Path(__file__).resolve().parent.parent))
        both = [subprocess.Popen([sys.executable, "-c", code, n]) for n in "ab"]
        self.assertEqual([p.wait(30) for p in both], [0, 0])
        self.assertEqual(len(watches._findings()), 80)

    def test_later_hides_it_until_then_or_until_it_gets_worse(self):
        self.check(found("a"), found("b"))
        a, b = self.get("a")["id"], self.get("b")["id"]
        for bad in (time.time() - 5, time.time() + 90 * 86400, "x", True):
            with self.assertRaises(ValueError):
                watches.set_later(a, bad)
        watches.set_later(a, time.time() + 3600)
        watches.set_later(b, time.time() + 3600)
        self.assertEqual((watches.open_findings(), len(watches.listing()["later"])), ([], 2))
        self.check(found("a"), found("b", "high"))
        self.assertEqual([f["key"] for f in watches.open_findings()], ["b"])
        with patch("cos.watches.time.time", return_value=time.time() + 3700):
            self.assertEqual(len(watches.open_findings()), 2)

    def test_findings_keep_their_id_when_their_watch_was_merged_into_another(self):
        self.check(found("API-1"))
        store = watches._findings()
        store["oldid"] = {**self.get("API-1", store), "id": "oldid", "key": "API-2"}
        watches._write("findings.json", store)
        self.assertEqual(self.check(found("api-2")), [])
        self.assertEqual(len(watches._findings()), 2)

    def test_its_follow_up_closes_and_opens_with_it(self):
        self.check(found("a", "high"))
        f = self.get("a")
        chief.finding_loops([f])
        state = lambda: loops.STORE.read()[loops._id(f"finding:{f['id']}")]["status"]  # noqa: E731
        self.assertEqual(state(), "open")
        watches.set_status(f["id"], "dismissed")
        self.assertEqual(state(), "closed")
        chief.finding_loops([f])
        self.assertEqual(state(), "open")

    # --- who hears about it

    def test_the_brief_has_three_at_most_and_no_low_ones(self):
        self.check(*[found(f"m{i}") for i in range(4)], found("h", "high"), found("l", "low"))
        text = brief._findings_summary()
        self.assertEqual(text.count("\n- ["), 3)
        self.assertLess(text.index("[high] T h"), text.index("[medium]"))
        self.assertNotIn("T l", text)
        for f in watches.open_findings():
            if f["severity"] != "low":
                watches.set_status(f["id"], "dismissed")
        self.assertIn("nothing that needs me", brief._findings_summary())

    def test_only_high_interrupts_the_owner_and_a_persons_own_watch_also_tells_medium(self):
        import app

        async def posted(watch, *rows):
            with patch.object(app, "post_markdown", new=AsyncMock()) as post, patch.object(app, "NOTIFY_CHANNEL", ""), \
                    patch.object(app, "NOTIFY_USER", "UOWNER"), patch.object(app.pause, "is_paused", return_value=False), \
                    patch.object(app.chief, "finding_loops"), patch.object(app.people, "is_owner", return_value=False), \
                    patch.object(app.people, "owner_id", return_value="UOWNER"):
                notify = app.watch_checked(None, asyncio.get_running_loop())
                await asyncio.to_thread(notify, watch, {"status": "done", "id": "r"}, list(rows))
                await asyncio.sleep(0.05)
                return [c.args[3] for c in post.call_args_list]
        high, mid, low = ({**found(s, s), "id": s} for s in ("high", "medium", "low"))
        self.assertEqual(asyncio.run(posted(W, mid, low)), [])
        said = asyncio.run(posted(W, high, mid))
        self.assertEqual(len(said), 1)
        self.assertNotIn("T medium", said[0])
        self.assertEqual(len(asyncio.run(posted({**W, "owner": "UOTHER"}, mid))), 1)

    def test_a_watch_that_goes_blind_says_so_once(self):
        import app

        async def posted(paused=False):
            with patch.object(app, "post_markdown", new=AsyncMock()) as post, patch.object(app, "NOTIFY_USER", "UOWNER"), \
                 patch.object(app.pause, "is_paused", return_value=paused), patch.object(app.chief, "finding_loops"):
                notify = app.watch_checked(None, asyncio.get_running_loop())
                await asyncio.to_thread(notify, W, {"status": "done", "id": "r", "watch_blind": "Billing was refused"}, [])
                await asyncio.sleep(0.05)
                return [c.args[3] for c in post.call_args_list]
        self.blind_check("Billing was refused")
        self.assertEqual(asyncio.run(posted(paused=True)), [])  # not said, so not counted as said
        (said,) = asyncio.run(posted())
        self.assertIn("can't see its data, so it can't warn you: Billing was refused", said)
        self.blind_check("Billing was refused")
        self.assertEqual(asyncio.run(posted()), [])
        self.blind_check("")  # it can see again
        self.blind_check("Billing was refused")
        self.assertEqual(len(asyncio.run(posted())), 1)


if __name__ == "__main__":
    unittest.main()
