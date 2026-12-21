"""Talking to neo without commands: plain-text requests about neo, the guided first-time setup by DM,
and each person's Home tab."""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cos import home_tab, intent, onboarding, people  # noqa: E402

OWNER, AJAY = "UOWNER1", "UAJAY01"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.env = patch.dict(os.environ, {"COS_HOME": str(self.dir), "NEO_PEOPLE_DIR": str(self.dir / "people"),
                                           "NEO_ACCOUNTS_FILE": str(self.dir / "accounts.json"),
                                           "NEO_OWNER_USER": OWNER, "NEO_OWNER_NAME": "Anil"})
        self.env.start()

    def tearDown(self):
        self.env.stop()


class IntentTest(Base):
    def test_only_short_messages_that_mention_neo_things_cost_a_call(self):
        self.assertTrue(intent.likely("send my brief at 8"))
        self.assertTrue(intent.likely("connect my github"))
        self.assertFalse(intent.likely("fix the flaky test in backie"))
        self.assertFalse(intent.likely("watch " + "x" * 500))

    def test_answers_neo_cant_act_on_are_tasks(self):
        self.assertIsNone(intent.check({"intent": "none"}))
        self.assertIsNone(intent.check({"intent": "connect", "tool": "jira"}))
        self.assertIsNone(intent.check({"intent": "brief_time", "time": ""}))
        self.assertIsNone(intent.check({"intent": "watch_add", "name": "ci", "what": ""}))
        self.assertIsNone(intent.check("connect"))
        self.assertEqual(intent.check({"intent": "watch_add", "name": "ci", "what": "CI failures", "every": 5})["every"], 30)
        self.assertEqual(intent.check({"intent": "connect", "tool": "gh"})["tool"], "gh")


class OnboardingTest(Base):
    def test_plain_replies_answer_the_step(self):
        self.assertEqual(onboarding.reply("claude", "use anil's for now"), "skip")
        self.assertEqual(onboarding.reply("claude", "yes please"), "connect")
        self.assertEqual(onboarding.reply("gh", "later"), "skip")
        self.assertEqual(onboarding.reply("brief", "8:30am"), "08:30")
        self.assertEqual(onboarding.reply("brief", "7 pm"), "19:00")
        self.assertEqual(onboarding.reply("brief", "no brief thanks"), "off")
        self.assertIsNone(onboarding.reply("claude", "fix the flaky login test in backie and open a PR please"))
        self.assertIsNone(onboarding.reply("brief", "hello"))
        # the whole message must be the answer (review 2026-10-29)
        for step, text in (("claude", "ok go ahead and merge it"), ("claude", "go fix the flaky test"),
                           ("claude", "connect my github"), ("gh", "no, wrong branch"), ("brief", "add 2 more tests"),
                           ("brief", "fix PR 7"), ("brief", "retry step 3"), ("brief", "7")):
            self.assertIsNone(onboarding.reply(step, text), (step, text))

    def test_one_welcome_however_many_messages_arrive(self):
        self.assertTrue(onboarding.claim(AJAY))
        self.assertFalse(onboarding.claim(AJAY))
        self.assertEqual(onboarding.step_of(AJAY), "claude")

    def test_typed_answers_lapse(self):
        onboarding.set_step(AJAY, "brief", "5.5")
        self.assertEqual(onboarding.step_ts(AJAY), "5.5")
        onboarding.STATE.update(lambda d: d[AJAY].update(at=0))
        self.assertIsNone(onboarding.step_ts(AJAY))

    def test_steps_in_order_and_whose_login_is_offered(self):
        self.assertEqual([onboarding.next_step(s) for s in onboarding.STEPS], ["gh", "brief", "done"])
        text, blocks = onboarding.message("claude", "Anil", True, False)
        labels = [e["text"]["text"] for e in blocks[-1]["elements"]]
        self.assertEqual(labels, ["Connect my Claude", "Use Anil's for now"])
        _, blocks = onboarding.message("gh", "Anil", True, False)
        self.assertEqual(blocks[-1]["elements"][1]["text"]["text"], "Skip for now")  # GitHub isn't lent to them

    def test_choices_move_them_through_the_steps(self):
        import app
        posted = []
        client = AsyncMock()
        client.chat_postMessage.side_effect = lambda **kw: posted.append(kw) or {"ts": "1.1", "channel": "D1"}
        onboarding.set_step(AJAY, "claude")

        async def go():
            with patch.object(app, "handle_login", AsyncMock()) as login, patch.object(app, "publish_home", AsyncMock()):
                await app.onboarding_choice(client, AJAY, "D1", "claude", "connect")
                login.assert_awaited_once()
                self.assertEqual(login.await_args.args[4].engine, "claude")
                await app.onboarding_choice(client, AJAY, "D1", "claude", "skip")  # an old button: ignored
                await app.onboarding_choice(client, AJAY, "D1", "gh", "skip")
                await app.onboarding_choice(client, AJAY, "D1", "brief", "08:00")
        asyncio.run(go())
        self.assertEqual(onboarding.step_of(AJAY), "done")
        self.assertEqual(people.daily(AJAY, "brief"), (8, 0))
        self.assertIn("You're set", posted[-1]["text"])


