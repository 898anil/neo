"""The owner's Slack tasks start as live agents; a closed or lost one reopens its conversation; a failed start still runs the task."""

import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")
os.environ.setdefault("SLACK_APP_TOKEN", "xapp-test")

import app  # noqa: E402
import commands  # noqa: E402
import sessions  # noqa: E402
from cos import people, task_notices  # noqa: E402
from cos.herdr import HerdrError  # noqa: E402
from cos.runner import Run  # noqa: E402
from tests.test_live_accounts import AJAY, OWNER, Base as LiveBase  # noqa: E402


class WantsLiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"NEO_OWNER_USER": OWNER, "NEO_PEOPLE_DIR": self.tmp.name, "NEO_SLACK_LIVE": "1"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def wants(self, text="fix it", entry=None, user=OWNER, **kw):
        return app.wants_live(commands.parse(text), entry, user, **kw)

    def test_the_owners_new_task_is_live(self):
        self.assertTrue(self.wants())
        self.assertTrue(self.wants("codex fix it"))

    def test_headless_can_be_asked_for_and_is_not_part_of_the_task(self):
        for text in ("headless: fix it", "headless claude fix it"):
            self.assertFalse(self.wants(text))
            self.assertEqual(commands.parse(text).prompt, "fix it")
        self.assertTrue(self.wants("headless chrome tests fail"))
        self.assertEqual(commands.parse("headless chrome tests fail").prompt, "headless chrome tests fail")
        self.assertEqual(commands.parse("run headless chrome").prompt, "run headless chrome")

    def test_other_people_and_voice_notes_stay_in_the_background(self):
        self.assertFalse(self.wants(user=AJAY))
        self.assertFalse(self.wants(spoken=True))
        self.assertTrue(self.wants("live fix it", user=AJAY))

    def test_a_thread_keeps_the_kind_of_session_it_has(self):
        mine = {"user": OWNER, "role": "full", "run_id": "r"}
        self.assertFalse(self.wants(entry={**mine, "runtime": "headless"}))
        self.assertTrue(self.wants(entry={**mine, "runtime": "herdr"}))
        self.assertFalse(self.wants("codex what do you think", entry={**mine, "runtime": "herdr"}))
        self.assertFalse(self.wants(entry={**mine, "runtime": "herdr", "user": AJAY}))

    def test_it_can_be_turned_off(self):
        with patch.dict(os.environ, {"NEO_SLACK_LIVE": "0"}):
            self.assertFalse(self.wants())


class MentionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"NEO_OWNER_USER": OWNER, "NEO_PEOPLE_DIR": self.tmp.name, "COS_HOME": self.tmp.name, "NEO_ACCOUNTS": "0"})
        self.env.start()
        self.client = MagicMock(chat_postMessage=AsyncMock(return_value={"ts": "9.9", "channel": "D1"}))
        self.start, self.headless = AsyncMock(return_value=True), AsyncMock(return_value=True)
        self.patches = [
            patch.object(sessions, "_STORE_PATH", Path(self.tmp.name) / "sessions.json"), patch.object(app, "ALLOWED_USER_IDS", set()),
            patch.object(app, "refusal", AsyncMock(return_value=None)), patch.object(app, "maybe_onboard", AsyncMock()),
            patch.object(app, "_react", AsyncMock()), patch.object(app, "_thread_transcript", AsyncMock(return_value="")),
            patch.object(app.intent, "likely", return_value=False), patch.object(app, "start_live", self.start),
            patch.object(app, "run_headless", self.headless), patch.dict(app.LIVE, clear=True)]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.env.stop()
        self.tmp.cleanup()

    async def say(self, text="fix it", thread=None):
        await app.handle_mention({"user": OWNER, "channel": "D1", "ts": "5.0", "text": text, **({"thread_ts": thread} if thread else {})}, self.client)

    async def test_a_task_goes_live(self):
        await self.say()
        self.assertTrue(self.start.await_args.kwargs["by_default"])
        self.headless.assert_not_awaited()

    async def test_a_failed_live_start_still_runs_the_task(self):
        self.start.return_value = False
        await self.say()
        self.headless.assert_awaited_once()
        self.assertIn("background", self.client.chat_postMessage.await_args.kwargs["text"])

    async def test_a_task_the_live_agent_may_have_had_is_not_run_twice(self):
        self.start.return_value = None
        await self.say()
        self.headless.assert_not_awaited()

    async def test_a_reply_from_the_dashboard_is_taken_up_in_the_thread(self):
        await sessions.set_thread("1.0", {"run_id": "r1", "runtime": "herdr", "user": OWNER, "role": "full"})
        with patch.object(app, "live_for", AsyncMock(return_value=None)):  # it was closed
            await app.reply_from_dashboard(self.client, {"slack_channel": "D1", "slack_thread": "1.0", "slack_user": OWNER}, "go on\nwith it")
            await asyncio.gather(*app.DASHBOARD_REPLIES)
        said = self.client.chat_postMessage.await_args_list[0].kwargs
        self.assertEqual((said["thread_ts"], said["text"]), ("1.0", f"<@{OWNER}> from the dashboard:\n> go on\n> with it"))
        self.start.assert_awaited_once()
        self.assertEqual(self.start.await_args.kwargs["entry"]["run_id"], "r1")

    async def test_headless_is_honoured_in_an_open_live_thread(self):
        await sessions.set_thread("1.0", {"run_id": "r1", "runtime": "herdr", "user": OWNER, "role": "full"})
        live = self.live("idle")
        await self.say("headless: count the files", "1.0")
        live.irun.send.assert_not_called()
        self.headless.assert_awaited_once()

    async def test_after_a_reboot_herdr_gets_a_moment_to_bring_the_agent_back(self):
        live = self.live("idle")
        live.irun.status.side_effect = [HerdrError("server_not_running", "x"), "closed", "idle"]
        with patch.object(app.asyncio, "sleep", AsyncMock()):
            self.assertTrue(await app.live_is_open("1.0", live))
        live.irun.herdr.ensure_server.assert_called_once()

    async def test_a_colleagues_result_waits_for_an_approval_instead_of_being_lost(self):
        live = self.live("blocked")
        live.irun.status.side_effect = ["blocked", "blocked", "idle"]
        freed = []
        app.BUSY.add("1.0")
        try:
            with patch.object(app.asyncio, "sleep", AsyncMock(side_effect=lambda _s: freed.append("1.0" not in app.BUSY))), \
                 patch.object(app.inbox, "note", return_value=("", [])):
                await app.send_live_when_free(live, "D1", "1.0", "the result", OWNER)
            self.assertIn("1.0", app.BUSY)
        finally:
            app.BUSY.discard("1.0")
        self.assertEqual(freed, [True, True])
        live.irun.send.assert_called_once_with("the result")

    async def test_an_answer_that_landed_while_neo_restarted_is_posted(self):
        thread = app.LiveThread(self.client, "D1", "1.0")
        thread.irun = MagicMock()
        thread.irun.run.meta.return_value = {"engine": "claude", "id": "20261229-000000-abcdef"}
        reporter = MagicMock(post=AsyncMock(), finish=AsyncMock(), say=AsyncMock(), update=AsyncMock())
        event = {"kind": "status", "title": "idle", "body": "", "data": {"status": "idle", "previous": "working", "turn_completed": True, "last_text": "All done."}}
        with patch.object(app, "Reporter", return_value=reporter):
            await thread._handle(event)
            reporter.say.assert_not_awaited()
            event["data"]["picked_up"] = True
            await thread._handle(event)
        reporter.say.assert_awaited_once_with("All done.")
        thread.task.cancel()

    async def test_a_live_start_someone_asked_for_does_not_fall_back(self):
        self.start.return_value = False
        await self.say("live fix it")
        self.headless.assert_not_awaited()

    def live(self, status):
        irun = MagicMock(alive=True)
        irun.status.return_value, irun.run.id = status, "r1"
        live = SimpleNamespace(irun=irun, task=MagicMock())
        app.LIVE["1.0"] = live
        return live

    async def test_a_reply_goes_to_the_open_agent_with_messages_from_other_neos(self):
        entry = {"run_id": "r1", "runtime": "herdr", "user": OWNER, "role": "full"}
        await sessions.set_thread("1.0", entry)
        live = self.live("idle")
        with patch.object(app.inbox, "note", return_value=("note from a colleague", ["m1"])), patch.object(app.inbox, "mark") as mark:
            await self.say("and then?", "1.0")
        self.assertEqual(live.irun.send.call_args.args[0], "and then?\n\nnote from a colleague")
        mark.assert_called_once_with(["m1"], "r1")
        self.start.assert_not_awaited()

    async def test_a_reply_after_the_terminal_was_lost_reopens_the_conversation(self):
        entry = {"run_id": "r1", "runtime": "herdr", "user": OWNER, "role": "full"}
        await sessions.set_thread("1.0", entry)
        live = self.live("closed")
        await self.say("carry on", "1.0")
        live.irun.send.assert_not_called()
        live.irun.run.update_meta.assert_called_with(status="closed", closed_by="lost")
        self.assertEqual(self.start.await_args.kwargs["entry"], entry)

    async def test_the_reopened_agent_gets_the_same_session_only_in_the_same_account(self):
        run = Run.create("claude", "x", self.tmp.name, "full", source="slack", runtime="herdr", extra={"account": "neo-a"})
        run.update_meta(session_id="s-1")
        entry = {"run_id": run.id, "runtime": "herdr", "user": OWNER, "role": "full"}
        self.assertEqual(app._resume_live(entry, "claude", "neo-a", OWNER), ("--resume", "s-1"))
        for args in ((entry, "codex", "neo-a", OWNER), (entry, "claude", None, OWNER), (entry, "claude", "neo-a", AJAY), (None, "claude", None, OWNER),
                     ({**entry, "run_id": "20260101-000000-abcdef"}, "claude", "neo-a", OWNER)):
            self.assertEqual(app._resume_live(*args), ())


