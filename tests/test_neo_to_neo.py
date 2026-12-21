"""One neo hands something to another and it really arrives: messages and files are kept for the person they are for,
blocked work says so, a hidden line doesn't hide the rest, trouble is told in the thread, and results come back to it."""

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")

import app  # noqa: E402
import sessions  # noqa: E402
from cos import a2a_files, broker, inbox, people, pulse  # noqa: E402
from cos.runner import Run  # noqa: E402
from tests.test_broker import AJAY, OWNER, TRIED, YOSH, Base  # noqa: E402

KEY = "ghp_" + "a1" * 18


def given(user, run_id, channel, thread):
    """A run's turn: what it is given, read once it started."""
    text, ids = inbox.note(user, run_id, channel, thread)
    inbox.mark(ids, run_id)
    return text


class Case(Base):
    def send_file(self, run, name="logins.json", data=b'{"demo": "x"}'):
        return a2a_files.stage(run.id, name, data)["id"]

    def work(self, text, status="done", task="t1", conclusion=None, **row):
        """A finished piece of work of OWNER's neo for AJAY, with this final reply."""
        run = self.run_of(OWNER, kind="a2a-work")
        (run.dir / "raw.jsonl").write_text(json.dumps({"type": "result", "result": text}) + "\n")
        broker._set_task(task, **{"id": task, "asker": AJAY, "target": OWNER, "request": "build it", "status": "working", "run": run.id,
                                  "created": "1", "at": ["C1", "1.1"], **row})
        return broker.finish(task, {"id": run.id, "status": status, "conclusion": conclusion})


