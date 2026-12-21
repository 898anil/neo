"""The owner changes other people's neos (cos/control.py); nobody else can."""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cos import accounts, broker, control, intent, learn, people, watches  # noqa: E402

OWNER, AJAY, YOSH = "UOWNER1", "UAJAY01", "UYOSH01"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        env = patch.dict(os.environ, {"COS_HOME": str(self.dir), "NEO_PEOPLE_DIR": str(self.dir / "people"),
                                      "NEO_ACCOUNTS_FILE": str(self.dir / "accounts.json"), "NEO_MEMORY_DIR": str(self.dir / "memory"),
                                      "NEO_OWNER_USER": OWNER, "NEO_OWNER_NAME": "Anil"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("NEO_ACCOUNTS", None)
        accounts._save_registry({OWNER: "neo-anil", AJAY: "neo-ajay", YOSH: "neo-yosh"})
        self.posted = []

    def say(self, user, found, undo_by=None):
        import app
        client = AsyncMock()
        client.chat_postMessage.side_effect = lambda **kw: self.posted.append(kw) or {"ts": "2.2"}

        async def go():
            with patch.object(app, "publish_home", AsyncMock()), patch.object(app, "may_use", AsyncMock(return_value=True)):
                await app.handle_intent(client, "C1", "1.0", user, intent.check(found))
                if undo_by:
                    token = next(b for p in self.posted for b in p.get("blocks") or [] if b["type"] == "actions")["elements"][0]["value"]
                    await app.on_undo(AsyncMock(), {"user": {"id": undo_by}, "actions": [{"value": token}], "channel": {"id": "C1"},
                                                    "message": {"ts": "2.2"}}, client)
                await asyncio.sleep(0)
        asyncio.run(go())


class ResolveTest(Base):
    def test_names_accounts_mentions_and_everyone(self):
        self.assertEqual(control.resolve(["Ajay's", "neo-yosh"]), ([AJAY, YOSH], []))
        self.assertEqual(control.resolve([f"<@{YOSH}>"]), ([YOSH], []))
        self.assertEqual(control.resolve(["everyone"]), ([AJAY, YOSH], []))
        self.assertEqual(control.resolve(["Anil"]), ([OWNER], []))
        self.assertEqual(control.resolve(["zed"]), ([], ["zed"]))

    def test_a_chosen_name_never_takes_an_account(self):
        people.save(YOSH, YOSH, name="Ajay")
        self.assertEqual(control.resolve(["ajay"]), ([AJAY], []))


class MentionTest(Base):
    def test_a_mentioned_person_is_kept_and_neo_itself_is_not(self):
        import app
        import commands
        with patch.object(app, "BOT_USER_ID", "UBOT001"):
            self.assertEqual(app._naming_people(f"<@UBOT001> turn on auto-accept for <@{YOSH}>"), f"turn on auto-accept for <@{YOSH}>")
            req = commands.parse(app._naming_people(f"<@UBOT001|neo> set role <@{YOSH}> read-only"))
        self.assertEqual((req.field, req.target, req.prompt), ("role", YOSH, "read-only"))


class ChangeTest(Base):
    def test_the_owner_turns_on_auto_accept_for_two_and_they_hear_it(self):
        self.say(OWNER, {"intent": "auto_accept", "on": True, "who": ["Ajay", "Yosh"]})
        self.assertEqual([broker.auto_accepts(u) for u in (OWNER, AJAY, YOSH)], [False, True, True])
        self.assertEqual({p["channel"] for p in self.posted}, {"C1", AJAY, YOSH})

    def test_undo_puts_everyone_back_as_they_were(self):
        broker.set_auto_accept(AJAY, True)
        self.say(OWNER, {"intent": "auto_accept", "on": True, "who": ["everyone"]}, undo_by=OWNER)
        self.assertEqual([broker.auto_accepts(u) for u in (AJAY, YOSH)], [True, False])

    def test_nobody_else_can_and_their_own_neo_isnt_changed_instead(self):
        for who in (["Yosh"], ["everyone"], ["Anil"], ["zed"], ["Ajay", "Yosh"]):
            self.say(AJAY, {"intent": "auto_accept", "on": True, "who": who})
        self.assertEqual([broker.auto_accepts(u) for u in (OWNER, AJAY, YOSH)], [False] * 3)
        self.assertTrue(all("Only Anil" in p["text"] for p in self.posted))
        with self.assertRaises(PermissionError):
            control.apply(AJAY, YOSH, {"intent": "auto_accept", "on": True})
        with self.assertRaises(PermissionError):
            control.undo(AJAY, {"op": "auto_accept", "for": YOSH, "prev": True})

    def test_naming_yourself_is_your_own(self):
        self.say(AJAY, {"intent": "auto_accept", "on": True, "who": ["Ajay"]})
        self.assertTrue(broker.auto_accepts(AJAY))

    def test_one_unclear_name_changes_nothing(self):
        self.say(OWNER, {"intent": "auto_accept", "on": True, "who": ["Ajay", "zed"]})
        self.assertFalse(broker.auto_accepts(AJAY))
        self.assertIn("zed", self.posted[0]["text"])

    def test_settings_times_and_roles(self):
        self.say(OWNER, {"intent": "digest_time", "time": "19:00", "who": ["everyone"]})
        self.assertEqual((people.daily(AJAY, "digest"), people.daily(YOSH, "digest")), ((19, 0), (19, 0)))
        self.say(OWNER, {"intent": "setting", "field": "role", "value": "read-only", "who": ["Yosh"]})
        self.assertEqual(people.role(YOSH), "read-only")
        self.say(OWNER, {"intent": "setting", "field": "engine", "value": "nonsense", "who": ["Ajay"]})
        self.assertNotIn("engine", people.load(AJAY))

    def test_a_new_sharing_rule_keeps_the_old_limits(self):
        self.say(OWNER, {"intent": "sharing", "value": "Never share costs.", "who": ["Ajay"]})
        self.assertTrue(broker.policy(AJAY).startswith(broker.DEFAULT_POLICY))
        self.assertIn("Never share costs.", broker.policy(AJAY))
        with self.assertRaises(ValueError):
            control.apply(OWNER, AJAY, {"intent": "sharing", "value": "x" * 1500})

    def test_rules_and_watches_are_theirs(self):
        self.say(OWNER, {"intent": "remember", "what": "Always answer in bullets", "who": ["Ajay"]})
        self.assertIn("Always answer in bullets", learn.rules_file(AJAY).read_text())
        self.say(OWNER, {"intent": "watch_add", "name": "ci", "what": "failed CI runs", "every": 60, "who": ["Yosh"]})
        self.assertEqual([w["name"] for w in watches.owned_by(YOSH)], ["ci"])
        self.say(OWNER, {"intent": "watch_remove", "name": "ci", "who": ["Yosh"]})
        self.assertEqual(watches.owned_by(YOSH), [])

    def test_sign_ins_and_memory_stay_theirs_and_settings_come_by_dm(self):
        self.say(OWNER, {"intent": "connect", "tool": "gh", "who": ["Ajay"]})
        self.assertIn("each person's own", self.posted[0]["text"])
        self.posted.clear()
        self.say(OWNER, {"intent": "settings", "who": ["Ajay"]})
        self.assertEqual(self.posted[0]["channel"], OWNER)
        self.assertIn("Ajay's neo", self.posted[0]["text"])

    def test_a_malformed_who_is_never_taken_as_your_own(self):
        self.assertIsNone(intent.check({"intent": "auto_accept", "on": True, "who": "Ajay"}))


if __name__ == "__main__":
    unittest.main()