class HomeTabTest(Base):
    def test_their_page(self):
        view = home_tab.view("Ajay", {"claude": "own", "codex": "lent", "gh": "none"}, "09:00", None,
                             [{"title": "fix login", "status": "done", "url": "https://s/1"}],
                             [{"id": "ci-abc", "name": "ci", "every": 60}], "Anil")
        text = str(view)
        self.assertEqual(view["type"], "home")
        self.assertIn("Hi Ajay", text)
        self.assertIn("using Anil's for now", text)
        self.assertIn("fix login", text)
        self.assertIn("home_watch_remove_ci-abc", text)
        brief = next(e for b in view["blocks"] if b["type"] == "actions" for e in b["elements"] if e["type"] == "static_select")
        self.assertEqual(brief["initial_option"]["value"], "09:00")
        self.assertNotIn("web dashboard", text)

    def test_their_page_says_which_account_each_sign_in_is(self):
        view = home_tab.view("Ajay", {"claude": "own", "codex": "own", "gh": "none",
                                      "who": {"claude": "ajay@acme.com", "codex": "ajay@chatgpt.com", "gh": "stale"}},
                             None, None, [], [])
        text = str(view)
        self.assertIn("your own account: ajay@acme.com", text)
        self.assertIn("your own account: ajay@chatgpt.com", text)
        self.assertNotIn("stale", text)  # only a sign-in of their own shows who it is
        self.assertIn("*Doppler*  :hourglass:", text)  # a tool with no state still renders


class ActThenUndoTest(Base):
    def test_a_plain_request_changes_the_setting_and_undo_puts_it_back(self):
        import app
        people.save(AJAY, AJAY, brief="09:00")
        client = AsyncMock()
        posted = []
        client.chat_postMessage.side_effect = lambda **kw: posted.append(kw) or {"ts": "2.2"}

        async def go():
            with patch.object(app, "publish_home", AsyncMock()), patch.object(app, "may_use", AsyncMock(return_value=True)):
                await app.handle_intent(client, "C1", "1.0", AJAY, {"intent": "brief_time", "time": "08:00"})
                self.assertEqual(people.daily(AJAY, "brief"), (8, 0))
                token = posted[-1]["blocks"][0]["elements"][0]["value"]
                body = {"user": {"id": "USOMEONE"}, "actions": [{"value": token}], "channel": {"id": "C1"}, "message": {"ts": "2.2"}}
                await app.on_undo(AsyncMock(), body, client)  # not theirs
                self.assertEqual(people.daily(AJAY, "brief"), (8, 0))
                await app.on_undo(AsyncMock(), {**body, "user": {"id": AJAY}}, client)
        asyncio.run(go())
        self.assertEqual(people.daily(AJAY, "brief"), (9, 0))

    def test_removing_a_watch_by_name_only_finds_theirs(self):
        import app
        from cos import watches
        watches.save({"name": "ci failures", "instructions": "x", "every": 60, "hours": "work", "owner": AJAY})
        watches.save({"name": "ci failures", "instructions": "x", "every": 60, "hours": "work", "owner": OWNER})
        req, undo, _ = app._commands_for(AJAY, {"intent": "watch_remove", "name": "CI failures"})
        self.assertEqual(watches.get(req.target)["owner"], AJAY)
        self.assertEqual(undo["op"], "watch_removed")
        req, _, ask = app._commands_for(AJAY, {"intent": "watch_remove", "name": "deploys"})
        self.assertIsNone(req)
        self.assertIn("Which watch", ask)