class DeliveryTest(Case):
    def test_a_message_and_its_file_are_kept_for_the_person(self):
        run = self.run_of(OWNER)
        out = broker.tell(run.id, "The workspace is ready.", "yosh", [self.send_file(run)])
        self.assertEqual(out["status"], "delivered")
        self.assertNotIn("received", out["text"].lower())
        note = given(YOSH, self.run_of(YOSH).id, "C9", "9.9")
        self.assertIn("The workspace is ready.", note)
        self.assertIn("logins.json", note)
        self.assertEqual(inbox.file(YOSH, out["message"], 0), ("logins.json", b'{"demo": "x"}'))
        self.assertIsNone(inbox.file(AJAY, out["message"], 0))
        self.assertIn(YOSH, [o["user"] for o in broker.take_outbox()])  # and they are told in Slack

    def test_it_is_given_once_and_the_sender_can_see_that_it_was_read(self):
        run = self.run_of(OWNER)
        sent = broker.tell(run.id, "Ready.", "yosh")["message"]
        self.assertIn("not read", broker.status(run.id, sent)["text"])
        reader = self.run_of(YOSH)
        self.assertTrue(given(YOSH, reader.id, "C9", "9.9"))
        self.assertEqual(given(YOSH, reader.id, "C9", "9.9"), "")
        self.assertIn("read by", broker.status(run.id, sent)["text"])
        self.assertIn("Ready.", inbox.listing(YOSH))  # still there for later
        self.assertNotIn("Ready.", broker.status(self.run_of(AJAY).id, sent)["text"])

    def test_the_thread_it_was_sent_from_gets_it_even_if_another_thread_saw_it_first(self):
        run = self.run_of(OWNER, slack_channel="C1", slack_thread="1.1")
        broker.tell(run.id, "Ready.", "yosh")
        self.assertTrue(given(YOSH, self.run_of(YOSH).id, "C9", "9.9"))
        self.assertTrue(given(YOSH, self.run_of(YOSH).id, "C1", "1.1"))
        self.assertEqual(given(YOSH, self.run_of(YOSH).id, "C8", "8.8"), "")

    def test_a_credential_never_goes_unless_its_owner_allowed_it(self):
        run = self.run_of(OWNER)
        out = broker.tell(run.id, f"use {KEY}", "yosh")
        self.assertEqual(out["status"], "refused")
        self.assertEqual(given(YOSH, run.id, "C1", "1.1"), "")
        self.assertEqual(broker.tell(run.id, "password: Demo-pass-2041", "yosh")["status"], "refused")
        broker.set_stage_logins(OWNER, [YOSH])
        self.assertEqual(broker.tell(run.id, "password: Demo-pass-2041", "yosh")["status"], "delivered")
        self.assertEqual(broker.tell(run.id, f"use {KEY}", "yosh")["status"], "refused")

    def test_a_run_answering_someone_else_can_neither_send_nor_read(self):
        helper = self.run_of(OWNER, kind="a2a-answer")
        self.assertEqual(broker.tell(helper.id, "hi there", "yosh")["status"], "refused")
        self.assertEqual(broker.read_inbox(helper.id)["status"], "refused")
        helper = self.run_of(OWNER, kind="a2a-work")
        self.assertEqual(broker.read_inbox(helper.id)["status"], "refused")

    def test_it_must_name_someone(self):
        self.assertEqual(broker.tell(self.run_of(OWNER).id, "hi", None)["status"], "refused")
        self.assertIn("has no neo yet", broker.tell(self.run_of(OWNER).id, "hi", "zed")["text"])

    def test_a_notice_sent_as_a_question_is_kept_not_thrown_away(self):
        run = self.run_of(OWNER)
        ids = [self.send_file(run)]
        with patch.object(broker, "answer", return_value={"decision": "pass_on", "answer": "", "reason": "a handover", "run": "r"}):
            out = broker.ask(run.id, "Here are the logins you asked for.", TRIED, "yosh", files=ids)
        self.assertEqual(out["status"], "delivered")
        message = inbox.messages(YOSH)[0]
        self.assertEqual(inbox.file(YOSH, message["id"], 0)[1], b'{"demo": "x"}')

    def test_files_of_an_answered_question_still_go(self):
        run = self.run_of(OWNER)
        with patch.object(broker, "answer", return_value={"decision": "answer", "answer": "fine", "reason": "", "run": "r"}):
            broker.ask(run.id, "what does it say?", TRIED, "yosh", files=[self.send_file(run)])
        self.assertEqual(list((self.dir / "a2a-files").glob("f*")), [])


    def test_listing_marks_only_what_it_shows(self):
        for i in range(inbox.LISTED + 3):
            inbox.add(OWNER, YOSH, f"message {i}")
        self.assertIn("3 older", inbox.listing(YOSH, run_id="r"))
        self.assertEqual(sum(not m["read"] for m in inbox.messages(YOSH)), 3)


class ContextTest(Case):
    def test_an_answering_run_knows_what_its_neo_did_for_them(self):
        self.work("The workspace is at stage. Status: done — built")
        asking = self.run_of(AJAY)
        known = broker.known(AJAY, OWNER, asking.meta(), [AJAY])
        self.assertIn("The workspace is at stage", known)
        self.assertNotIn("at stage", broker.known(YOSH, OWNER, asking.meta(), [YOSH]))
        self.assertEqual(broker.known(AJAY, OWNER, asking.meta(), [YOSH, AJAY]), "")  # may reach a third person

    def test_it_sees_its_own_neos_work_in_the_same_thread(self):
        mine = self.run_of(OWNER)
        (mine.dir / "raw.jsonl").write_text(json.dumps({"type": "result", "result": "Built 4 dashboards."}) + "\n")
        mine.update_meta(status="done")
        self.assertIn("Built 4 dashboards.", broker.known(AJAY, OWNER, self.run_of(AJAY).meta(), [AJAY]))
        self.assertNotIn("dashboards", broker.known(AJAY, OWNER, self.run_of(AJAY, slack_thread="2.2").meta(), [AJAY]))

    def test_a_question_that_needs_more_access_becomes_work(self):
        run = self.run_of(AJAY)
        with patch.object(broker, "answer", return_value={"decision": "work", "answer": "", "reason": "can't see it here", "run": "r"}), \
                patch.object(broker, "decide", return_value={"decision": "accept", "plan": "look it up", "reason": ""}) as decide, \
                patch.object(broker, "start_work") as start:
            out = broker.ask(run.id, "what are the demo logins?", TRIED, "anil")
        self.assertEqual(out["status"], "working")
        decide.assert_called_once()  # the same yes or no as any other work
        self.assertEqual(start.call_args.args[1]["request"], "what are the demo logins?")

    def test_not_for_someone_who_may_only_read(self):
        people.save(AJAY, OWNER, role="read-only")
        run = self.run_of(AJAY, role="read-only")
        with patch.object(broker, "answer", return_value={"decision": "work", "answer": "", "reason": "x", "run": "r"}), \
                patch.object(broker, "start_work") as start:
            self.assertEqual(broker.ask(run.id, "what are the demo logins?", TRIED, "anil")["status"], "pending")
        start.assert_not_called()


