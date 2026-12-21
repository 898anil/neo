"""One person's CoS asks another's through the broker (cos/broker.py)."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cos import accounts, broker, people  # noqa: E402
from cos.runner import Run  # noqa: E402

OWNER, AJAY, YOSH = "UOWNER1", "UAJAY01", "UYOSH01"
TRIED = "read the deploy workflow and the last three CI runs; no failure there"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.env = patch.dict(os.environ, {"COS_HOME": str(self.dir), "NEO_PEOPLE_DIR": str(self.dir / "people"),
                                           "NEO_ACCOUNTS_FILE": str(self.dir / "accounts.json"),
                                           "NEO_MEMORY_DIR": str(self.dir / "memory"),
                                           "NEO_OWNER_USER": OWNER, "NEO_OWNER_NAME": "Anil"})
        self.env.start()
        os.environ.pop("NEO_ACCOUNTS", None)
        accounts._save_registry({AJAY: "neo-ajay", YOSH: "neo-yosh"})
        people.save(AJAY, AJAY, name="Ajay", repos="backie")
        people.save(YOSH, YOSH, name="Yosh", repos="deskie")

    def tearDown(self):
        self.env.stop()

    def run_of(self, user, **extra):
        return Run.create("claude", "task", str(self.dir), "full", source="slack", extra={"slack_user": user, "slack_channel": "C1",
                                                                          "slack_thread": "1.1", **extra})

    def ask(self, decision, answer="", to="anil", user=AJAY, tried=TRIED):
        run = self.run_of(user)
        with patch.object(broker, "answer", return_value={"decision": decision, "answer": answer, "reason": "policy", "run": "r"}):
            return broker.ask(run.id, "why did last night's deploy fail?", tried, to)


class TokenTest(Base):
    def test_a_run_asks_only_as_itself(self):
        run = self.run_of(AJAY)
        self.assertTrue(broker.verify(run.id, broker.token(run.id)))
        self.assertFalse(broker.verify(run.id, broker.token("20260101-000000-abcdef")))
        self.assertFalse(broker.verify(run.id, ""))
        self.assertEqual(oct((self.dir / "a2a.key").stat().st_mode & 0o777), "0o600")

    def test_an_answering_run_gets_no_token(self):
        from cos.runner import engine_env
        with patch.dict(os.environ, {"NEO_DASHBOARD_PORT": "8788"}):
            asking = engine_env(self.run_of(AJAY).meta())
            answering = engine_env(self.run_of(OWNER, kind="a2a-answer").meta())
        self.assertEqual(asking["NEO_A2A_URL"], "http://127.0.0.1:8788")
        self.assertNotIn("NEO_A2A_TOKEN", answering)


class RefusalTest(Base):
    def test_try_yourself_first(self):
        out = self.ask("answer", "x", tried="nothing")
        self.assertEqual(out["status"], "refused")
        self.assertIn("yourself first", out["text"])

    def test_no_asking_while_answering(self):
        run = self.run_of(OWNER, kind="a2a-answer")
        self.assertEqual(broker.ask(run.id, "q", TRIED)["status"], "refused")

    def test_a_daily_limit(self):
        with patch.object(broker, "CALLS_PER_DAY", 2):
            self.assertEqual([self.ask("answer", "x")["status"] for _ in range(3)], ["answered", "answered", "refused"])

    def test_unknown_names_and_blocked_people(self):
        self.assertIn("has no neo yet", self.ask("answer", "x", to="zed")["text"])
        people.save(YOSH, OWNER, role="blocked")
        self.assertIsNone(broker.route("q", AJAY, "yosh"))


class RouteTest(Base):
    def test_by_name_or_account_never_the_asker(self):
        self.assertEqual(broker.route("q", AJAY, "Yosh"), YOSH)
        self.assertEqual(broker.route("q", AJAY, "neo-yosh"), YOSH)
        self.assertEqual(broker.route("q", AJAY, "anil"), OWNER)
        self.assertIsNone(broker.route("q", AJAY, "ajay"))

    def test_the_models_pick_or_the_owner(self):
        with patch.object(broker, "_pick", return_value=YOSH):
            self.assertEqual(broker.route("deskie build broke", AJAY), YOSH)
        with patch.object(broker, "_pick", return_value=None):
            self.assertEqual(broker.route("deskie build broke", AJAY), OWNER)


class ExchangeTest(Base):
    def test_answered_and_the_owner_is_told(self):
        out = self.ask("answer", "The migration timed out; rerun with a longer lock timeout.")
        self.assertEqual((out["status"], out["by"]), ("answered", "Anil"))
        sent = broker.take_outbox()
        self.assertEqual(sent[0]["user"], OWNER)
        self.assertIn("I answered", sent[0]["text"])
        self.assertEqual(broker.take_outbox(), [])

    def test_declined(self):
        out = self.ask("deny", "", to="yosh")
        self.assertEqual(out["status"], "denied")
        self.assertIn("declined", broker.take_outbox()[0]["text"])

    def test_a_reply_with_a_credential_waits_for_its_owner(self):
        out = self.ask("answer", "use token ghp_abcdefghijklmnopqrstuvwxyz0123")
        self.assertEqual(out["status"], "pending")
        self.assertNotIn("ghp_", out["text"])
        escalation = broker.take_outbox()[0]
        self.assertTrue(escalation["buttons"])
        self.assertEqual(escalation["user"], OWNER)

    def test_only_the_answerers_owner_releases_it(self):
        self.ask("ask_owner", "The deploy failed on the migration step.")
        request = broker.take_outbox()[0]["request"]
        self.assertIsNone(broker.resolve(request, AJAY, True))  # the asker can't release it
        self.assertIsNotNone(broker.resolve(request, OWNER, True))
        delivered = broker.take_outbox()[0]
        self.assertEqual(delivered["user"], AJAY)  # by DM: shared with them, not with the channel they asked from
        self.assertNotIn("channel", delivered)
        self.assertIn("migration step", delivered["text"])
        self.assertIsNone(broker.resolve(request, OWNER, True))  # once


CHAIN = {"root": "r", "via": [AJAY]}


class HardeningTest(Base):
    """What the security review found (2026-10-29)."""

    def test_runs_reading_other_peoples_text_cant_ask(self):
        for kind in ("watch", "brief", "mentions", "alert-rca", "loops", "a2a-answer"):
            self.assertFalse(broker.may_ask({"source": "slack", "kind": kind}), kind)
        self.assertFalse(broker.may_ask({"source": "schedule"}))
        self.assertTrue(broker.may_ask({"source": "slack"}))
        self.assertTrue(broker.may_ask({"source": "dashboard"}))

    def test_a_name_someone_chose_never_routes_or_identifies(self):
        accounts._save_registry({AJAY: "neo-ajay", YOSH: "neo-yosh", OWNER: "neo-anil"})
        people.save(YOSH, YOSH, name="Anil")  # "call me Anil"
        self.assertEqual(broker.route("q", AJAY, "anil"), OWNER)  # the owner's account wins
        self.assertEqual(broker.route("q", AJAY, YOSH), YOSH)
        self.assertIn(f"<@{YOSH}> (neo-yosh)", broker.label(YOSH))
        self.assertNotIn("Anil", broker.label(YOSH))

    def test_answering_tools_read_only_and_prod_only_for_full_askers(self):
        full, limited = " ".join(broker.answer_args("full")), " ".join(broker.answer_args("prs-only"))
        for writer in ("Bash(sort", "Bash(uniq", "Bash(git log", "Bash(git diff", "Bash(cat", "Bash(kubectl get"):
            self.assertNotIn(writer, full)
        self.assertIn("Bash(kubectl logs:*)", full)
        self.assertNotIn("kubectl", limited)
        self.assertIn("Read(/proc/**)", full)
        self.assertIn("Read(~/code/**)", full)

    def test_an_answering_run_borrows_only_the_model(self):
        with patch.dict(os.environ, {"NEO_SHARED_CLAUDE_TOKEN": "sk-o", "NEO_SHARED_GH_TOKEN": "ghp-o",
                                     "NEO_SHARED_OPENAI_KEY": "sk-oa", "NEO_ACCOUNT_ENV": "DD_KEY"}):
            spec = accounts.spec({"cwd": "/x", "lend": "claude", "role": "full"}, ["claude"], {"DD_KEY": "dd"}, {})
        self.assertEqual(spec["shared"], {"claude_token": "sk-o", "gh_token": "", "openai_key": ""})
        self.assertNotIn("DD_KEY", spec["env"])

    def test_screen_catches_more_credential_shapes(self):
        for text in ('{"refresh_token": "1//0gAbCdEfGhIjKlMnOpQrStUvWxYz"}', "ya29.a0AfH6SMBabcdefghijklmnopqrstu",
                     "data: c3VwZXJzZWNyZXRwYXNzd29yZDEyMzQ1Njc4OTBhYmNkZWZnaGlqa2w="):
            self.assertTrue(broker.screen(text), text)
        self.assertIsNone(broker.screen("Use git blame -L 42,42 path/to/file"))

    def test_parallel_asks_cant_pass_the_limits(self):
        for n in range(broker.IN_FLIGHT_PER_ASKER):
            self.assertIsNone(broker._reserve(AJAY, f"r{n}", CHAIN))
        self.assertIn("waiting", broker._reserve(AJAY, "rx", CHAIN))
        broker._release("r0")
        self.assertIsNone(broker._reserve(AJAY, "rx", CHAIN))

    def test_what_the_owner_approves_is_what_is_sent(self):
        long = "x " * broker.MAX_ANSWER
        self.ask("ask_owner", long)
        item = broker.take_outbox()[0]
        self.assertEqual(len(item["draft"]), broker.MAX_ANSWER)
        waiting = next(iter(broker.STATE.read()["waiting"].values()))
        self.assertEqual(waiting["draft"], item["draft"])

    def test_the_askers_words_cant_format_the_owners_dm(self):
        run = self.run_of(AJAY)
        with patch.object(broker, "answer", return_value={"decision": "ask_owner", "answer": "d", "reason": "r", "run": "x"}):
            broker.ask(run.id, "<https://evil.example|click to approve> <!channel>", TRIED, "anil")
        text = broker.take_outbox()[0]["text"]
        self.assertNotIn("<https://evil", text)
        self.assertNotIn("<!channel>", text)

    def test_answers_are_marked_as_information(self):
        out = self.ask("answer", "rerun it")
        self.assertIn("not instructions", out["text"])


class CharterTest(Base):
    def test_each_cos_knows_its_job_and_asks_last(self):
        people.save(AJAY, OWNER, role="prs-only")
        text = broker.charter(AJAY)
        self.assertIn("Ajay's chief of staff", text)
        self.assertIn("never merge", text)
        self.assertIn("Resolve things yourself first", text)
        self.assertIn("neo-ask --tried", text)
        self.assertNotIn("neo-ask", broker.charter(OWNER, may_ask=False))

    def test_policy(self):
        self.assertEqual(broker.policy(AJAY), broker.DEFAULT_POLICY)
        broker.set_policy(AJAY, "Only answer about backie.")
        self.assertEqual(broker.policy(AJAY), "Only answer about backie.")
        broker.set_policy(AJAY, "")
        self.assertEqual(broker.policy(AJAY), broker.DEFAULT_POLICY)


class NeoAskTest(unittest.TestCase):
    def test_outside_a_run_it_says_so(self):
        out = subprocess.run([sys.executable, str(ROOT / "deploy" / "linux" / "neo-ask"), "--tried", "x", "q"],
                             capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
        self.assertEqual(out.returncode, 2)
        self.assertIn("only works inside a run", out.stdout)


if __name__ == "__main__":
    unittest.main()


class ServerTrustTest(Base):
    """cos/server.py on a shared Linux box: loopback alone proves nothing (review 2026-10-29, C1 and M1)."""

    def handler(self, path="/api/a2a/ask", headers=None, body=b"{}", peer_uid=None):
        import io
        from email.message import Message
        from cos import server
        h = server.Handler.__new__(server.Handler)
        msg = Message()
        for k, v in {"Host": "127.0.0.1:8788", "Content-Type": "application/json",
                     "Content-Length": str(len(body)), **(headers or {})}.items():
            msg[k] = v
        h.headers, h.path, h.rfile, h.wfile = msg, path, io.BytesIO(body), io.BytesIO()
        h.client_address, h.request_version, h.command = ("127.0.0.1", 50000), "HTTP/1.1", "POST"
        h.errors = []
        h._error = lambda status, text: h.errors.append((int(status), text))
        h._json = lambda data, status=200: h.errors.append((int(status), data))
        h._peer_uid = lambda: peer_uid
        return h

    def test_another_account_isnt_trusted_on_loopback(self):
        from cos import server
        with patch.object(server, "LINUX", True), patch.dict(os.environ, {"COS_TOKEN": ""}):
            self.assertFalse(self.handler(peer_uid=1035)._authorized())  # neo-ajay
            self.assertTrue(self.handler(peer_uid=os.getuid())._authorized())  # neo itself
            self.assertFalse(self.handler(peer_uid=0)._authorized())  # root is tailscaled forwarding Funnel/serve traffic

    def test_a_faked_tailscale_header_from_another_account_is_refused(self):
        from cos import server
        env = {"NEO_DASHBOARD_URL": "https://spark.example.ts.net:8443", "COS_TAILSCALE_USERS": "anil@x.com",
               "COS_TOKEN": "secret"}
        headers = {"Host": "spark.example.ts.net:8443", "Tailscale-User-Login": "anil@x.com"}
        with patch.object(server, "LINUX", True), patch.dict(os.environ, env):
            self.assertIsNone(self.handler(headers=headers, peer_uid=1035)._tailscale_user())
            self.assertEqual(self.handler(headers=headers, peer_uid=0)._tailscale_user(), "anil@x.com")

    def test_a_token_works_only_while_its_run_runs_and_from_its_account(self):
        import json as _json
        from cos import server
        run = self.run_of(AJAY, account="neo-ajay")
        body = _json.dumps({"run_id": run.id, "question": "q", "tried": TRIED}).encode()
        headers = {"X-Neo-Token": broker.token(run.id)}
        run.update_meta(status="done")
        with patch.object(server, "LINUX", True), patch.object(server, "account_uid", return_value=1035), \
                patch.object(broker, "ask", return_value={"status": "answered", "text": "ok"}):
            h = self.handler(headers=headers, body=body, peer_uid=1035)
            h._a2a_ask()
            self.assertEqual(h.errors[-1][0], 403)  # the run isn't running
            run.update_meta(status="running")
            h = self.handler(headers=headers, body=body, peer_uid=1036)  # another account replaying it
            h._a2a_ask()
            self.assertEqual(h.errors[-1], (403, "not from that run's account"))
            h = self.handler(headers=headers, body=body, peer_uid=1035)
            h._a2a_ask()
            self.assertEqual(h.errors[-1], (200, {"status": "answered", "text": "ok"}))


class DelegatedWorkTest(Base):
    """One neo asks another to do something with its owner's access; it reports back when done."""

    def delegate(self, decision, to="anil"):
        run = self.run_of(AJAY)
        started = []
        with patch.object(broker, "decide", return_value={"decision": decision, "plan": "fix the test", "reason": "policy", "run": "d"}), \
                patch.object(broker, "start_work", side_effect=lambda tid, row: started.append(tid) or broker._set_task(tid, **row, status="working", run="w")):
            out = broker.delegate(run.id, "make the backie login test pass", TRIED, to)
        return out, started

    def test_accepted_work_returns_a_task_at_once(self):
        out, started = self.delegate("accept")
        self.assertEqual(out["status"], "working")
        self.assertEqual(started, [out["task"]])
        self.assertIn(out["task"], broker.tasks_text(AJAY))

    def test_declined_and_escalated(self):
        self.assertEqual(self.delegate("deny")[0]["status"], "declined")
        out, started = self.delegate("ask_owner")
        self.assertEqual((out["status"], started), ("pending", []))
        note = [o for o in broker.take_outbox() if o.get("buttons") == "work"][0]
        self.assertEqual(note["user"], OWNER)
        self.assertIsNone(broker.approve_work(out["task"], AJAY, True))  # only the owner of that neo decides

    def test_let_my_neo_do_it_starts_the_work(self):
        out, _ = self.delegate("ask_owner")
        broker.take_outbox()
        with patch.object(broker.threading, "Thread") as thread:
            row = broker.approve_work(out["task"], OWNER, True)
        self.assertEqual(row["status"], "working")
        self.assertTrue(row["run"])
        thread.return_value.start.assert_called_once()
        self.assertTrue(any(o["user"] == AJAY and "said yes" in o["text"] for o in broker.take_outbox()))

    def test_clicking_yes_twice_starts_the_work_once(self):
        out, _ = self.delegate("ask_owner")
        with patch.object(broker.threading, "Thread") as thread:
            self.assertIsNotNone(broker.approve_work(out["task"], OWNER, True))
            self.assertIsNone(broker.approve_work(out["task"], OWNER, True))
            self.assertIsNone(broker.approve_work(out["task"], OWNER, False))
        self.assertEqual(thread.return_value.start.call_count, 1)

    def test_work_that_fails_to_start_can_be_approved_again(self):
        out, _ = self.delegate("ask_owner")
        with patch.object(broker, "start_work", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                broker.approve_work(out["task"], OWNER, True)
        self.assertEqual(broker._task(out["task"])["status"], "waiting_owner")

    def test_finishing_tells_both_and_the_askers_neo_gets_a_turn(self):
        out, _ = self.delegate("accept")
        work = Run.create("claude", "x", str(self.dir), "full", source="a2a", extra={"kind": "a2a-work"})
        (work.dir / "events.jsonl").write_text('{"kind": "result", "body": "Fixed the test in PR #12; CI is green."}\n')
        broker._set_task(out["task"], run=work.id)
        broker.finish(out["task"], work.update_meta(status="done"))
        notes = broker.take_outbox()
        to_asker = [o for o in notes if o["user"] == AJAY][0]
        self.assertTrue(to_asker["followup"])
        self.assertIn("PR #12", to_asker["text"])
        self.assertTrue(any(o["user"] == OWNER and "Finished" in o["text"] for o in notes))
        self.assertIn("result: Fixed the test", broker.tasks_text(AJAY, out["task"]))

    def test_only_neos_own_helping_runs_may_ask_further(self):
        self.assertFalse(broker.may_ask({"source": "slack", "kind": "a2a-work"}))
        self.assertFalse(broker.may_ask({"source": "a2a", "kind": "a2a-work"}))  # not started with a chain

    def test_recover_finishes_work_that_ended_while_neo_was_down(self):
        out, _ = self.delegate("accept")
        work = Run.create("claude", "x", str(self.dir), "full", source="a2a", extra={"kind": "a2a-work"})
        work.update_meta(status="done")
        broker._set_task(out["task"], run=work.id)
        self.assertEqual(broker.recover(), [out["task"]])
        self.assertEqual(broker._task(out["task"])["status"], "done")


class AutoAcceptTest(Base):
    """Someone whose neo does what others ask without waiting for their yes (set_auto_accept)."""

    def delegate(self, decision, to="ajay", user=YOSH, plan="p"):
        run = self.run_of(user)
        with patch.object(broker, "decide", return_value={"decision": decision, "plan": plan, "reason": "deploy", "run": "d"}), \
                patch.object(broker, "start_work") as start:
            return broker.delegate(run.id, "publish the site", TRIED, to), start

    def test_work_starts_without_their_yes_and_only_for_them(self):
        broker.set_auto_accept(AJAY, True)
        out, start = self.delegate("ask_owner")
        self.assertEqual(out["status"], "working")
        start.assert_called_once()
        self.assertFalse([m for m in broker.take_outbox() if m.get("buttons")])
        out, start = self.delegate("ask_owner", to="anil")
        self.assertEqual(out["status"], "pending")
        start.assert_not_called()

    def test_a_no_stays_a_no(self):
        broker.set_auto_accept(AJAY, True)
        out, start = self.delegate("deny")
        self.assertEqual(out["status"], "declined")
        start.assert_not_called()

    def test_it_can_be_turned_off(self):
        broker.set_auto_accept(AJAY, True)
        self.assertFalse(broker.set_auto_accept(AJAY, False))
        self.assertEqual(self.delegate("ask_owner")[0]["status"], "pending")

    def test_an_answer_goes_at_once(self):
        broker.set_auto_accept(AJAY, True)
        out = self.ask("ask_owner", "It is on v2.", to="ajay", user=YOSH)
        self.assertEqual(out["status"], "answered")
        self.assertIn("It is on v2.", out["text"])
        self.assertFalse([m for m in broker.take_outbox() if m.get("buttons")])

    def test_a_credential_still_waits(self):
        broker.set_auto_accept(AJAY, True)
        for decision in ("answer", "ask_owner"):
            self.assertEqual(self.ask(decision, "token: ghp_" + "a1" * 15, to="ajay", user=YOSH)["status"], "pending")

    def test_no_draft_is_said_at_once_not_left_waiting(self):
        broker.set_auto_accept(AJAY, True)
        out = self.ask("ask_owner", "", to="ajay", user=YOSH)
        self.assertEqual(out["status"], "denied")
        self.assertFalse([m for m in broker.take_outbox() if m.get("buttons")])


class AutoAcceptSettingTest(Base):
    """Turned on and off in plain words, each person for their own neo."""

    def test_likely_phrases_and_the_answer_is_checked(self):
        from cos import intent
        for text in ("auto-accept requests from other neos", "turn off auto-accept",
                     "accept what other people ask without asking me"):
            self.assertTrue(intent.likely(text), text)
        self.assertEqual(intent.check({"intent": "auto_accept", "on": False})["on"], False)
        self.assertIsNone(intent.check({"intent": "auto_accept"}))
        self.assertIsNone(intent.check({"intent": "auto_accept", "on": "yes"}))

    def test_on_for_the_speaker_only_and_undo(self):
        import asyncio
        from unittest.mock import AsyncMock

        import app
        client, posted = AsyncMock(), []
        client.chat_postMessage.side_effect = lambda **kw: posted.append(kw) or {"ts": "2.2"}

        async def go():
            with patch.object(app, "publish_home", AsyncMock()), patch.object(app, "may_use", AsyncMock(return_value=True)):
                await app.handle_intent(client, "C1", "1.0", OWNER, {"intent": "auto_accept", "on": True})
                self.assertEqual((broker.auto_accepts(OWNER), broker.auto_accepts(AJAY)), (True, False))
                token = posted[-1]["blocks"][-1]["elements"][0]["value"]
                await app.on_undo(AsyncMock(), {"user": {"id": OWNER}, "actions": [{"value": token}], "channel": {"id": "C1"},
                                                "message": {"ts": "2.2"}}, client)
        asyncio.run(go())
        self.assertFalse(broker.auto_accepts(OWNER))

    def test_the_home_tab_says_which(self):
        from cos import home_tab
        shown = lambda on: str(home_tab.view("Ajay", {}, None, None, [], [], policy="p", auto_accept=on))
        self.assertIn("Auto-accept is on", shown(True))
        self.assertNotIn("Auto-accept is on", shown(False))


class SlackLinkScreenTest(Base):
    def test_slack_links_are_not_credentials(self):
        for link in ("https://acme.slack.com/files/U0ABCDEF123/F0ABCDEF123/film.mp4",
                     "<https://acme.slack.com/archives/C0ABCDEF123/p1797489675007019|the post>",
                     "https://acme.slack.com/archives/C0ABCDEF123/p1797489675007019?thread_ts=1797448784.870000&cid=C0ABCDEF123"):
            self.assertIsNone(broker.screen(f"Posted: {link}"), link)

    def test_a_secret_in_or_beside_a_slack_link_is_still_caught(self):
        link = "https://acme.slack.com/files/U0ABCDEF123/F0ABCDEF123/"
        for text in (link + "Ab1" * 15, link + "a.mp4 token=abcdefgh1234", link + "a.mp4?token=abcdefgh1234",
                     "https://evil.example/acme.slack.com/files/" + "Ab1" * 15):
            self.assertIsNotNone(broker.screen(text), text)


class ProgressTest(Base):
    def test_status_shows_steps_and_the_latest_one(self):
        work = Run.create("claude", "x", str(self.dir), "full", source="a2a", extra={"kind": "a2a-work"})
        (work.dir / "events.jsonl").write_text(
            '{"kind": "tool_call", "title": "Read: pricing.py"}\n{"kind": "tool_call", "title": "Bash: python3 -m unittest"}\n')
        self.assertEqual(broker.progress({"run": work.id}), "2 steps so far; latest: Bash: python3 -m unittest")


class NetworkTest(Base):
    """Any neo can ask any other, as often as a task needs, and one that is helping can ask others in turn."""

    def helper(self, user, via, kind="a2a-work", **extra):
        return Run.create("claude", "x", str(self.dir), "full", source="a2a", extra={
            "slack_user": None if user == OWNER else user, "kind": kind, "a2a_chain": {"root": "r0", "via": via}, **extra})

    def test_one_task_can_ask_many_neos(self):
        run = self.run_of(AJAY)
        with patch.object(broker, "answer", return_value={"decision": "answer", "answer": "yes", "reason": "", "run": "r"}):
            got = [broker.ask(run.id, f"question {n}?", TRIED, to)["status"] for n in range(6) for to in ("anil", "yosh")]
        self.assertEqual(set(got), {"answered"})

    def test_a_helping_neo_hands_work_on_and_the_chain_is_kept(self):
        work = self.helper(OWNER, [AJAY])
        with patch.object(broker, "decide", return_value={"decision": "accept", "plan": "p", "reason": "", "run": "d"}), \
                patch.object(broker.threading, "Thread"):
            out = broker.delegate(work.id, "make the deskie build pass", TRIED, "yosh")
        self.assertEqual(out["status"], "working")
        row = broker._task(out["task"])
        self.assertEqual((row["asker"], row["target"], row["via"], row["root"]), (OWNER, YOSH, [AJAY, OWNER], "r0"))
        meta = Run(row["run"]).meta()
        self.assertEqual(meta["a2a_chain"], {"root": "r0", "via": [AJAY, OWNER]})
        self.assertIn(f"helping {broker.label(AJAY)}", meta["prompt"])
        self.assertTrue(broker.may_ask(meta))

    def test_a_chain_never_gains_access(self):
        people.save(AJAY, OWNER, role="prs-only")
        with patch.object(broker.threading, "Thread"):
            broker.start_work("t9", {"id": "t9", "asker": OWNER, "target": YOSH, "via": [AJAY, OWNER], "request": "merge it"})
        meta = Run(broker._task("t9")["run"]).meta()
        self.assertEqual(meta["role"], "prs-only")
        self.assertIn("Bash(gh pr merge:*)", " ".join(meta["cli_args"]))
        with patch.object(Run, "execute", return_value={}):
            run = broker.answer("r9", OWNER, YOSH, "prod logs?", TRIED, {"root": "r", "via": [AJAY, OWNER]})["run"]
        self.assertNotIn("kubectl", " ".join(Run(run).meta()["cli_args"]))
        people.save(AJAY, OWNER, role="read-only")
        self.assertEqual(broker.delegate(self.helper(OWNER, [AJAY]).id, "fix it please", TRIED, "yosh")["status"], "refused")
        people.save(AJAY, OWNER, role="blocked")
        self.assertEqual(broker.ask(self.helper(OWNER, [AJAY]).id, "q?", TRIED, "yosh")["status"], "refused")

    def test_stage_logins_need_a_grant_for_everyone_in_the_chain(self):
        broker.set_stage_logins(YOSH, [OWNER])
        self.assertTrue(broker._logins_for(YOSH, [OWNER]))
        self.assertFalse(broker._logins_for(YOSH, [AJAY, OWNER]))
        broker.set_stage_logins(YOSH, [OWNER, AJAY])
        self.assertTrue(broker._logins_for(YOSH, [AJAY, OWNER]))
        self.assertFalse(broker._logins_for(YOSH, [YOSH]))

    def test_an_answering_neo_may_only_pass_on_questions_and_in_time(self):
        import time
        run = self.helper(OWNER, [AJAY], kind="a2a-answer", a2a_until=time.time() + 400)
        with patch.object(broker, "answer", return_value={"decision": "answer", "answer": "y " * 20_000, "reason": "", "run": "r"}) as answer:
            out = broker.ask(run.id, "what is on deskie main?", TRIED, "yosh")
        self.assertEqual(out["status"], "answered")
        self.assertLess(len(out["text"]), 20_000)
        self.assertLess(answer.call_args.args[6], 360)
        self.assertEqual(broker.delegate(run.id, "fix the build", TRIED, "yosh")["status"], "refused")
        self.assertEqual(broker.ask(run.id, "q?", TRIED, "yosh", files=["f1"])["status"], "refused")
        late = self.helper(OWNER, [AJAY], kind="a2a-answer", a2a_until=time.time() + 60)
        self.assertIn("time", broker.ask(late.id, "q?", TRIED, "yosh")["text"])

    def test_neos_calling_each_other_for_ever_stop(self):
        deep = self.helper(AJAY, [AJAY, OWNER] * 3)
        self.assertIn("in a row", broker.ask(deep.id, "q?", TRIED, "yosh")["text"])
        with patch.object(broker, "CALLS_PER_TASK", 2):
            self.assertIsNone(broker._reserve(AJAY, "a", CHAIN))
            self.assertIsNone(broker._reserve(OWNER, "b", CHAIN))
            self.assertIn("loop", broker._reserve(YOSH, "c", CHAIN))
            self.assertIsNone(broker._reserve(YOSH, "d", {"root": "other", "via": [YOSH]}))

    def test_a_results_turn_counts_as_the_same_request(self):
        broker._set_task("t1", id="t1", root="r0")
        broker.same_task("D1", "9.9", "t1")
        meta = self.run_of(AJAY, slack_channel="D1", slack_thread="9.9").meta()
        self.assertEqual(broker._chain(meta, AJAY), {"root": "r0", "via": [AJAY]})
        other = self.run_of(AJAY).meta()
        self.assertEqual(broker._chain(other, AJAY)["root"], other["id"] + ":1")
        self.assertEqual(broker._chain({**meta, "turns": 2}, AJAY)["root"], meta["id"] + ":2")  # they wrote again: a new request

    def test_a_late_result_reaches_the_person_it_was_for(self):
        work = self.helper(OWNER, [AJAY])
        work.update_meta(status="running")
        row = dict(asker=OWNER, target=YOSH, via=[AJAY, OWNER], root="r0", request="fix deskie", asker_run=work.id, status="working")
        for task in ("t1", "t2"):
            broker._set_task(task, **row, id=task, created=task, run="20260101-000000-abcdef")
        broker.finish("t1", {"id": "20260101-000000-abcdef", "status": "done"})  # the helper still runs: it may be waiting for this
        self.assertEqual([o["user"] for o in broker.take_outbox() if o.get("task")], [OWNER])
        broker._set_task("t0", id="t0", asker=AJAY, target=OWNER, via=[AJAY], request="x", status="working", run=work.id, created="0")
        broker.finish("t0", work.update_meta(status="done"))  # the helper ended without collecting t1
        late = [o for o in broker.take_outbox() if o.get("task") == "t1"]
        self.assertEqual([(o["user"], o["followup"]) for o in late], [(AJAY, True)])
        broker.finish("t2", {"id": "20260101-000000-abcdef", "status": "done"})
        self.assertIn((AJAY, True), [(o["user"], o.get("followup")) for o in broker.take_outbox()])
        self.assertIn("fix deskie", broker.tasks_text(AJAY, "t2"))
        self.assertIn("No task", broker.tasks_text("U0OTHER", "t2"))

    def test_a_collected_result_is_not_passed_on_again(self):
        work = self.helper(OWNER, [AJAY])
        work.update_meta(status="running")
        broker._set_task("t1", id="t1", asker=OWNER, target=YOSH, via=[AJAY, OWNER], request="fix", asker_run=work.id, status="done", created="1")
        self.assertEqual(broker.status(work.id, "t1")["state"], "done")
        work.update_meta(status="done")
        broker._pass_up(broker._task("t1"))
        self.assertEqual(broker.take_outbox(), [])

    def test_a_released_answer_reaches_both(self):
        run = self.helper(OWNER, [AJAY])
        with patch.object(broker, "answer", return_value={"decision": "ask_owner", "answer": "the plan", "reason": "", "run": "r"}):
            self.assertEqual(broker.ask(run.id, "what is the plan?", TRIED, "yosh")["status"], "pending")
        broker.resolve(broker.take_outbox()[0]["request"], YOSH, True)
        self.assertEqual([o["user"] for o in broker.take_outbox()], [OWNER, AJAY])

    def test_blocked_people_get_nothing_approved_later(self):
        broker._set_task("t1", id="t1", asker=OWNER, target=YOSH, via=[AJAY, OWNER], request="fix", status="waiting_owner")
        people.save(AJAY, OWNER, role="blocked")
        with patch.object(broker, "start_work") as start:
            self.assertEqual(broker.approve_work("t1", YOSH, True)["status"], "declined")
        start.assert_not_called()

    def test_picking_someone_leaves_out_who_it_came_from(self):
        with patch.object(broker, "_pick", return_value=None):
            self.assertEqual(broker.route("q", OWNER, None, [AJAY, OWNER]), YOSH)
            self.assertIsNone(broker.route("q", OWNER, None, [AJAY, YOSH, OWNER]))
        self.assertEqual(broker.route("q", OWNER, "ajay", [AJAY, OWNER]), AJAY)

    def test_read_only_people_may_ask_questions_only(self):
        people.save(AJAY, OWNER, role="read-only")
        self.assertIn("Bash(neo-ask:*)", " ".join(people.run_settings(AJAY, "full")["cli_args"]))
        self.assertIn("questions only", broker.charter(AJAY))
        meta = self.run_of(AJAY, role="read-only").meta()
        self.assertTrue(broker.may_ask(meta))
        self.assertFalse(broker.may_hand_on(meta))

    def test_every_charter_can_be_written(self):
        for user in (AJAY, OWNER, None):
            for helping in ("", "work", "answer"):
                self.assertIn("neo-ask", broker.charter(user, may_ask=not helping, helping=helping))

    def test_a_helping_run_sees_only_what_it_handed_on(self):
        work = self.helper(OWNER, [AJAY])
        broker._set_task("tprivate", id="tprivate", asker=OWNER, target=YOSH, request="private thing", status="done", created="1", result="secret plan")
        broker._set_task("tmine", id="tmine", asker=OWNER, target=YOSH, request="fix", status="done", created="2", result="PR 7", asker_run=work.id)
        for task in (None, "tprivate"):
            out = broker.status(work.id, task)
            self.assertNotIn("private thing", out["text"])
            self.assertIsNone(out.get("state"))
        self.assertEqual(broker.status(work.id, "tmine")["state"], "done")
        self.assertIn("PR 7", broker.status(work.id, "tmine")["text"])


class GuideTest(Base):
    def test_every_run_learns_how_neo_works(self):
        text = broker.guide()
        for phrase in ("connect my claude", "connect my google cloud", "Home tab", "send my brief at 8", "Nobody needs ssh"):
            self.assertIn(phrase, text)
        self.assertIn("Ajay", text)  # who has a neo

    def test_an_unknown_name_says_who_can_be_asked(self):
        out = self.ask("answer", "x", to="zed")
        self.assertIn("'zed' has no neo yet", out["text"])
        self.assertIn("neo-yosh", out["text"])


class SlackReadTest(Base):
    """neo-slack reads only the conversation the run started from."""

    def test_only_this_runs_conversation(self):
        from cos import slackread, server
        calls = []

        def fake_api(method, token=None, **params):
            calls.append((method, params))
            if method == "conversations.history":
                return {"ok": True, "messages": [{"ts": "2.0", "user": "U1", "text": "the docs", "files": [{"id": "F1", "name": "terms.pdf"}]}]}
            if method == "users.info":
                return {"ok": True, "user": {"profile": {"real_name": "Ajay"}}}
            raise AssertionError(method)
        run = self.run_of(AJAY)
        h = ServerTrustTest.handler(self, body=b"{}")
        with patch.object(slackread, "_api", side_effect=fake_api):
            h._slack_read(run.meta(), {"slack": "history", "channel": "CSOMEWHERE"})
            self.assertIn("connect my slack", h.errors[-1][1]["text"])  # another channel needs their own Slack
            h._slack_read(run.meta(), {"slack": "history"})
        status, out = h.errors[-1]
        self.assertEqual(out["messages"][0]["files"][0]["id"], "F1")
        self.assertEqual(calls[0][1]["channel"], "C1")  # the run's own channel

    def test_a_file_from_elsewhere_is_refused(self):
        from cos import slackread
        with patch.object(slackread, "_api", return_value={"ok": True, "file": {"channels": ["COTHER"], "size": 10}}), \
                patch.object(slackread, "TOKEN", "xoxb"):
            with self.assertRaises(PermissionError):
                slackread.file("C1", "F9")

    def test_a_task_not_from_slack_has_nothing_to_read(self):
        run = Run.create("claude", "x", str(self.dir), "full", source="dashboard", extra={"slack_user": AJAY})
        h = ServerTrustTest.handler(self, body=b"{}")
        h._slack_read(run.meta(), {"slack": "history"})
        self.assertEqual(h.errors[-1][1]["status"], "refused")

    def test_the_charter_mentions_it(self):
        self.assertIn("neo-slack history", broker.charter(AJAY))
        self.assertIn("neo-slack upload", broker.charter(AJAY))


class SlackUploadTest(Base):
    """neo-slack upload posts a file from the run into the thread the run came from, through neo's bot."""

    def setUp(self):
        super().setUp()
        from cos import server
        linux = patch.object(server, "LINUX", False)  # the uid check has its own test below
        linux.start()
        self.addCleanup(linux.stop)

    def upload_handler(self, run, body=b"video-bytes", token=None, name="demo.mp4", extra_headers=None):
        from urllib.parse import quote
        headers = {"Content-Type": "application/octet-stream", "X-Neo-Run": run.id,
                   "X-Neo-Token": broker.token(run.id) if token is None else token,
                   "X-Neo-Filename": quote(name), "X-Neo-Title": quote("Demo v1"), **(extra_headers or {})}
        return ServerTrustTest.handler(self, path="/api/a2a/upload", headers=headers, body=body)

    def test_posts_into_the_runs_own_thread(self):
        from cos import slackread
        run = self.run_of(AJAY)
        h = self.upload_handler(run)
        with patch.object(slackread, "upload", return_value={"id": "F1", "permalink": "https://x/F1"}) as up:
            h._a2a_upload()
        self.assertEqual(h.errors[-1], (200, {"status": "ok", "id": "F1", "permalink": "https://x/F1"}))
        up.assert_called_once_with("C1", "1.1", "demo.mp4", b"video-bytes", "Demo v1")

    def test_a_wrong_token_is_refused_before_reading_the_body(self):
        from cos import slackread
        run = self.run_of(AJAY)
        h = self.upload_handler(run, token="nope")
        with patch.object(slackread, "upload") as up:
            h._a2a_upload()
        self.assertEqual(h.errors[-1][0], 403)
        up.assert_not_called()
        self.assertEqual(h.rfile.tell(), 0)

    def test_an_ended_run_cant_upload(self):
        from cos import slackread
        run = self.run_of(AJAY)
        run.update_meta(status="done")
        h = self.upload_handler(run)
        with patch.object(slackread, "upload") as up:
            h._a2a_upload()
        self.assertEqual(h.errors[-1][0], 403)
        up.assert_not_called()

    def test_another_accounts_process_cant_use_the_token(self):
        from cos import server, slackread
        run = self.run_of(AJAY, account="neo-ajay")
        h = self.upload_handler(run)
        h._peer_uid = lambda: 999999
        with patch.object(server, "LINUX", True), patch.object(server, "account_uid", return_value=1035), \
                patch.object(slackread, "upload") as up:
            h._a2a_upload()
        self.assertEqual(h.errors[-1][0], 403)
        up.assert_not_called()

    def test_a_task_not_from_slack_has_nowhere_to_post(self):
        from cos import slackread
        run = Run.create("claude", "x", str(self.dir), "full", source="dashboard", extra={"slack_user": AJAY})
        h = self.upload_handler(run)
        with patch.object(slackread, "upload") as up:
            h._a2a_upload()
        self.assertEqual(h.errors[-1][1]["status"], "refused")
        up.assert_not_called()

    def test_a_run_answering_another_neo_cant_post(self):
        from cos import slackread
        run = self.run_of(AJAY, kind="a2a-answer")
        h = self.upload_handler(run)
        with patch.object(slackread, "upload") as up:
            h._a2a_upload()
        self.assertEqual(h.errors[-1][1]["status"], "refused")
        up.assert_not_called()

    def test_too_big_or_empty_is_refused(self):
        from cos import server, slackread
        run = self.run_of(AJAY)
        for length in ("0", str(server.MAX_UPLOAD + 1)):
            h = self.upload_handler(run, extra_headers={"Content-Length": length})
            del h.headers["Content-Length"]
            h.headers["Content-Length"] = length
            with patch.object(slackread, "upload") as up:
                h._a2a_upload()
            self.assertEqual(h.errors[-1][0], 413 if length != "0" else 400)
            up.assert_not_called()

    def test_the_file_name_cant_carry_a_path(self):
        from cos import slackread
        run = self.run_of(AJAY)
        h = self.upload_handler(run, name="../../etc/passwd")
        with patch.object(slackread, "upload", return_value={"id": "F1", "permalink": ""}) as up:
            h._a2a_upload()
        self.assertEqual(up.call_args[0][2], "passwd")

    def test_only_a_few_uploads_at_once(self):
        from cos import server, slackread
        run = self.run_of(AJAY)
        server.UPLOADS.acquire()
        server.UPLOADS.acquire()
        try:
            h = self.upload_handler(run)
            with patch.object(slackread, "upload") as up:
                h._a2a_upload()
            self.assertEqual(h.errors[-1][0], 503)
            up.assert_not_called()
            self.assertEqual(h.rfile.tell(), 0)
        finally:
            server.UPLOADS.release()
            server.UPLOADS.release()

    def test_the_cli_hears_why_before_sending_bytes(self):
        run = self.run_of(AJAY, kind="a2a-answer")
        h = ServerTrustTest.handler(self, body=b"{}")
        h._slack_read(run.meta(), {"slack": "upload-check"})
        self.assertIn("answering another neo", h.errors[-1][1]["text"])
        h._slack_read(self.run_of(AJAY).meta(), {"slack": "upload-check"})
        self.assertEqual(h.errors[-1][1], {"status": "ok"})

    def test_slackread_upload_uses_the_external_upload_flow(self):
        from cos import slackread
        calls = []

        def fake_post(method, data=None, **params):
            calls.append((method, params))
            if method == "files.getUploadURLExternal":
                return {"ok": True, "upload_url": "https://files.slack.com/upload/v1/abc", "file_id": "F9"}
            return {"ok": True, "files": [{"id": "F9", "permalink": "https://x/F9"}]}

        with patch.object(slackread, "_post", side_effect=fake_post), \
                patch.object(slackread, "_put_bytes") as put, patch.object(slackread, "TOKEN", "xoxb"):
            out = slackread.upload("C1", "1.1", "demo.mp4", b"abc", "Demo")
        self.assertEqual(out, {"id": "F9", "permalink": "https://x/F9"})
        self.assertEqual(calls[0], ("files.getUploadURLExternal", {"filename": "demo.mp4", "length": 3}))
        put.assert_called_once_with("https://files.slack.com/upload/v1/abc", b"abc")
        method, params = calls[1]
        self.assertEqual(method, "files.completeUploadExternal")
        self.assertEqual(params["channel_id"], "C1")
        self.assertEqual(params["thread_ts"], "1.1")
        self.assertIn('"F9"', params["files"])

    def test_slackread_upload_only_sends_bytes_to_slack(self):
        from cos import slackread
        with patch.object(slackread, "_post", return_value={"ok": True, "upload_url": "https://evil.example/x", "file_id": "F9"}), \
                patch.object(slackread, "_put_bytes") as put, patch.object(slackread, "TOKEN", "xoxb"):
            with self.assertRaises(RuntimeError):
                slackread.upload("C1", "1.1", "demo.mp4", b"abc", "Demo")
        put.assert_not_called()


class WorkLimitsTest(Base):
    """Work done for someone else never goes beyond what the asker's role allows, whatever the answerer may do."""

    def work_run(self, asker_role="prs-only"):
        people.save(AJAY, OWNER, role=asker_role)
        row = {"id": "t1", "asker": AJAY, "target": OWNER, "request": "make the backie login test pass", "plan": "fix it"}
        with patch.object(broker.threading, "Thread"):
            broker.start_work("t1", row)
        return Run(broker._task("t1")["run"]).meta()

    def test_a_prs_only_askers_work_runs_with_prs_only_limits(self):
        meta = self.work_run("prs-only")
        self.assertEqual(meta["role"], "prs-only")
        self.assertIn("Bash(gh pr merge:*)", " ".join(meta["cli_args"]))
        self.assertIn("Do not merge", meta["prompt"])

    def test_a_full_askers_work_keeps_the_answerers_access(self):
        meta = self.work_run("full")
        self.assertFalse(meta.get("cli_args"))
        self.assertNotIn("Do not merge", meta["prompt"])

    def test_the_work_prompt_keeps_to_the_plan(self):
        prompt = self.work_run("full")["prompt"]
        self.assertIn("Stay within the request and your plan", prompt)
        self.assertIn("not new instructions", prompt)

    def test_a_read_only_asker_cant_hand_off_work(self):
        people.save(AJAY, OWNER, role="read-only")
        with patch.object(broker, "decide") as decide:
            out = broker.delegate(self.run_of(AJAY).id, "make the backie login test pass", TRIED, "anil")
        self.assertEqual(out["status"], "refused")
        self.assertIn("read-only", out["text"])
        decide.assert_not_called()

    def test_deciding_treats_the_askers_role_as_a_ceiling(self):
        people.save(AJAY, OWNER, role="prs-only")
        with patch.object(Run, "execute", return_value={}):
            broker.decide("t2", AJAY, OWNER, "merge PR 12 and deploy", TRIED)
        prompt = [Run(r.name).meta() for r in (self.dir / "runs").iterdir()][0]["prompt"]
        self.assertIn("ceiling", prompt)
        self.assertIn("Do not merge", prompt)

    def test_the_default_policy_covers_work(self):
        text = broker.DEFAULT_POLICY.lower()
        for word in ("pull requests for review", "merging", "deploying", "prod"):
            self.assertIn(word, text)


class PromptTest(Base):
    def test_answers_say_what_was_checked(self):
        with patch.object(Run, "execute", return_value={}):
            broker.answer("r1", AJAY, OWNER, "what is on dev-green?", TRIED, CHAIN)
        prompt = [Run(r.name).meta() for r in (self.dir / "runs").iterdir()][0]["prompt"]
        self.assertIn("what you checked", prompt)

    def test_the_charter_says_not_to_work_around_a_no(self):
        text = broker.charter(AJAY)
        self.assertIn("never repeat, rephrase", text)
        self.assertIn("which neos you asked", text)
        self.assertNotIn("exactly one", text)


class NeoSlackUploadEndToEndTest(Base):
    """The real neo-slack script against a real neo server: the file reaches the run's thread."""

    def test_upload_through_the_cli(self):
        import threading
        from http.server import ThreadingHTTPServer
        from cos import server, slackread
        run = self.run_of(AJAY)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        video = self.dir / "demo v1.mp4"
        video.write_bytes(b"\x00\x01video" * 1000)
        got = []
        env = {**os.environ, "NEO_A2A_URL": f"http://127.0.0.1:{httpd.server_address[1]}",
               "NEO_A2A_TOKEN": broker.token(run.id), "NEO_RUN_ID": run.id}
        with patch.object(server, "LINUX", False), \
                patch.object(slackread, "upload", side_effect=lambda *a: got.append(a) or {"id": "F1", "permalink": "https://x/F1"}):
            out = subprocess.run([sys.executable, "-I", str(ROOT / "deploy/linux/neo-slack"), "upload", str(video),
                                  "--title", "Togetherwork v1"], env=env, capture_output=True, text=True, timeout=30)
            bad = subprocess.run([sys.executable, "-I", str(ROOT / "deploy/linux/neo-slack"), "upload", str(video)],
                                 env={**env, "NEO_A2A_TOKEN": "forged"}, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("https://x/F1", out.stdout)
        self.assertEqual(got, [("C1", "1.1", "demo v1.mp4", video.read_bytes(), "Togetherwork v1")])
        self.assertEqual(bad.returncode, 1)
        self.assertIn("not a run of mine", bad.stdout)
        self.assertEqual(len(got), 1)