class ReviewFixesTest(Base):
    def test_undo_brings_a_removed_watch_back_as_it_was(self):
        import app
        from cos import watches
        mine = watches.save({"name": "ci failures", "instructions": "x", "every": 60, "hours": "work", "owner": AJAY})
        client = AsyncMock()
        posted = []
        client.chat_postMessage.side_effect = lambda **kw: posted.append(kw) or {"ts": "2.2"}

        async def go():
            with patch.object(app, "publish_home", AsyncMock()), patch.object(app, "may_use", AsyncMock(return_value=True)):
                await app.handle_intent(client, "C1", "1.0", AJAY, {"intent": "watch_remove", "name": "ci failures"})
                self.assertIsNone(watches.get(mine["id"]))
                token = posted[-1]["blocks"][0]["elements"][0]["value"]
                await app.on_undo(AsyncMock(), {"user": {"id": AJAY}, "actions": [{"value": token}],
                                                "channel": {"id": "C1"}, "message": {"ts": "2.2"}}, client)
        asyncio.run(go())
        back = watches.get(mine["id"])
        self.assertEqual((back["owner"], back["name"]), (AJAY, "ci failures"))

    def test_undo_for_a_watch_that_wasnt_made_deletes_nothing(self):
        import app
        from cos import watches
        existing = watches.save({"name": "ci failures", "instructions": "x", "every": 60, "hours": "work", "owner": AJAY})
        client = AsyncMock()
        posted = []
        client.chat_postMessage.side_effect = lambda **kw: posted.append(kw) or {"ts": "2.2"}

        async def go():
            with patch.object(app, "publish_home", AsyncMock()), \
                    patch.object(watches, "save", side_effect=ValueError("you already have 3 watches")):
                await app.handle_intent(client, "C1", "1.0", AJAY, {"intent": "watch_add", "name": "ci failures",
                                                                    "what": "CI", "every": 60})
        asyncio.run(go())
        self.assertFalse(any(p.get("blocks") for p in posted))  # no Undo offered
        self.assertIsNotNone(watches.get(existing["id"]))

    def test_a_code_for_an_ended_sign_in_never_becomes_a_task(self):
        import app
        app.SIGN_IN_THREADS.update(lambda d: d.update({"7.7": AJAY}))
        client = AsyncMock()
        event = {"channel": "D1", "channel_type": "im", "user": AJAY, "text": "abc123#def456ghi789jkl012mno345pqr678", "ts": "8.8",
                 "thread_ts": "7.7"}

        async def go():
            with patch.object(app, "refusal", AsyncMock(return_value=None)), patch.object(app, "handle_mention", AsyncMock()) as mention:
                await app.handle_dm(event, client)
                mention.assert_not_awaited()
        asyncio.run(go())
        self.assertIn("sign-in has ended", client.chat_postMessage.await_args.kwargs["text"])

    def test_a_second_sign_in_only_replaces_one_for_the_same_tool(self):
        import app

        class Waiting:
            def __init__(self, tool):
                self.user, self.tool, self.stopped = AJAY, tool, False

            def stop(self):
                self.stopped = True
        claude = Waiting("claude")
        app.LOGINS["1.1"] = claude

        async def go():
            with patch.object(app, "_account_of", AsyncMock(return_value="neo-ajay")), \
                    patch.object(app.logins, "begin", side_effect=RuntimeError("stop here")), \
                    patch.dict(os.environ, {"NEO_ACCOUNTS": "1"}):
                with self.assertRaises(RuntimeError):
                    await app.handle_login(AsyncMock(), "D1", None, AJAY, __import__("commands").Request("login", engine="gh"))
        asyncio.run(go())
        self.assertFalse(claude.stopped)
        self.assertIn("1.1", app.LOGINS)
        app.LOGINS.pop("1.1", None)

    def test_repos_named_like_memory_files_still_wait(self):
        from cos import learn
        with patch.dict(os.environ, {"NEO_MEMORY_DIR": str(self.dir / "memory")}):
            self.assertEqual(learn.add("x is y", "rule", repo="me", user=AJAY), learn.PENDING)
            self.assertEqual(learn.add("x is z", "rule", repo="team", user=AJAY), learn.PENDING)

    def test_login_commands_include_github(self):
        import commands
        self.assertEqual(commands.parse("login github").engine, "gh")
        self.assertEqual(commands.parse("logout gh").engine, "gh")


class DirectMessageTest(Base):
    def test_plain_text_in_a_dm_is_a_request(self):
        import app
        event = {"channel": "D1", "channel_type": "im", "user": AJAY, "text": "fix the flaky test", "ts": "5.5"}

        async def go():
            with patch.object(app, "handle_mention", AsyncMock()) as mention:
                await app.reply_to_dm_agent(AsyncMock(), event, "D1", None, None, "fix the flaky test")
                mention.assert_awaited_once()
        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()