class OutcomeTest(Case):
    def test_work_that_got_stuck_is_not_done(self):
        for said, status in (("Not built.\nStatus: blocked — I can't reach stage", "blocked"),
                             ("Half.\nStatus: needs-you — approve the login", "blocked"),
                             ("Broke.\nStatus: failed — 48 of 48 timed out", "failed"),
                             ("Built.\nStatus: done — all of it", "done"), ("Built.", "done")):
            self.assertEqual(self.work(said)["status"], status, said)
            out = broker.take_outbox()
            told = next(o for o in out if o["user"] == AJAY)
            self.assertEqual(":white_check_mark:" in told["text"], status == "done", said)
        self.assertIn("didn't say whether", told["text"])  # no Status line: the asker should check

    def test_neos_are_told_to_say_how_it_ended(self):
        with patch.object(threading.Thread, "start"):
            broker.start_work("t1", {"id": "t1", "asker": AJAY, "target": OWNER, "request": "x", "via": [AJAY]})
        meta = Run(broker._task("t1")["run"]).meta()
        self.assertTrue(meta["conclude"])
        self.assertIn("Status:", meta["prompt"])

    def test_the_result_is_reported_once(self):
        row = self.work("Built.\nStatus: done — built")
        broker.take_outbox()
        broker.finish("t1", {"id": row["run"], "status": "done"})  # recover() saw the same ending
        self.assertEqual(broker.take_outbox(), [])

    def test_a_credential_hides_its_line_not_the_report(self):
        row = self.work(f"Not built: stage is unreachable.\ntoken is {KEY}\nAnil must connect stage.\nStatus: blocked — no stage access")
        self.assertEqual(row["status"], "blocked")
        self.assertIn("stage is unreachable", row["result"])
        self.assertIn("Anil must connect stage", row["result"])
        self.assertNotIn(KEY, row["result"])
        out = broker.take_outbox()
        self.assertNotIn(KEY, json.dumps([o for o in out if o["user"] == AJAY]))
        self.assertIn(KEY, next(o for o in out if o.get("buttons"))["draft"])

    def test_one_full_of_them_keeps_only_how_it_ended(self):
        rows = "\n".join(f"user{i} / password: Secret-{i}-word" for i in range(6))
        row = self.work(f"Here they are, Hunter-two-{7}:\n{rows}\nStatus: done — six logins made")
        self.assertNotIn("Secret-", row["result"])
        self.assertNotIn("Hunter-two", row["result"])
        self.assertIn("six logins made", row["result"])
        key = "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"
        self.assertNotIn("MIIabc", self.work(f"ok\n{key}\nStatus: done — key made", task="t2")["result"])

    def test_what_the_owner_releases_reaches_the_task_and_the_neo(self):
        self.work(f"a\ntoken is {KEY}\nStatus: done — made")
        broker.take_outbox()
        broker.resolve("t1", OWNER, True)
        self.assertIn(KEY, broker._task("t1")["result"])
        out = broker.take_outbox()
        self.assertTrue(any(o["user"] == AJAY and o.get("followup") and o["task"] == "t1" for o in out))

    def test_a_released_answer_reaches_the_neo_that_asked(self):
        run = self.run_of(AJAY)
        with patch.object(broker, "answer", return_value={"decision": "ask_owner", "answer": "it is Tuesday", "reason": "", "run": "r"}):
            broker.ask(run.id, "which day?", TRIED, "anil")
        broker.resolve(broker.take_outbox()[0]["request"], OWNER, True)
        self.assertIn("it is Tuesday", given(AJAY, run.id, "C1", "1.1"))

    def test_a_no_says_why(self):
        run = self.run_of(AJAY)
        with patch.object(broker, "decide", return_value={"decision": "deny", "plan": "", "reason": "prod is off limits"}):
            out = broker.delegate(run.id, "drop the table", TRIED, "anil")
        self.assertIn("prod is off limits", broker._task(out["task"])["result"])

    def test_links_and_checksums_are_not_credentials(self):
        doc = "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789AbCdEfG/edit"
        self.assertIsNone(broker.screen(f"plan: {doc}"))
        self.assertIsNone(broker.screen("part00 sha256: `" + "0f" * 32 + "`"))
        self.assertIsNone(broker.screen("0f" * 32 + "  film.mp4"))
        for line in ("The encryption key (32 bytes, hex) is ", "checksum ok. Signing key ", "signing key, sha256: ", "32 bytes: "):
            self.assertIsNotNone(broker.screen(line + "0f" * 32), line)
        self.assertIsNotNone(broker.screen("session " + "0f" * 32))
        self.assertIsNotNone(broker.screen("https://evil.example/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789AbCdEfG"))
        self.assertIsNotNone(broker.screen(f"{doc}?token={KEY}"))

    def test_a_later_update_corrects_the_task(self):
        self.work("No.\nStatus: blocked — no stage")
        broker.take_outbox()
        run = self.run_of(OWNER)
        out = broker.tell(run.id, "Built it after all.\nStatus: done — workspace is up", None, task="t1")
        self.assertEqual(out["status"], "delivered")
        self.assertEqual(broker._task("t1")["status"], "done")
        self.assertIn("Built it after all", broker._task("t1")["result"])
        self.assertTrue(any(o.get("followup") and o["user"] == AJAY for o in broker.take_outbox()))
        self.assertEqual(broker.tell(self.run_of(YOSH).id, "Status: done — mine now", None, task="t1")["status"], "refused")


    def test_a_correction_retires_the_held_report(self):
        self.work(f"No.\ntoken is {KEY}\nStatus: blocked — no stage")
        broker.tell(self.run_of(OWNER).id, "Built.\nStatus: done — up", None, task="t1")
        self.assertIsNone(broker.resolve("t1", OWNER, True))
        self.assertIn("Built.", broker._task("t1")["result"])


