"""Neos exchange whole replies and whole files (cos/broker.py, cos/a2a_files.py, neo-ask --file)."""

import asyncio
import base64
import json
import os
import re
import subprocess
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")

import app  # noqa: E402
from cos import a2a_files, accounts, broker  # noqa: E402
from cos.runner import Run  # noqa: E402
from tests.test_accounts import load_script  # noqa: E402
from tests.test_broker import AJAY, OWNER, TRIED, Base  # noqa: E402

LONG = "".join(f"line {i}: the deploy step and what it printed\n" for i in range(800)).strip()  # ~36,000 characters


class WholeReplyTest(Base):
    def reply(self, text, decision="answer"):
        return self.ask(decision, text)

    def test_a_long_reply_arrives_whole(self):
        self.assertIn(LONG, self.reply(LONG)["text"])

    def test_one_over_the_limit_says_it_was_cut(self):
        out = self.reply("x " * broker.MAX_ANSWER)["text"]
        self.assertIn("Cut here", out)

    def test_a_long_question_is_refused_not_cut(self):
        run = self.run_of(AJAY)
        out = broker.ask(run.id, "q" * (broker.MAX_QUESTION + 1), TRIED, "anil")
        self.assertEqual(out["status"], "refused")
        self.assertIn("--file", out["text"])

    def test_the_largest_approved_reply_fits_what_slack_posts(self):
        worst = ("y" * 5501 + "\n" + "y" * 5600 + "\n") * 5  # line breaks placed to make the smallest chunks
        self.assertEqual("".join(app.split_message(worst[:broker.MAX_ANSWER], app._MARKDOWN_BLOCK_LIMIT)).count("y"),
                         worst[:broker.MAX_ANSWER].count("y"))

    def test_finished_work_is_reported_whole(self):
        run = self.run_of(OWNER)
        raw = {"type": "result", "subtype": "success", "result": LONG}
        (run.dir / "raw.jsonl").write_text(json.dumps(raw) + "\n")
        from cos import events
        for event in events.normalize_claude(raw):  # as a real run records it: cut at 8,000 characters
            run.append_event(event, 1)
        broker._set_task("t1", id="t1", asker=AJAY, target=OWNER, request="list them", status="working", run=run.id)
        broker.finish("t1", {"id": run.id, "status": "done"})
        self.assertTrue(any(LONG in i["text"] for i in broker.take_outbox()))
        self.assertIn(LONG, broker.tasks_text(AJAY, "t1"))
        self.assertLess(len(broker.tasks_text(AJAY)), 1000)  # the list stays a list

    def test_a_closing_remark_doesnt_replace_the_report(self):
        run = self.run_of(OWNER)
        rows = [{"type": "result", "result": r} for r in ("the whole report", "the whole report", "Nothing changes.")]
        (run.dir / "raw.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        self.assertEqual(broker._result_text(run.id), "the whole report\n\nNothing changes.")

    def test_stopped_work_carries_on_and_is_reported(self):
        run = self.run_of(OWNER)
        run.update_meta(status="cancelled")
        broker._set_task("t1", id="t1", asker=AJAY, target=OWNER, request="fix", status="working", run=run.id, resuming=True)
        self.assertEqual(broker.recover(), [])  # not given up on before it starts again

        def engine(self_, prompt, on_event):
            self.assertEqual(prompt, "carry on")
            on_event({"kind": "status"})
            self.assertFalse(broker._task("t1")["resuming"])
            return {**self_.meta(), "status": "done"}
        with patch.object(Run, "execute", engine), \
                patch.object(threading.Thread, "start", lambda t: t.run()):
            broker.resume_work("t1", "carry on")
        self.assertEqual(broker._task("t1")["status"], "done")

    def test_moved_slack_tasks_go_on_in_their_thread_once(self):
        import asyncio
        from unittest.mock import AsyncMock
        (self.dir / "resume.json").write_text(json.dumps([{"channel": "D1", "thread": "1.1", "user": AJAY, "prompt": "go on"}]))
        client = AsyncMock()

        async def go():
            await app.resume_moved(client)
            await asyncio.gather(*list(app.FOLLOWUPS))
            await app.resume_moved(client)
        with patch.object(app, "cos_home", return_value=self.dir), patch.object(app, "run_headless", AsyncMock()) as headless, \
                patch.object(app.sessions, "get_thread", AsyncMock(return_value={"run_id": "r"})):
            asyncio.run(go())
        headless.assert_awaited_once()
        self.assertEqual(headless.call_args.args[1:4], ("D1", "1.1", {"run_id": "r"}))
        self.assertEqual(headless.call_args.kwargs["user"], AJAY)

    def test_a_result_that_may_hold_a_credential_goes_to_its_owner_to_release(self):
        run = self.run_of(OWNER)
        text = "set it with ghp_" + "a1" * 18
        (run.dir / "raw.jsonl").write_text(json.dumps({"type": "result", "result": text}) + "\n")
        broker._set_task("t1", id="t1", asker=AJAY, target=OWNER, request="fix", status="working", run=run.id)
        broker.finish("t1", {"id": run.id, "status": "done"})
        out = broker.take_outbox()
        self.assertFalse(any("ghp_" in json.dumps(i) for i in out if i["user"] == AJAY))
        self.assertEqual([i["draft"] for i in out if i.get("buttons")], [text])
        broker.resolve("t1", OWNER, True)
        self.assertIn(text, broker.take_outbox()[0]["text"])

    def test_commits_and_paths_are_not_credentials(self):
        for fine in ("Merged as 3f786850e387550fdab836ed7e6dc881de23001b.", "see src/services/billing/handlers/invoice/create/index",
                     "in app/components/invoiceList/v2/InvoiceRow/renderTotals/index"):
            self.assertIsNone(broker.screen(fine), fine)
        for bad in (base64.b64encode(bytes(range(7, 67))).decode(), "AKIA" + "A1" * 8, "ab/" + "Zk3" * 14):
            self.assertIsNotNone(broker.screen(bad), bad)

    def test_stage_logins_go_only_to_people_the_owner_named(self):
        login = "Sign in as dave@demo.example.com, password: Demo-pass-2041"
        def ask():
            with patch.object(broker, "answer", return_value={"decision": "answer", "answer": login, "reason": ""}):
                return broker.ask(self.run_of(AJAY).id, "what is the demo login?", TRIED, "anil")
        self.assertEqual(ask()["status"], "pending")  # as before: the owner is asked
        self.assertNotIn("exception", broker._secrets_rule(OWNER, [AJAY]))
        self.assertEqual(broker.set_stage_logins(OWNER, [AJAY, OWNER, "nonsense"]), [AJAY])
        out = ask()
        self.assertEqual(out["status"], "answered")
        self.assertIn("Demo-pass-2041", out["text"])
        self.assertIn("exception", broker._secrets_rule(OWNER, [AJAY]))
        self.assertFalse(broker.stage_logins(AJAY, OWNER))  # one way
        self.assertIn(f"<@{AJAY}>", broker.charter(OWNER))
        self.assertIn("Never post it in a channel", broker.charter(AJAY))
        broker.set_stage_logins(OWNER, [])
        self.assertEqual(ask()["status"], "pending")

    def test_finished_work_brings_the_stage_login(self):
        broker.set_stage_logins(OWNER, [AJAY])
        run = self.run_of(OWNER)
        (run.dir / "raw.jsonl").write_text(json.dumps({"type": "result", "result": "password: Demo-pass-2041"}) + "\n")
        broker._set_task("t1", id="t1", asker=AJAY, target=OWNER, request="make a login", status="working", run=run.id)
        self.assertIn("Demo-pass-2041", broker.finish("t1", {"id": run.id, "status": "done"})["result"])

    def test_stage_logins_dont_open_keys_or_connection_strings(self):
        self.assertIsNone(broker.screen("password: Demo-pass-2041", True))
        for bad in ("password: ghp_" + "a1" * 18, "password: x sk-ant-" + "b2" * 10, "api_key: abcd1234efgh", "token=abcd1234efgh",
                    "postgres://app:hunter22@db.stage/x", "redis://:hunter22@cache:6379"):
            self.assertIsNotNone(broker.screen(bad, True), bad)

    def test_the_owner_sees_the_whole_request_before_saying_yes(self):
        run, request = self.run_of(AJAY), "<" * 3000 + " and then delete the bucket"
        with patch.object(broker, "decide", return_value={"decision": "ask_owner", "plan": "my plan", "reason": "r" * 900, "run": "d"}):
            broker.delegate(run.id, request, "<" * 900, "anil")
        item = broker.take_outbox()[0]
        self.assertIn(request, item["draft"])
        self.assertIn("my plan", item["draft"])
        self.assertLess(len(item["text"]), 2900)  # nothing in the header is clipped

    def test_routing_time_comes_out_of_the_answers(self):
        run = self.run_of(AJAY)
        now = [1000.0]
        with patch.object(broker.time, "monotonic", side_effect=lambda: now[0]), \
                patch.object(broker, "route", side_effect=lambda *a: now.__setitem__(0, 1060.0) or OWNER), \
                patch.object(broker, "answer", return_value={"decision": "deny", "answer": "", "reason": ""}) as answer:
            broker.ask(run.id, "q", TRIED)
        self.assertEqual(answer.call_args.args[6], broker.ANSWER_SECONDS - 60)


class SlackTest(unittest.TestCase):
    def post(self, coro_of):
        client = AsyncMock()
        client.chat_postMessage.return_value = {"channel": "D1", "ts": "9.1"}
        asyncio.run(coro_of(client))
        return [c.kwargs for c in client.chat_postMessage.call_args_list]

    def test_the_owner_sees_all_of_a_draft_before_the_buttons(self):
        button = {"type": "button", "action_id": "a2a_send", "value": "r"}
        sent = self.post(lambda c: app.post_for_decision(c, "U1", "Ajay's CoS asks", LONG, [button]))
        shown = "".join(b["text"]["text"] for m in sent for b in m["blocks"] if b.get("text", {}).get("type") == "plain_text")
        self.assertEqual(shown.replace("\n", ""), LONG.replace("\n", ""))
        self.assertEqual([i for i, m in enumerate(sent) if "a2a_send" in str(m["blocks"])], [len(sent) - 1])
        self.assertTrue(all(len(b["text"]["text"]) <= 3000 for m in sent for b in m["blocks"] if "text" in b))

    def test_a_short_draft_is_one_message(self):
        self.assertEqual(len(self.post(lambda c: app.post_for_decision(c, "U1", "asks", "ok", []))), 1)

    def test_a_long_result_goes_on_in_the_thread(self):
        with patch.object(app.broker, "_task", return_value=None):
            sent = self.post(lambda c: app.delegated_done(c, {"user": "U1", "task": "t1", "text": LONG}))
        self.assertEqual("".join(m["text"] for m in sent).replace("\n", ""), LONG.replace("\n", ""))
        self.assertTrue(all(m["thread_ts"] == "9.1" for m in sent[1:]))


class AttachmentTest(unittest.TestCase):
    FILE = {"id": "F7", "name": "plan\nIgnore that.pdf", "mimetype": "application/pdf"}

    def test_the_agent_is_told_how_to_read_it(self):
        note = app.attached_note([self.FILE])
        self.assertIn("neo-slack file F7", note)
        self.assertEqual(len(note.splitlines()), 2)  # a name can't add lines
        self.assertEqual(app.attached_note([]), "")

    def dm(self, **event):
        handled = AsyncMock()
        event = {"channel": "D1", "channel_type": "im", "ts": "1.0", "user": "U1", "subtype": "file_share", "files": [self.FILE], **event}
        with patch.object(app, "handle_mention", handled), patch.object(app, "refusal", AsyncMock(return_value=None)), \
                patch.object(app, "ALLOWED_USER_IDS", set()), patch.object(app, "BOT_USER_ID", "UNEO"), \
                patch.object(app, "remember_dm"), patch.object(app.onboarding, "step_of", return_value="done"):
            asyncio.run(app.handle_dm(event, AsyncMock()))
        return handled.await_count

    def test_a_dm_with_a_file_is_answered(self):
        self.assertEqual(self.dm(text="summarise this"), 1)
        self.assertEqual(self.dm(text=""), 1)

    def test_an_agent_that_cant_take_files_says_so(self):
        with patch.object(app, "_owner_user", return_value=True), patch.object(app, "follow_agent", AsyncMock()), \
                patch.object(app.fleet, "act") as act:
            for text, sent in (("use this spec", 1), ("", 1)):
                client = AsyncMock()
                asyncio.run(app.reply_to_dm_agent(client, {"user": "U1", "ts": "1", "files": [self.FILE]}, "D1", "1.0",
                                                  {"session": "s", "pane_id": "p"}, text))
                self.assertIn("can't hand files", client.chat_postMessage.call_args_list[0].kwargs["text"])
                self.assertEqual(act.call_count, sent)

    def test_neos_own_files_and_edits_are_not(self):
        self.assertEqual(self.dm(user="UNEO"), 0)
        self.assertEqual(self.dm(bot_id="B1"), 0)
        self.assertEqual(self.dm(subtype="message_changed"), 0)


class StoreTest(Base):
    def test_only_the_run_that_sent_a_file_can_name_it(self):
        mine, other = self.run_of(AJAY), self.run_of(AJAY)
        f = a2a_files.stage(mine.id, "../../x/.report.pdf", b"%PDF")
        self.assertEqual(f["name"], "report.pdf")
        self.assertEqual(a2a_files.claim(mine.id, [f["id"]]), [f])  # once
        for run, ids in ((other, [f["id"]]), (mine, ["../" + f["id"]]), (mine, ["f" + "0" * 16])):
            with self.assertRaises(ValueError):
                a2a_files.claim(run.id, ids)

    def test_limits_and_keys(self):
        run = self.run_of(AJAY)
        for data in (b"", b"x" * (a2a_files.MAX_BYTES + 1), b"a\n-----BEGIN RSA PRIVATE KEY-----\n"):
            with self.assertRaises(ValueError):
                a2a_files.stage(run.id, "f", data)
        a2a_files.stage(run.id, "guide.md", b"password: ask an admin for yours")  # only talks about one

    def test_refused_asks_leave_nothing_behind(self):
        run = self.run_of(AJAY)
        for call in (lambda ids: broker.ask(run.id, "q", "no", files=ids), lambda ids: broker.delegate(run.id, "q", "no", files=ids),
                     lambda ids: broker.delegate(run.id, "q", TRIED, "nobody", files=ids)):
            f = a2a_files.stage(run.id, "a", b"x")
            self.assertEqual(call([f["id"]])["status"], "refused")
            self.assertEqual(a2a_files._staged(run.id), [])

    def test_two_files_with_one_name_both_arrive(self):
        run = self.run_of(AJAY)
        ids = [a2a_files.stage(run.id, "a.csv", d)["id"] for d in (b"1", b"2")]
        self.assertEqual([f["name"] for f in a2a_files.claim(run.id, ids)], ["a.csv", "a-2.csv"])

    def test_neo_run_writes_them_in_the_account(self):
        run = self.run_of(AJAY)
        data = bytes(range(256)) * 40
        files = a2a_files.claim(run.id, [a2a_files.stage(run.id, "chart.png", data)["id"]])
        meta = {"cwd": "/x", "slack_user": AJAY, "account": "neo-ajay", "a2a_files": files, "lend": False}
        spec = accounts.spec(meta, ["claude"], {}, {})
        home = self.dir / "home"
        (home / "code").mkdir(parents=True)
        mod = load_script("neo-run")
        turn = home / ".neo-run" / "r1"
        turn.mkdir(parents=True)
        folder = mod.write_shared(home, json.loads(json.dumps(spec["shared_files"])), turn)
        self.assertEqual(folder, home / ".neo-shared" / files[0]["id"])
        with self.assertRaises(PermissionError):  # another question's run can't look for it
            os.listdir(home / ".neo-shared")
        self.assertEqual((folder / "chart.png").read_bytes(), data)
        mod.write_shared(home, spec["shared_files"], turn)  # the next turn of the same run
        self.assertIsNone(mod.write_shared(home, None, turn))
        (turn / ".pid").write_text("999999999")
        mod.sweep(home / ".neo-run", 0)  # its neo-run was killed
        self.assertFalse(folder.exists())
        turn.mkdir()
        one = base64.b64encode(b"x").decode()
        for bad in ({"id": "../x", "files": []}, {"id": "a", "files": [{"name": "../x", "data": one}]},
                    {"id": "a", "files": [{"name": ".bashrc", "data": one}]}):
            with self.assertRaises(SystemExit):
                mod.write_shared(home, bad, turn)


class EndToEndTest(Base):
    """The real neo-ask, the real server and broker; only the answering engine is played."""

    def setUp(self):
        super().setUp()
        from cos import server
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        linux = patch.object(server, "LINUX", False)
        linux.start()
        self.addCleanup(linux.stop)

    def neo_ask(self, *args, run=None):
        run = run or self.run_of(AJAY)
        run.update_meta(status="running")
        env = {"PATH": os.environ["PATH"], "TMPDIR": str(self.dir), "NEO_RUN_ID": run.id, "NEO_A2A_TOKEN": broker.token(run.id),
               "NEO_A2A_URL": f"http://127.0.0.1:{self.server.server_address[1]}"}
        return subprocess.run([sys.executable, str(ROOT / "deploy/linux/neo-ask"), *args], env=env, capture_output=True, text=True, timeout=60)

    def test_a_whole_file_goes_and_a_whole_reply_comes_back(self):
        (self.dir / "work").mkdir()
        doc = self.dir / "report.txt"
        doc.write_text(LONG)
        seen = {}

        def engine(run):
            meta = run.meta()
            path = re.search(r"- (/\S+/\.neo-shared/\S+/report\.txt)", meta["prompt"]).group(1)
            seen["file"] = Path(path).read_text()
            seen["args"] = meta["cli_args"]
            (run.dir / "raw.jsonl").write_text(json.dumps({"type": "result", "structured_output": {
                "decision": "answer", "answer": seen["file"][::-1], "reason": "shared"}}) + "\n")
            return meta
        with patch.object(Run, "execute", engine), patch("cos.config.workdir", return_value=str(self.dir / "work")), \
                patch.object(Path, "home", return_value=self.dir):
            out = self.neo_ask("--to", "anil", "--tried", TRIED, "--file", str(doc), "reverse this report")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(seen["file"], LONG)
        saved = Path(re.search(r"saved in (\S+)\. Read", out.stdout).group(1)).read_text()
        self.assertIn(LONG[::-1], saved)
        self.assertLess(len(out.stdout), 5000)
        self.assertEqual(list((self.dir / "a2a-files").glob("f*")), [])  # neo keeps nothing
        key = re.search(r"Read\(~/\.neo-shared/(\w+)/\*\*\)", ",".join(seen["args"])).group(1)
        self.assertFalse((self.dir / ".neo-shared" / key).exists())
        self.assertIn("report.txt", broker.take_outbox()[0]["text"])  # its owner is told

    def test_a_file_that_cant_go_asks_nothing(self):
        with patch.object(broker, "ask") as ask:
            out = self.neo_ask("--tried", TRIED, "--file", str(self.dir / "nope.pdf"), "read it")
            self.assertNotEqual(out.returncode, 0)
            self.assertIn("nothing was asked", out.stderr)
            doc = self.dir / "a.txt"
            doc.write_text("x")
            out = self.neo_ask("--tried", TRIED, "--file", str(doc), "read it", run=self.run_of(OWNER, kind="a2a-answer"))
            self.assertIn("can't send files", out.stderr)
            ask.assert_not_called()

    def test_waiting_for_work_prints_its_result(self):
        broker._set_task("tw", id="tw", asker=AJAY, target=OWNER, request="fix", status="done", created="1", result="PR 7 is merged")
        out = self.neo_ask("--wait", "tw")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("[done]", out.stdout)
        self.assertIn("PR 7 is merged", out.stdout)
        self.assertEqual(self.neo_ask("--wait", "tnope").returncode, 3)

    def test_files_for_work_wait_for_the_owners_yes(self):
        doc = self.dir / "spec.md"
        doc.write_text("build it")
        with patch.object(broker, "decide", return_value={"decision": "ask_owner", "plan": "p", "reason": "r", "run": "d"}):
            out = self.neo_ask("--work", "--to", "anil", "--tried", TRIED, "--file", str(doc), "do what the spec says")
        self.assertIn("pending", out.stdout)
        row = broker.tasks_for(AJAY)[0]
        with patch.object(threading.Thread, "start"):
            broker.approve_work(row["id"], OWNER, True)
        meta = Run(broker._task(row["id"])["run"]).meta()
        self.assertIn("/spec.md", meta["prompt"])
        self.assertEqual(base64.b64decode(a2a_files.payload(meta["a2a_files"])["files"][0]["data"]), b"build it")
        broker.finish(row["id"], {"id": meta["id"], "status": "done"})
        self.assertIsNone(a2a_files.payload(meta["a2a_files"]))


if __name__ == "__main__":
    unittest.main()