class CosNameTest(Base):
    """Each person's neo posts with their name and a robot version of their profile photo."""

    def test_default_and_chosen_names(self):
        import app
        info = {"profile": {"real_name": "Ajay Arora", "image_72": "https://avatars.slack-edge.com/a.png"}}
        self.assertEqual(app.cos_name(AJAY, info), "Ajay's neo")
        self.assertEqual(app.cos_name(OWNER), "Anil's neo")
        people.save(AJAY, AJAY, cos_name="Friday")
        self.assertEqual(app.cos_name(AJAY, info), "Friday")
        self.assertEqual(app.cos_name("UNOBODY1"), "neo")
        self.assertEqual(app.cos_name("UYOSH01", {"profile": {"display_name": "yosh"}}), "Yosh's neo")

    def test_posts_speak_as_the_neo_they_are_for_and_otherwise_as_neo(self):
        import app
        sent = []

        async def fake_post(self, **kwargs):
            sent.append(kwargs)
            return {"ok": True, "ts": "1.1"}

        async def go():
            client = app.AsyncWebClient(token="xoxb-test")
            with patch.object(app, "_slack_post", fake_post), \
                    patch.object(app, "slack_user", AsyncMock(return_value={"profile": {
                        "real_name": "Ajay Arora", "image_72": "https://avatars.slack-edge.com/a.png"}})), \
                    patch.object(app.robot_avatar, "url_for", return_value="https://neo.example/neo-avatar/robot.png"):
                app._COS_ICONS.clear()
                app.SPEAKER.set(None)
                await client.chat_postMessage(channel="C1", text="alert RCA")
                app.SPEAKER.set(AJAY)
                await client.chat_postMessage(channel="C1", text="your task")
                await client.chat_postMessage(channel="C1", text="named", username="custom")
                await client.chat_postMessage(channel="C1", text="conflicting icon", icon_url="https://example.com/person.png")
        asyncio.run(go())
        self.assertNotIn("username", sent[0])
        self.assertEqual((sent[1]["username"], sent[1]["icon_url"]), ("Ajay's neo", "https://neo.example/neo-avatar/robot.png"))
        self.assertEqual(sent[2]["username"], "custom")
        self.assertEqual(sent[3]["icon_url"], "https://neo.example/neo-avatar/robot.png")

    def test_keeps_person_recognizable_if_robot_avatar_is_unavailable(self):
        import app
        async def go():
            with patch.object(app, 'slack_user', AsyncMock(return_value={'profile': {
                    'real_name': 'Ajay Arora', 'image_72': 'https://avatars.slack-edge.com/a.png'}})), \
                 patch.object(app.robot_avatar, 'url_for', side_effect=OSError('offline')):
                app._COS_ICONS.clear()
                identity = await app._identity(AJAY)
            self.assertEqual(identity['icon_url'], 'https://avatars.slack-edge.com/a.png')
        asyncio.run(go())

    def test_renaming_in_plain_words_is_a_request_about_neo(self):
        self.assertTrue(intent.likely("call my neo Friday"))
        self.assertTrue(intent.likely("rename my assistant to Jarvis"))
        self.assertEqual(people._check("cos_name", "  Friday  "), "Friday")

    def test_home_tab_says_its_name(self):
        view = home_tab.view("Ajay", {}, None, None, [], [], cos="Ajay's neo")
        self.assertIn("*Ajay's neo*", view["blocks"][1]["text"]["text"])


class DmChannelTest(Base):
    """A post to a person by user id, with a custom name, would land in Slackbot's DM: use their DM with neo."""

    def test_named_posts_go_to_the_dm_channel_and_unknown_ones_post_as_neo(self):
        import app
        sent = []

        async def fake_post(self, **kwargs):
            sent.append(dict(kwargs))
            return {"ok": True, "ts": "1.1", "channel": "DAJAY01"}

        async def go():
            client = app.AsyncWebClient(token="xoxb-test")
            with patch.object(app, "_slack_post", fake_post), \
                    patch.object(app, "slack_user", AsyncMock(return_value={"profile": {"real_name": "Ajay Arora"}})):
                app._COS_ICONS.clear()
                app.SPEAKER.set(AJAY)
                await client.chat_postMessage(channel=AJAY, text="first")   # DM not known yet: plain neo
                await client.chat_postMessage(channel=AJAY, text="second")  # learnt from the first reply
                await client.chat_postMessage(channel="C1", text="in a channel")
        asyncio.run(go())
        self.assertEqual((sent[0]["channel"], sent[0].get("username")), (AJAY, None))
        self.assertEqual((sent[1]["channel"], sent[1]["username"]), ("DAJAY01", "Ajay's neo"))
        self.assertEqual(sent[2]["username"], "Ajay's neo")

    def test_opening_home_or_a_dm_teaches_the_channel(self):
        import app
        app.remember_dm(AJAY, "DXYZ")
        app.remember_dm(AJAY, "C123")  # not a DM: ignored
        self.assertEqual(app.DM_CHANNELS.read()[AJAY], "DXYZ")