class SayTest(Case):
    def test_a_run_can_say_something_in_its_thread_while_it_works(self):
        run = self.run_of(OWNER)
        self.assertEqual(broker.say(run.meta(), "Stage is timing out; trying again."), "")
        item = broker.take_outbox()[0]
        self.assertEqual((item["channel"], item["thread"], item["user"]), ("C1", "1.1", OWNER))

    def test_work_for_someone_speaks_in_the_thread_that_asked(self):
        broker._set_task("t1", id="t1", asker=AJAY, target=OWNER, request="x", status="working", at=["C7", "7.7"], created="1")
        run = self.run_of(OWNER, kind="a2a-work", a2a_task="t1", slack_channel=None, slack_thread=None)
        run.update_meta(source="a2a", a2a_chain={"root": "r0", "via": [AJAY]})
        self.assertEqual(broker.say(run.meta(), "Stage is down <!channel>"), "")
        item = broker.take_outbox()[0]
        self.assertEqual((item["channel"], item["thread"]), ("C7", "7.7"))
        self.assertNotIn("<!channel>", item["text"])
        self.assertIn("Stage is down", broker.tasks_text(AJAY))

    def test_never_a_credential_nor_without_end_nor_from_an_answer(self):
        broker.set_stage_logins(OWNER, [AJAY])
        run = self.run_of(OWNER)
        self.assertTrue(broker.say(run.meta(), "password: Demo-pass-2041"))
        self.assertTrue(broker.say(self.run_of(OWNER, kind="a2a-answer").meta(), "hello"))
        said = [broker.say(Run(run.id).meta(), f"step {i}") for i in range(broker.SAYS_PER_TURN + 1)]
        self.assertEqual([bool(s) for s in said], [False] * broker.SAYS_PER_TURN + [True])


