"""Pages agents make to explain something: the instructions, and the links in Slack answers."""

import unittest

import commands
from cos import config

URL = "https://neo.example"


class PageLinksTest(unittest.TestCase):
    def link(self, text, url=URL):
        return commands.page_links(text, url, "r1")

    def test_a_named_page_becomes_a_link(self):
        want = "Page: [why-it-failed](https://neo.example/#/run/r1/page/why-it-failed.neo.html)".replace("[why-it-failed]", "[why it failed]")
        for path in ("~/neo-pages/why-it-failed.neo.html", "`~/neo-pages/why-it-failed.neo.html`", "/home/x/why-it-failed.neo.html", "why-it-failed.neo.html"):
            self.assertEqual(self.link(f"Page: {path}"), want)
        self.assertEqual(self.link("Page: a.neo.html."), "Page: [a](https://neo.example/#/run/r1/page/a.neo.html).")

    def test_a_markdown_link_keeps_its_words(self):
        self.assertEqual(self.link("[the why](~/neo-pages/a.neo.html)"), "[the why](https://neo.example/#/run/r1/page/a.neo.html)")

    def test_linking_twice_changes_nothing(self):
        once = self.link("Page: ~/neo-pages/a.neo.html")
        self.assertEqual(self.link(once), once)

    def test_everything_else_stays(self):
        for text in ("`open ~/neo-pages/a.neo.html`", "```\nrm ~/neo-pages/a.neo.html\n```", "```\nrm a.neo.html", "https://neo.example/#/run/r1/page/a.neo.html",
                     "[x](https://a.com/a.neo.html)", "see index.html", "https://x.com/a.neo.html", "a.neo.html.bak", "no page"):
            self.assertEqual(self.link(text), text)
        self.assertEqual(self.link("Page: a.neo.html", None), "Page: a.neo.html")


class BriefTest(unittest.TestCase):
    def test_every_agent_is_told(self):
        self.assertIn(".neo.html", config.agent_brief())
