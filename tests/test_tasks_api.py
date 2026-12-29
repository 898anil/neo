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

    def test_the_lean_overview_leaves_out_findings(self):
        with patch("cos.watches.open_findings", return_value=[{"id": "f1", "title": "t"}]):
            self.assertNotIn("findings", self.ask("/api/overview?view=lean")[1])
            self.assertEqual(self.ask("/api/overview")[1]["findings"], [{"id": "f1", "title": "t"}])


if __name__ == "__main__":
    unittest.main()