def event(kind, ago, title="Bash: agents.py", turn=1, body="x"):
    at = datetime.now(timezone.utc) - timedelta(seconds=ago)
    return {"ts": at.isoformat(timespec="milliseconds"), "turn": turn, "kind": kind, "title": title, "body": body}


class PulseTest(unittest.TestCase):
    def test_a_long_silence_is_trouble(self):
        self.assertIsNone(pulse.trouble([event("tool_call", 60)], 1))
        kind, text = pulse.trouble([event("tool_call", 400)], 1)
        self.assertEqual(kind, "quiet")
        self.assertIn("Bash", text)
        self.assertNotIn("hunter2", pulse.trouble([event("tool_call", 400, "Bash", body="PGPASSWORD=hunter2 psql")], 1)[1])
        self.assertIn("6 min", text)

    def test_waiting_for_another_neo_is_not(self):
        self.assertIsNone(pulse.trouble([event("tool_call", 500, "Bash", body="neo-ask --wait t1")], 1))

    def test_so_are_failures_one_after_another(self):
        fails = [event("tool_result", 100 - i, "Tool error") for i in range(5)]
        self.assertEqual(pulse.trouble(fails, 1)[0], "errors")
        mixed = [event("tool_result", 100 - i, "Tool error" if i % 2 else "Tool output") for i in range(8)]
        self.assertIsNone(pulse.trouble(mixed, 1))

    def test_an_answered_turn_or_an_older_one_is_not(self):
        self.assertIsNone(pulse.trouble([event("tool_call", 900), event("result", 800)], 1))
        self.assertIsNone(pulse.trouble([event("tool_call", 900)], 2))

    def test_it_is_told_less_and_less_often(self):
        told = pulse.Told()
        now = time.time()
        times = [m for m in range(0, 121) if told.due("r", "quiet", now + m * 60)]
        self.assertLessEqual(len(times), 5)
        self.assertEqual(times[0], 0)
        self.assertTrue(told.due("r2", "quiet", now))


class FakeClient:
    def __init__(self):
        self.posts = []

    async def chat_postMessage(self, **kwargs):
        self.posts.append(kwargs)
        return {"ts": f"9.{len(self.posts)}", "channel": "D" + kwargs["channel"][1:] if kwargs["channel"][:1] == "U" else kwargs["channel"]}