class SchedulerTest(unittest.IsolatedAsyncioTestCase):
    async def test_a_notice_is_marked_only_once_posted_and_waits_out_a_pause(self):
        client = MagicMock(chat_postMessage=AsyncMock(side_effect=RuntimeError("slack is down")))
        notice = {"run_id": "r", "ledger": "k", "at": 1.0, "text": "Failed"}
        with patch.object(app, "NOTIFY_USER", OWNER), patch.object(app, "NOTIFY_ENABLED", True), patch.object(app, "NOTIFY_CHANNEL", None), \
             patch.object(task_notices, "due", return_value=[notice]), patch.object(task_notices, "mark_told") as told, \
             patch.object(app.pause, "is_paused", return_value=False) as paused:
            await app.tell_unfinished(client)
            told.assert_not_called()
            client.chat_postMessage = AsyncMock()
            await app.tell_unfinished(client)
            self.assertEqual(client.chat_postMessage.await_args.kwargs["channel"], OWNER)
            told.assert_called_once_with([notice])
            paused.return_value = True
            client.chat_postMessage.reset_mock()
            await app.tell_unfinished(client)
            client.chat_postMessage.assert_not_awaited()

    async def test_an_idle_live_task_is_closed_unless_a_message_is_being_handled(self):
        live = SimpleNamespace(irun=MagicMock())
        live.irun.run.id = "r1"
        live.irun.status.return_value = "idle"
        meta = {"id": "r1", "slack_thread": "1.0", "slack_channel": "D1"}
        with patch.object(task_notices, "idle_live", return_value=[meta]), patch.object(app, "live_for", AsyncMock(return_value=live)):
            with patch.object(app, "BUSY", {"1.0"}):
                await app.close_idle_live(MagicMock())
            live.irun.close_if_idle.assert_not_called()
            live.irun.close_if_idle.side_effect = lambda _m: self.assertIn("1.0", app.BUSY)
            await app.close_idle_live(MagicMock())
            live.irun.close_if_idle.assert_called_once_with(meta)
            self.assertNotIn("1.0", app.BUSY)


