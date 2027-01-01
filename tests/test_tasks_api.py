"""GET /api/tasks and the lean overview, as dashboard v2 asks for them."""

import unittest
from unittest.mock import patch

from tests.test_dashboard_people import Base


class TasksApiTest(Base):
    def ask(self, path):
        h = self.handler(path, headers={"Authorization": "Bearer owner-secret"})
        h.do_GET()
        return h.out[-1]

    def test_passes_the_search_on(self):
        with patch("cos.tasks.listing", return_value={"rows": [], "total": 0}) as listing:
            self.assertEqual(self.ask("/api/tasks?q=export%20bug&automatic=1"), (200, {"rows": [], "total": 0}))
            self.assertEqual(listing.call_args.kwargs, {"q": "export bug", "automatic": True})
            self.ask("/api/tasks")
            self.assertEqual(listing.call_args.kwargs, {"q": "", "automatic": False})

    def test_refuses_an_endless_search(self):
        self.assertEqual(self.ask("/api/tasks?q=" + "a" * 201)[0], 400)

    def test_needs_the_same_access_as_the_dashboard(self):
        h = self.handler("/api/tasks", headers={"Authorization": "Bearer wrong"})
        with patch("cos.tasks.listing") as listing:
            h.do_GET()
        listing.assert_not_called()

    def test_a_reminder_is_set_for_the_one_who_asks_and_only_with_sane_input(self):
        import json
        import time

        def later(body, token="owner-secret"):
            h = self.handler("/api/home/later", method="POST", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, body=json.dumps(body).encode())
            h.do_POST()
            return h.out[-1][0] if h.out else None

        until = time.time() + 3600
        self.assertEqual(later({"items": [{"key": "run:a", "at": 5}], "until": until}), 200)
        from cos import reminders
        self.assertEqual(list(reminders.STORE.read()), ["owner|run:a"])
        for bad in ({}, {"items": []}, {"items": [{"at": 5}], "until": until}, {"items": [{"key": "run:a"}], "until": 5}, {"items": "x", "until": until}):
            self.assertEqual(later(bad), 400)
        self.assertNotEqual(later({"items": [{"key": "run:b"}], "until": until}, token="wrong"), 200)

        class Theirs:  # what a person's own dashboard may put off: their items, under their name
            _on_my_home = lambda self, user, key: key == "run:mine"  # noqa: E731
            _json = lambda self, data, status=200: ("ok", data)  # noqa: E731
            _error = lambda self, status, why: ("no", int(status))  # noqa: E731
        from cos.server import Handler
        Theirs._later = Handler._later
        post = lambda key: Handler._person_post(Theirs(), "UOTHER01", ["api", "home", "later"], {"items": [{"key": key, "at": 1}], "until": until})  # noqa: E731
        self.assertEqual(post("run:mine")[0], "ok")
        self.assertEqual(post("run:other"), ("no", 404))
        self.assertIn("UOTHER01|run:mine", reminders.STORE.read())

    def test_the_lean_overview_leaves_out_findings(self):
        with patch("cos.watches.open_findings", return_value=[{"id": "f1", "title": "t"}]):
            self.assertNotIn("findings", self.ask("/api/overview?view=lean")[1])
            self.assertEqual(self.ask("/api/overview")[1]["findings"], [{"id": "f1", "title": "t"}])

    def test_a_run_page_is_called_what_the_list_calls_it(self):
        from cos.config import OWNER_MESSAGE_MARK, THREAD_CONTEXT_HEAD
        from cos.server import page_run

        prompt = f"{THREAD_CONTEXT_HEAD}\nKim: export is broken\n\n{OWNER_MESSAGE_MARK}\nfix it"
        self.assertEqual(page_run({"id": "r", "prompt": prompt}, person=False)["title"], "export is broken \u00b7 fix it")
        self.assertEqual(page_run({"id": "r", "title": "Named", "prompt": prompt}, person=True)["title"], "Named")


if __name__ == "__main__":
    unittest.main()