class ThreadTest(Case):
    def setUp(self):
        super().setUp()
        for p in (patch.object(sessions, "_STORE_PATH", self.dir / "sessions.json"), patch.object(app, "may_use", AsyncMock(return_value=True))):
            p.start()
            self.addCleanup(p.stop)
        app.BUSY.clear(), app.HEADLESS.clear(), app.ANSWERED.clear()

    def follow(self, session_user=AJAY, before=None):
        client = FakeClient()

        async def go():
            await sessions.set_thread("1.1", {"run_id": "r", "engine": "claude", "runtime": "headless", "user": session_user, "role": "full"})
            if before:
                before()
            await app.delegated_done(client, {"user": AJAY, "task": "t1", "text": "the whole result", "followup": True})
        with patch.object(app, "run_headless", AsyncMock(return_value=True)) as headless:
            asyncio.run(go())
        return client, headless

    def test_a_result_goes_on_in_the_thread_that_asked(self):
        self.work("Built.\nStatus: done — built")
        client, headless = self.follow()
        headless.assert_awaited_once()
        self.assertEqual(headless.call_args.args[1:3], ("C1", "1.1"))
        self.assertEqual(headless.call_args.args[3]["run_id"], "r")  # the session that asked
        self.assertEqual([p["channel"] for p in client.posts], [AJAY])  # the whole of it stays private
        self.assertEqual(app.BUSY, set())

    def test_it_waits_for_the_thread_to_be_free(self):
        self.work("Built.\nStatus: done — built")

        async def soon(_seconds):
            app.BUSY.discard("1.1")
        with patch.object(app.asyncio, "sleep", soon):
            _, headless = self.follow(before=lambda: app.BUSY.add("1.1"))
        self.assertEqual(headless.call_args.args[1:3], ("C1", "1.1"))

    def test_without_a_session_there_it_goes_by_dm(self):
        self.work("Built.\nStatus: done — built", at=None)
        _, headless = self.follow()
        self.assertTrue(headless.call_args.args[1].startswith("D"))

    def test_a_result_through_another_neo_still_gets_its_turn(self):
        helper = self.run_of(OWNER, kind="a2a-work")
        helper.update_meta(status="done")
        self.work("Built.\nStatus: done — built", asker=OWNER, target=YOSH, via=[AJAY, OWNER], asker_run=helper.id)
        self.assertEqual([o["user"] for o in broker.take_outbox() if o.get("followup")], [AJAY])
        _, headless = self.follow()
        headless.assert_awaited_once()
        self.assertEqual(headless.call_args.args[1:3], ("C1", "1.1"))

    def test_a_dm_thread_that_stays_busy_is_left_alone(self):
        self.work("Built.\nStatus: done — built", at=["D1", "1.1"])
        with patch.object(app, "THREAD_WAIT_SECONDS", -1), patch.object(app, "post_markdown", AsyncMock()):
            _, headless = self.follow(before=lambda: app.BUSY.add("1.1"))
        self.assertNotEqual(headless.call_args.args[2], "1.1")
        self.assertIn("1.1", app.BUSY)  # still the other run's

    def test_a_restart_while_it_waits_loses_nothing(self):
        self.work("Built.\nStatus: done — built")
        broker.take_outbox()

        async def stopped(_thread):
            raise asyncio.CancelledError
        with patch.object(app, "_claim_thread", stopped), self.assertRaises(asyncio.CancelledError):
            self.follow()
        self.assertEqual(broker.requeue_followups(), 1)
        item = broker.take_outbox()[0]
        client = FakeClient()
        with patch.object(app, "run_headless", AsyncMock()) as headless:
            asyncio.run(app.delegated_done(client, item))
        headless.assert_awaited_once()
        self.assertEqual(client.posts, [])  # told once already
        self.assertEqual(broker.requeue_followups(), 0)

    def test_the_watch_tells_the_asking_thread(self):
        run = self.run_of(OWNER, kind="a2a-work")
        run.update_meta(status="running", turns=1)
        (run.dir / "events.jsonl").write_text(json.dumps(event("tool_call", 900, "Bash: secret-host.example")) + "\n")
        broker._set_task("t1", id="t1", asker=AJAY, target=OWNER, request="x", status="working", run=run.id, at=["C1", "1.1"], created="1",
                         started=datetime.now().isoformat(timespec="seconds"))
        client = FakeClient()
        with patch.object(app, "TOLD", pulse.Told()):
            asyncio.run(app.tell_trouble(client))
            asyncio.run(app.tell_trouble(client))
        self.assertEqual([(p["channel"], p["thread_ts"]) for p in client.posts], [("C1", "1.1")])
        self.assertIn("t1", client.posts[0]["text"])
        self.assertNotIn("secret-host", client.posts[0]["text"])  # someone else's screen

    def test_a_run_followed_after_a_restart_holds_its_thread(self):
        run = self.run_of(OWNER)
        run.update_meta(status="running", turns=1, pid=os.getpid())
        (run.dir / "events.jsonl").write_text("")

        async def go():
            with patch.object(app, "post_markdown", AsyncMock()), patch.object(app, "_ADOPT_POLL_SECONDS", 0.05):
                tasks = await app.finish_adopted_slack_runs(FakeClient())
                await asyncio.sleep(0.1)
                held = app.HEADLESS.get("1.1")
                self.assertIsNotNone(held)
                self.assertEqual(held.id, run.id)
                self.assertNotIn("1.1", app.ANSWERED)
                run.append_event({"kind": "result", "title": "Final result", "body": "ok", "data": {}}, 1)
                await asyncio.sleep(0.2)
                self.assertIn("1.1", app.ANSWERED)  # the next message may take over
                run.update_meta(status="done")
                await asyncio.gather(*tasks)
        asyncio.run(go())
        self.assertNotIn("1.1", app.HEADLESS)
        self.assertNotIn("1.1", app.ANSWERED)