class LiveRecordTest(LiveBase):
    """What a live run's record says, against the fake herdr and neo-run's own transcript copier."""

    def transcript(self, *rows):
        with (self.state / "source.jsonl").open("a") as fh:
            for kind, text, at in rows:
                content = text if kind == "user" else [{"type": "text", "text": text}]
                fh.write(json.dumps({"type": kind, "timestamp": datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z"),
                                     "message": {"role": kind, "content": content}}) + "\n")

    def go(self, irun, status):
        (self.state / "status").write_text(status)
        self.wait_for(lambda: irun.run.meta().get("agent_status") == status, what=status)

    def test_the_closing_status_line_is_recorded_and_cleared_by_the_next_message(self):
        irun = self.start(OWNER)
        self.go(irun, "working")
        self.transcript(("assistant", "Two ways.\n\nStatus: needs-you — pick A or B", time.time()))
        self.go(irun, "idle")
        self.assertEqual(irun.run.meta()["conclusion"], {"state": "needs-you", "line": "pick A or B"})
        irun.send("A")
        self.assertIsNone(irun.run.meta()["conclusion"])

    def test_closing_says_who_did_it(self):
        events = []
        irun = self.start(OWNER, events=events)
        irun.close("idle")
        self.assertEqual((irun.run.meta()["status"], irun.run.meta()["closed_by"]), ("closed", "idle"))
        self.assertEqual(events[-1]["data"], {"status": "closed", "by": "idle"})

    def test_an_idle_agent_is_closed_only_if_nothing_happened_since(self):
        irun = self.start(OWNER)
        self.go(irun, "working")
        self.go(irun, "idle")
        self.wait_for(lambda: irun.run.meta()["status"] == "waiting", what="waiting")
        seen = irun.run.meta()
        irun.run.update_meta(turns=9)
        self.assertFalse(irun.close_if_idle(seen))
        seen = irun.run.meta()
        (self.state / "status").write_text("working")  # typed in the dashboard a moment ago
        self.assertFalse(irun.close_if_idle(seen))
        self.assertNotEqual(irun.run.meta()["status"], "closed")

    def broken_start(self, code, closes=True):
        from cos.herdr import Herdr

        real = Herdr.prompt

        def prompt(herdr, name, text):
            real(herdr, name, text)
            raise HerdrError(code, "x")

        def closed(_herdr, _workspace):
            if closes:
                (self.state / "status").write_text("gone")

        with patch.object(Herdr, "prompt", prompt), patch.object(Herdr, "close_workspace", closed), \
             patch.object(self.interactive.InteractiveRun, "_landed", return_value=False), self.assertRaises(HerdrError) as caught:
            self.start(OWNER, extra={"auto_live": True})
        from cos.runner import list_runs
        return caught.exception.maybe_started, list_runs(1)[0]

    def test_a_refused_task_may_run_elsewhere_and_leaves_no_trace_in_the_list(self):
        from cos import tasks

        maybe, meta = self.broken_start("agent_blocked")
        self.assertFalse(maybe)
        self.assertFalse(tasks.is_task(meta))

    def test_a_task_the_agent_may_have_must_not_run_again(self):
        self.assertTrue(self.broken_start("agent_blocked", closes=False)[0])  # still there after closing it

    def test_when_herdr_does_not_say_the_agent_itself_is_asked(self):
        from cos.herdr import Herdr

        real = Herdr.prompt

        def prompt(herdr, name, text):
            real(herdr, name, text)
            raise HerdrError("timeout", "x")

        with patch.object(Herdr, "prompt", prompt):
            irun = self.start(OWNER)  # it landed: this start is a success
        self.assertEqual(irun.run.meta()["turns"], 1)

    def test_a_turn_that_ended_while_neo_was_away_is_reported_on_return(self):
        irun = self.start(OWNER)
        self.go(irun, "working")
        irun.stop_watching()
        irun._thread.join(timeout=3)
        self.transcript(("assistant", "Finished.\n\nStatus: needs-you — merge it", time.time()))
        (self.state / "status").write_text("idle")
        events = []
        again = self.interactive.InteractiveRun.attach(irun.run.id, None, events.append)
        self.runs.append(again)
        self.wait_for(lambda: any((e.get("data") or {}).get("picked_up") for e in events), what="the answer")
        data = events[-1]["data"]
        self.assertTrue(data["turn_completed"] and "Finished." in data["last_text"])
        self.assertEqual(again.run.meta()["conclusion"]["state"], "needs-you")

    def test_a_reopened_conversation_does_not_replay_what_was_said_before(self):
        from cos.herdr import Herdr

        old = time.time() - 3600
        self.transcript(("user", "the old question", old), ("assistant", "the old answer", old))
        events = []
        irun = self.interactive.InteractiveRun.start(
            "claude", "unused", str(self.work / "app"), "slack-1", "slack", {"slack_user": OWNER}, Herdr("testsess"), events.append,
            ("--resume", "11111111-1111-1111-1111-111111111111"), None, lambda run_id: f"carry on ({run_id})")
        self.runs.append(irun)
        self.transcript(("assistant", "the new answer", time.time() + 1))
        self.wait_for(lambda: any("the new answer" in (e.get("body") or "") for e in events), what="the new answer")
        said = [e.get("body") for e in events if e["kind"] in ("prompt", "text")]
        self.assertEqual(said, [f"carry on ({irun.run.id})", "the new answer"])
        spec = json.loads((self.state / "spec.json").read_text())
        self.assertIn("--resume", spec["argv"])
        self.assertNotIn("--session-id", spec["argv"])


if __name__ == "__main__":
    unittest.main()
