"""Safety checks for the optional mailbox connector."""

import unittest
from unittest.mock import patch

from cos import mailbox_connector
from tests.test_broker import Base, AJAY, TRIED
from cos import broker


class VersionTest(unittest.TestCase):
    def test_refuses_an_unreviewed_revision(self):
        with patch.object(mailbox_connector.subprocess, "check_output", return_value="0" * 40):
            with self.assertRaises(RuntimeError):
                mailbox_connector.check_version("/neo")

    def test_accepts_the_pinned_revision(self):
        with patch.object(mailbox_connector.subprocess, "check_output", return_value=mailbox_connector.PINNED_REVISION):
            mailbox_connector.check_version("/neo")


class PrincipalTest(unittest.IsolatedAsyncioTestCase):
    async def test_uses_only_local_binding_and_neo_authorization(self):
        seen = []

        async def may_use(user):
            seen.append(user)
            return user == "UAUTH01"

        self.assertEqual(await mailbox_connector.principal_for("chakor", {"chakor": "UAUTH01"}, may_use), "UAUTH01")
        self.assertEqual(seen, ["UAUTH01"])

    async def test_unknown_or_denied_peer_is_refused(self):
        async def denied(_user):
            return False

        self.assertIsNone(await mailbox_connector.principal_for("unknown", {"chakor": "UAUTH01"}, denied))
        self.assertIsNone(await mailbox_connector.principal_for("chakor", {"chakor": "UAUTH01"}, denied))

    async def test_payload_cannot_choose_a_principal(self):
        async def allowed(_user):
            return True
        item = {"id": "task-1", "peer": "chakor", "body": '{"question":"q","tried":"enough detail", "principal":"UOTHER1"}'}
        with patch.object(broker, "ask_external") as ask:
            result = await mailbox_connector.handle(item, {"chakor": "UAUTH01"}, allowed)
        self.assertEqual(result["status"], "refused")
        ask.assert_not_called()

    async def test_bound_principal_reaches_broker(self):
        async def allowed(_user):
            return True
        item = {"id": "task-1", "peer": "chakor", "body": '{"question":"q","tried":"enough detail"}'}
        with patch.object(broker, "ask_external", return_value={"status": "answered"}) as ask:
            await mailbox_connector.handle(item, {"chakor": "UAUTH01"}, allowed)
        self.assertEqual(ask.call_args.args[0], "UAUTH01")


class BrokerTest(Base):
    def test_authorized_external_question_uses_broker_screening(self):
        with patch.object(broker, "answer", return_value={"decision": "answer", "answer": "a safe answer", "reason": ""}):
            out = broker.ask_external(AJAY, "mailbox:task-1", "What is the status?", TRIED, "anil")
        self.assertEqual(out["status"], "answered")

    def test_external_question_keeps_try_first_requirement(self):
        out = broker.ask_external(AJAY, "mailbox:task-2", "What is the status?", "nothing", "anil")
        self.assertEqual(out["status"], "refused")

    def test_denial_and_pending_are_not_converted_to_answers(self):
        for decision, expected in (("deny", "denied"), ("ask_owner", "pending")):
            with self.subTest(decision=decision), patch.object(broker, "answer", return_value={"decision": decision, "answer": "held", "reason": "policy"}):
                out = broker.ask_external(AJAY, "mailbox:" + decision, "What is the status?", TRIED, "anil")
                self.assertEqual(out["status"], expected)

    def test_flagged_answer_is_held_for_owner(self):
        with patch.object(broker, "answer", return_value={"decision": "answer", "answer": "secret", "reason": ""}), patch.object(broker, "screen", return_value="credential"):
            out = broker.ask_external(AJAY, "mailbox:flagged", "What is the status?", TRIED, "anil")
        self.assertEqual(out["status"], "pending")
        self.assertNotIn("secret", out["text"])