class ToolTest(Case):
    """The real neo-ask and neo-slack, through neo's real server."""

    def setUp(self):
        super().setUp()
        from cos import server
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        linux = patch.object(server, "LINUX", False)
        linux.start()
        self.addCleanup(linux.stop)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def tool(self, name, run, *args):
        run.update_meta(status="running")
        home = self.dir / f"home-{run.meta()['slack_user']}"
        home.mkdir(exist_ok=True)
        env = {"PATH": os.environ["PATH"], "HOME": str(home), "NEO_RUN_ID": run.id, "NEO_A2A_TOKEN": broker.token(run.id),
               "NEO_A2A_URL": f"http://127.0.0.1:{self.server.server_address[1]}"}
        return subprocess.run([sys.executable, str(ROOT / "deploy/linux" / name), *args], env=env, capture_output=True, text=True, timeout=60), home

    def test_a_file_one_neo_sends_is_on_the_others_disk(self):
        doc = self.dir / "logins.json"
        doc.write_text('{"demo": "x"}')
        out, _ = self.tool("neo-ask", self.run_of(OWNER), "--tell", "--to", "yosh", "--file", str(doc), "Here are the logins")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        message = inbox.messages(YOSH)[0]["id"]
        out, home = self.tool("neo-ask", self.run_of(YOSH), "--inbox")
        self.assertIn("Here are the logins", out.stdout)
        out, home = self.tool("neo-ask", self.run_of(YOSH), "--inbox", message)
        saved = home / "neo-inbox" / message / "logins.json"
        self.assertIn(str(saved), out.stdout)
        self.assertEqual(saved.read_text(), '{"demo": "x"}')
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertTrue(inbox.messages(YOSH)[0]["fetched"])
        out, _ = self.tool("neo-ask", self.run_of(AJAY), "--inbox", message)
        self.assertNotIn("Here are the logins", out.stdout)

    def test_saying_something_in_the_thread(self):
        out, _ = self.tool("neo-slack", self.run_of(OWNER), "say", "stage is slow, still trying")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(broker.take_outbox()[0]["text"], "stage is slow, still trying")

    def test_waiting_ends_when_the_work_is_blocked(self):
        broker._set_task("t1", id="t1", asker=AJAY, target=OWNER, request="x", status="blocked", result="no stage", created="1")
        out, _ = self.tool("neo-ask", self.run_of(AJAY), "--wait", "t1")
        self.assertIn("[blocked]", out.stdout)


if __name__ == "__main__":
    unittest.main()
