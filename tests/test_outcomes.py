"""What became of a task's work (cos/outcomes.py), the group each task lands in, and Remind me later (cos/reminders.py)."""

import json
import os
import subprocess
import unittest
from unittest.mock import patch

from cos import fleet, home, outcomes, reminders, tasks, urgent
from tests.test_tasks import OTHER, OWNER, Base, iso

PR = "https://github.com/acme/{}/pull/{}"
SHA, PROD = "a" * 40, "b" * 40


def info(state="OPEN", **kw):
    return {"state": state, "author": "sam", "draft": False, "created": 0, "merged": None, "review": None, "ci": "SUCCESS", "sha": SHA, "docs": False,
            "prod_files": False, **kw}


class OutcomesBase(Base):
    def setUp(self):
        super().setUp()
        outcomes._files.clear()
        outcomes._seen.clear()
        fleet.seen.reset()
        self.background = patch.object(outcomes, "refresh")
        self.background.start()

    def tearDown(self):
        self.background.stop()
        fleet.seen.reset()
        super().tearDown()

    def saw(self, run_id, url, at, kind="tool_result", **extra):
        from cos.runner import runs_dir

        with (runs_dir() / run_id / "events.jsonl").open("a") as fh:
            fh.write(json.dumps({"kind": kind, "ts": iso(at), "body": f"see {url}", **extra}) + "\n")

    def step(self, run_id, url, began, at):
        """A step that ran from `began` to `at` and then showed the link."""
        self.n += 1
        self.saw(run_id, "nothing", began, kind="tool_call", data={"tool_use_id": f"t{self.n}"})
        self.saw(run_id, url, at, data={"tool_use_id": f"t{self.n}"})

    def off(self, key, until, viewer=None, at=None):
        reminders.put_off(viewer, [{"key": key, "at": self.now if at is None else at}], until)

    def check(self, github, prod=None, contains=lambda *a: True):
        with patch.object(outcomes, "fetch", side_effect=lambda urls: {u: dict(github[u]) for u in urls if u in github}) as fetch, \
                patch.object(outcomes, "created", side_effect=lambda urls: {u: (github[u]["created"], github[u].get("author", "")) for u in urls if u in github}) as created, \
                patch.object(outcomes, "production", return_value=prod or {}), \
                patch.object(outcomes.deployed, "__defaults__", (contains,)):
            outcomes.check(tasks.worth_checking())
        return created.call_args.args[0], fetch.call_args.args[0]

    def row(self, run_id, viewer=None):
        return next(r for r in self.rows(viewer) if r["id"] == run_id)


class WhoOpenedItTest(OutcomesBase):
    def test_the_task_that_saw_the_link_as_it_was_created_not_one_that_read_it_later(self):
        made, read = self.run_(conclusion={"state": "done"}), self.run_(conclusion={"state": "answered"})
        url, at = PR.format("shop", 7), self.now - 9000
        self.saw(made, url, at + 4)
        self.saw(read, url, at + 60)
        self.check({url: info(created=at)})
        self.assertEqual([p["number"] for p in self.row(made)["prs"]], [7])
        self.assertEqual((self.row(read)["prs"], self.row(read)["group"], self.row(read)["word"]), ([], "close", "Done"))

    def test_an_old_pr_or_one_only_talked_about_is_nobodys(self):
        a = self.run_()
        old, said = PR.format("shop", 1), PR.format("shop", 2)
        self.saw(a, old, self.now)
        self.saw(a, said, self.now, kind="text")
        self.check({old: info(created=self.now - 9000), said: info(created=self.now)})
        self.assertEqual(self.row(a)["prs"], [])

    def test_a_reopened_conversation_keeps_its_prs(self):
        first, url = self.run_(), PR.format("shop", 7)
        self.saw(first, url, self.now)
        self.check({url: info(created=self.now)})
        second = self.run_()
        from cos.runner import Run
        Run(first).update_meta(continued_by=second)
        self.check({url: info(created=self.now)})
        self.assertEqual(len(self.row(second)["prs"]), 1)

    def test_a_reopened_conversation_keeps_what_was_not_settled(self):
        from cos.runner import Run
        for github, word in (({"created": self.now - 5000}, "May have an open PR"), ({"created": 0}, "Has a PR neo can't read")):
            first, url = self.run_(hours=3, slack_user=OTHER), PR.format("shop", self.n)
            self.saw(first, url, self.now)
            self.check({url: info(**github)})
            self.assertEqual(self.row(first, OTHER)["word"], word)
            second = self.run_(slack_user=OTHER)
            Run(first).update_meta(continued_by=second)
            for restarted in (False, True):
                if restarted:
                    outcomes._seen.clear()
                self.check({url: info(**github)})
                self.assertEqual(self.row(second, OTHER)["word"], word)

    def test_only_new_lines_are_read_and_a_half_written_one_waits(self):
        a = self.run_()
        from cos.runner import runs_dir
        path = runs_dir() / a / "events.jsonl"
        self.saw(a, PR.format("shop", 1), self.now)
        outcomes._links(path)
        whole = json.dumps({"kind": "tool_result", "ts": iso(self.now), "body": PR.format("shop", 2)})
        with path.open("a") as fh:
            fh.write(whole[:40])
        self.assertEqual(len(outcomes._links(path)), 1)
        with path.open("a") as fh:
            fh.write(whole[40:] + "\n")
        self.assertEqual(len(outcomes._links(path)), 2)

    def test_a_long_step_that_opened_a_pr_owns_it(self):
        a, url = self.run_(), PR.format("shop", 7)
        self.step(a, url, self.now - 1200, self.now)
        self.check({url: info(created=self.now - 1100)})
        self.assertEqual(self.row(a)["word"], "PR to review")

    def test_a_link_that_came_late_counts_when_the_login_is_that_persons(self):
        a, other = self.run_(hours=3), self.run_(hours=3, slack_user=OTHER)
        own, late, theirs = PR.format("shop", 1), PR.format("shop", 2), PR.format("shop", 3)
        self.saw(a, own, self.now - 9000)
        self.saw(a, late, self.now)
        self.saw(other, theirs, self.now)  # a colleague's PR that neo was asked to read
        self.check({own: info(created=self.now - 9000), late: info(created=self.now - 5000), theirs: info(created=self.now - 5000, author="kim")})
        self.assertEqual([len(self.row(a)["prs"]), len(self.row(other, OTHER)["prs"])], [2, 0])

    def test_a_late_link_with_no_login_to_compare_keeps_the_task_open_until_there_is_one(self):
        a = self.run_(hours=3, slack_user=OTHER)
        late, own = PR.format("shop", 1), PR.format("shop", 2)
        self.saw(a, late, self.now)
        github = {late: info(created=self.now - 5000), own: info("CLOSED", created=self.now)}
        for _ in range(2):
            self.check(github)
            self.assertEqual((self.row(a, OTHER)["group"], self.row(a, OTHER)["word"]), ("progress", "May have an open PR"))
        self.saw(a, own, self.now)
        self.check(github)
        self.assertEqual((self.row(a, OTHER)["word"], len(self.row(a, OTHER)["prs"])), ("PR to review", 2))

    def test_an_empty_answer_does_not_undo_what_was_known(self):
        a, url = self.run_(), PR.format("shop", 7)
        self.saw(a, url, self.now)
        self.check({url: info(created=self.now)})
        with patch.object(outcomes, "_due", return_value=True):
            self.check({url: {"state": None, "created": self.now}})
        self.assertEqual(self.row(a)["word"], "PR to review")

    def test_a_pr_github_will_not_show_keeps_the_task_open_and_is_asked_again(self):
        a, b, url = self.run_(), self.run_(), PR.format("secret", 7)
        self.saw(a, url, self.now)
        self.saw(b, url, self.now + 50)
        self.check({url: {"state": None, "created": 0}})
        self.assertEqual((self.row(a)["group"], self.row(b)["group"]), ("progress", "close"))
        with patch.object(outcomes.time, "time", return_value=self.now + 2 * 3600):
            self.check({url: info(created=self.now)})
        self.assertEqual(self.row(a)["word"], "PR to review")

    def test_what_cannot_change_is_not_asked_again(self):
        a = self.run_()
        read, live = PR.format("shop", 1), PR.format("shop", 2)
        self.saw(a, read, self.now)
        self.saw(a, live, self.now)
        github = {read: info(created=self.now - 9000), live: info("MERGED", created=self.now)}
        self.assertEqual(self.check(github, prod={"acme/shop": [PROD]}), ([read, live], [live]))  # details only of its own
        self.assertEqual(self.check(github), ([], []))


class PlaceTest(OutcomesBase):
    def placed(self, *prs, bucket="done", checked=True):
        return outcomes.place(bucket, {"prs": list(prs), "checked": checked})

    def test_each_kind_of_task(self):
        merged = lambda deploy: info("MERGED", deploy=deploy)  # noqa: E731
        for want, got in [
            (("you", "PR to review"), self.placed(info())),
            (("you", "Ready to merge"), self.placed(info(review="APPROVED"))),
            (("you", "CI failing"), self.placed(info(ci="FAILURE"), merged("live"))),
            (("you", "Changes requested"), self.placed(info(review="CHANGES_REQUESTED"))),
            (("you", "Draft PR"), self.placed(info(draft=True, ci="PENDING"))),
            (("progress", "CI running"), self.placed(info(ci="PENDING"))),
            (("progress", "Merged, not live yet"), self.placed(merged("live"), merged("waiting"))),
            (("progress", "Merged, deploy not confirmed"), self.placed(merged("live"), merged("unknown"))),
            (("progress", "Merged, deploy not confirmed"), self.placed(info("MERGED"))),
            (("close", "Live"), self.placed(merged("live"), merged("none"), info("CLOSED"))),
            (("close", "Merged"), self.placed(merged("none"))),
            (("close", "PR closed"), self.placed(info("CLOSED"))),
            (("close", "Done"), self.placed()),
            (("progress", "Has a PR neo can't read"), outcomes.place("done", {"prs": [], "checked": True, "hidden": True})),
            (("progress", "Open, idle"), outcomes.place("done", None)),
            (("progress", "Checking its PRs"), self.placed(checked=False)),
            (("you", "Your answer"), self.placed(merged("live"), bucket="needs")),
            (("you", "Failed"), self.placed(bucket="failed")),
            (("progress", "Working"), self.placed(info(), bucket="running")),
            (("progress", "Waiting on others"), self.placed(merged("live"), bucket="waiting")),
        ]:
            self.assertEqual(got, want)

    def test_never_safe_to_close_before_its_links_were_checked(self):
        a, url = self.run_(), PR.format("shop", 7)
        self.saw(a, url, self.now)
        self.assertEqual(self.row(a)["group"], "progress")
        self.check({})  # GitHub did not answer
        self.assertEqual(self.row(a)["group"], "progress")
        self.check({url: info("MERGED", created=self.now)}, prod={"acme/shop": [PROD]})
        self.assertEqual((self.row(a)["group"], self.row(a)["word"]), ("close", "Live"))
        self.saw(a, PR.format("shop", 8), self.now)  # it went on
        self.assertEqual(self.row(a)["group"], "progress")


class DeployedTest(unittest.TestCase):
    ENV = {"NEO_ON_MERGE_REPOS": "infra", "NEO_NO_DEPLOY_REPOS": "notes"}

    def said(self, repo, prod=None, contains=lambda *a: True, **kw):
        with patch.dict(os.environ, self.ENV):
            return outcomes.deployed(PR.format(repo, 1), info("MERGED", **kw), prod or {}, contains)

    def test_live_only_with_proof(self):
        prod = {"acme/shop": [PROD]}
        self.assertEqual(self.said("shop", prod), "live")
        self.assertEqual(self.said("shop", prod, lambda *a: False), "waiting")
        self.assertEqual(self.said("shop", prod, lambda *a: None), "unknown")
        self.assertEqual(self.said("shop"), "unknown")
        self.assertEqual(self.said("shop", {"acme/shop": [PROD, "c" * 40]}, lambda repo, sha, commit: commit == PROD), "waiting")  # one app of two
        self.assertEqual(self.said("shop", prod, sha=None), "unknown")

    def test_nothing_to_deploy_and_applied_on_merge(self):
        self.assertEqual(self.said("notes"), "none")
        self.assertEqual(self.said("shop", docs=True), "none")
        self.assertEqual(self.said("infra"), "none")
        self.assertEqual(self.said("infra", prod_files=True), "live")

    def test_reads_both_shapes_of_a_production_record(self):
        entries = [{"name": ".gitkeep", "object": {"text": ""}},
                   {"name": "a.json", "object": {"text": json.dumps({"source": {"repository": "Acme/Shop", "sha": SHA}})}},
                   {"name": "b.json", "object": {"text": json.dumps({"source_repository": "acme/site", "source_sha": PROD})}},
                   {"name": "c.json", "object": {"text": json.dumps({"source_repository": "acme/odd", "source_sha": "v1"})}}]
        with patch.dict(os.environ, {"NEO_PROD_SELECTIONS": "acme/infra:deploy/prod"}), \
                patch.object(outcomes, "_query", return_value=({"repository": {"object": {"entries": entries}}}, set())):
            self.assertEqual(outcomes.production(), {"acme/shop": [SHA], "acme/site": [PROD]})

    def test_github_answers(self):
        def ran(code, out):
            return patch.object(outcomes.subprocess, "run", return_value=subprocess.CompletedProcess([], code, out, ""))
        for code, out, want in [(0, "ahead\n", True), (0, "identical", True), (0, "diverged", False), (0, "behind", False), (1, "", None), (0, "?", None)]:
            with ran(code, out):
                self.assertIs(outcomes.contains("acme/shop", SHA, PROD), want)
        node = {"state": "MERGED", "isDraft": False, "createdAt": "2026-12-01T00:00:00Z", "mergedAt": "2026-12-01T01:00:00Z", "changedFiles": 1,
                "mergeCommit": {"oid": SHA}, "files": {"nodes": [{"path": "README.md"}]},
                "commits": {"nodes": [{"commit": {"statusCheckRollup": None}}]}}
        with ran(1, json.dumps({"data": {"p0": {"pullRequest": node}, "p1": None, "p2": None},
                                "errors": [{"type": "NOT_FOUND", "path": ["p1"]}, {"type": "TIMEOUT", "path": ["p2"]}]})):
            got = outcomes.fetch([PR.format("shop", 1), PR.format("secret", 2), PR.format("slow", 3)])
        self.assertTrue(got[PR.format("shop", 1)]["docs"])
        self.assertEqual(got[PR.format("secret", 2)], {"state": None})
        self.assertNotIn(PR.format("slow", 3), got)  # no answer is not "no such PR"
        with ran(1, "not json"):
            self.assertEqual(outcomes.fetch([PR.format("shop", 1)]), {})


class ShownTest(unittest.TestCase):
    def test_the_page_learns_what_holds_a_pr_up_and_whether_it_deploys(self):
        url = PR.format("design", 7)
        pr = {"url": url, "state": "OPEN", "ci": "SUCCESS", "draft": True, "review": "CHANGES_REQUESTED"}
        with patch.dict(os.environ, {"NEO_NO_DEPLOY_REPOS": ""}):
            row = outcomes.shown([pr])[0]
            self.assertEqual((row["draft"], row["review"], row["deploy"]), (True, "CHANGES_REQUESTED", None))
            self.assertEqual(outcomes.shown([{"url": url, "state": "OPEN", "docs": True}])[0]["deploy"], "none")
            self.assertEqual(outcomes.shown([{"url": url, "state": "MERGED", "deploy": "live"}])[0]["deploy"], "live")
        with patch.dict(os.environ, {"NEO_NO_DEPLOY_REPOS": "design"}):
            self.assertEqual(outcomes.shown([pr])[0]["deploy"], "none")


class RemindersTest(OutcomesBase):
    def test_off_the_page_until_its_time_then_first(self):
        rows = [{"key": "run:a", "at": self.now - 50}, {"key": "run:b", "at": self.now - 50}]
        self.off("run:b", self.now + 3600)
        self.assertEqual(([r["key"] for r in reminders.split(None, rows, self.now)[0]], reminders.split(None, rows, self.now)[1]), (["run:a"], 1))
        shown, later = reminders.split(None, rows, self.now + 3601)
        self.assertEqual(([r["key"] for r in shown], later), (["run:b", "run:a"], 0))
        self.assertTrue(shown[0]["reminded_at"])

    def test_news_brings_it_back_early_and_undo_takes_it_back(self):
        self.off("run:a", self.now + 3600)
        self.assertEqual(reminders.split(None, [{"key": "run:a", "at": self.now + 600}], self.now + 700)[1], 0)
        self.off("run:a", None)
        self.assertEqual(reminders.split(None, [{"key": "run:a", "at": 1}], self.now)[1], 0)

    def test_each_person_has_their_own(self):
        self.off("run:a", self.now + 3600, OTHER)
        self.assertEqual(reminders.split(None, [{"key": "run:a", "at": 1}], self.now)[1], 0)
        self.assertEqual(reminders.split(OTHER, [{"key": "run:a", "at": 1}], self.now)[1], 1)
        self.assertEqual(reminders._key(OWNER, "x"), reminders._key(None, "x"))

    def test_what_came_after_you_looked_is_news(self):
        self.off("run:a", self.now + 3600, at=self.now - 600)  # seen as it was ten minutes ago
        self.assertEqual(reminders.split(None, [{"key": "run:a", "at": self.now - 30}], self.now)[1], 0)

    def test_it_is_a_reminder_for_a_week_not_for_ever(self):
        self.off("run:a", self.now + 60)
        row = [{"key": "run:a", "at": 1}]
        self.assertIn("reminded_at", reminders.split(None, row, self.now + 3 * 86400)[0][0])
        self.assertNotIn("reminded_at", reminders.split(None, row, self.now + 8 * 86400)[0][0])

    def test_only_a_time_ahead(self):
        for bad in (self.now - 5, self.now + 90 * 86400, "soon", True):
            with self.assertRaises(ValueError):
                self.off("run:a", bad)
        with self.assertRaises(ValueError):
            self.off("", self.now + 60)

    def test_a_put_off_task_is_not_under_needs_you(self):
        a = self.run_(conclusion={"state": "needs-you", "line": "A or B?"})
        self.assertEqual(self.row(a)["group"], "you")
        self.off(f"run:{a}", self.now + 3600)
        self.assertEqual((self.row(a)["group"], self.row(a)["later"]), ("progress", self.now + 3600))

    def test_slack_is_told_once_when_the_time_comes(self):
        row = {"key": "run:a", "title": "Pick", "href": "#/run/a", "at": 1, "age": 9e5, "urgent": True, "question": "A or B?", "reminded_at": 5}
        payload = {"decide": [row], "regressed": []}
        items = urgent.due(payload, self.now)
        self.assertEqual([i["reason"] for i in items], ["reminder"])
        urgent.mark_sent(items)
        self.assertEqual(urgent.due(payload, self.now), [])


class HomePageTest(OutcomesBase):
    def page(self, viewer=None):
        with patch.object(home.fleet, "overview", return_value={"agents": [], "tasks": []}), patch("cos.loops.listing", return_value=[]), \
                patch("cos.mentions.open_items", return_value=[]), patch.object(home, "loop_traces", return_value={}):
            return home.home(0, viewer)

    def test_a_pr_to_review_is_on_home_and_finished_tasks_are_counted(self):
        a, _ = self.run_(title="Fix the export"), self.run_()
        url = PR.format("shop", 7)
        self.saw(a, url, self.now)
        self.check({url: info(created=self.now)})
        page = self.page()
        self.assertEqual([(r["key"], r["question"], r["pr_href"]) for r in page["reviews"]], [(f"run:{a}", "PR to review", url)])
        self.assertEqual(page["closable"], 1)  # the other one
        self.off(f"run:{a}", self.now + 3600)
        self.assertEqual(self.page()["reviews"], [])

    def test_a_reminder_comes_back_after_its_task_left_the_overview(self):
        a = self.run_(hours=13 * 24, conclusion={"state": "needs-you", "line": "A or B?"})
        self.off(f"run:{a}", self.now + 3 * 86400)
        self.assertEqual(self.page()["reviews"], [])
        with patch("time.time", return_value=self.now + 3 * 86400 + 5):
            page = self.page()
        self.assertEqual([(r["key"], r["reminded_at"], r["line"]) for r in page["reviews"]], [(f"run:{a}", self.now + 3 * 86400, "A or B?")])
        self.assertEqual([i["reason"] for i in urgent.due(page, self.now)], ["reminder"])

    def test_a_new_question_is_not_hidden_behind_one_put_off(self):
        def run(i, at):
            return {"id": i, "status": "done", "source": "dashboard", "updated_at": iso(at), "title": i}
        card = lambda at: {"needs_you": "Pay it?", "ask_kind": "decide", "topic": "bill", "result": "partial", "did": "x", "source_mtime": at, "made_at": at}  # noqa: E731
        self.off("run:old", self.now + 9000, at=self.now - 500)
        page = home.build({"tasks": [run("old", self.now - 500), run("new", self.now - 5)]}, [],
                          {"run:old": card(self.now - 500), "run:new": card(self.now - 5)}, 0, self.now,
                          put_off=lambda rows: reminders.split(None, rows, self.now))
        self.assertEqual(([d["key"] for d in page["decide"]], page["later"]), (["run:new"], 1))

    def test_an_open_question_on_the_card_is_never_safe_to_close(self):
        a = self.run_()
        self.check({})
        self.assertEqual(self.row(a)["group"], "close")
        card = {"needs_you": "A or B?", "ask_kind": "decide", "result": "worked", "did": "x", "source_mtime": self.now, "made_at": self.now}
        with patch("cos.cards.STORE.read", return_value={f"run:{a}": card}):
            self.assertEqual(self.row(a)["group"], "you")
            home.close_waiting(f"run:{a}")
            self.assertEqual(self.row(a)["group"], "close")

    def test_a_question_closed_on_home_is_closed_in_sessions(self):
        a = self.run_(conclusion={"state": "needs-you", "line": "A or B?"})
        self.check({})
        home.close_waiting(f"run:{a}")
        self.assertEqual(self.row(a)["group"], "close")

    def agent_row(self, **more):
        agent = {"session": "neo", "name": "x", "pane_id": "w1:p1", "status": "idle", "last_active": self.now - 7200, "session_id": "s1", "run_id": None, **more}
        with patch.object(tasks, "open_agents", return_value={("neo", "x"): agent}):
            return next(r for r in self.rows() if r["live"])

    def test_an_agent_that_stopped_without_saying_how_is_not_safe_to_close(self):
        a = self.run_(hours=2, runtime="herdr", status="waiting", herdr_session="neo", herdr_agent="x")
        self.check({})
        self.assertEqual(self.agent_row(run_id=a, prompts=2)["group"], "you")
        home.close_waiting("agent:s1")
        self.assertEqual(self.agent_row(run_id=a, prompts=2)["group"], "close")

    def test_an_agent_whose_question_you_closed_is_left_alone(self):
        for attention, want in (("reply", "progress"), ("approve", "you")):
            self.assertEqual(self.agent_row(attention=attention, session_id=attention)["group"], "you")
            home.close_waiting(f"agent:{attention}")
            self.assertEqual(self.agent_row(attention=attention, session_id=attention)["group"], want)

    def test_home_lets_go_of_a_closed_question_but_not_of_an_approval(self):
        it = {"key": "run:a", "kind": "run", "at": self.now - 9, "source": "slack"}
        closed = lambda key: self.now if key == "waiting:run:a" else 0  # noqa: E731
        for attention, want in (("failed", "none"), ("reply", "none"), ("approve", "you"), ("stuck", "you")):
            self.assertEqual(home.needs_of({**it, "attention": attention}, None, closed)[0], want)
            self.assertEqual(home.needs_of({**it, "attention": attention}, None, lambda key: 0)[0], "you")

    def test_what_needs_you_is_never_cut_from_a_long_list(self):
        a = self.run_(hours=90, conclusion={"state": "needs-you", "line": "A or B?"})
        for _ in range(4):
            self.run_()
        with patch.object(tasks, "SHOWN", 3):
            self.assertIn(a, [r["id"] for r in self.rows()])

    def test_a_run_you_cancelled_is_not_asked_about_on_home(self):
        self.run_(status="cancelled")
        self.assertEqual(self.page()["reviews"], [])

    def test_dependency_files_are_not_docs(self):
        from cos.loop_reconcile import DOCS
        for path, want in (("requirements/base.txt", False), ("dev-requirements.txt", False), ("docs/notes.txt", True), ("LICENSE.txt", True), ("a/README.md", True)):
            self.assertEqual(bool(DOCS.search(path)), want, path)

    def test_an_open_agent_is_judged_by_the_run_behind_it(self):
        a, url = self.run_(kind="alert-rca", runtime="herdr", status="waiting"), PR.format("shop", 7)
        self.saw(a, url, self.now)
        self.check({url: info(created=self.now)})
        agent = {"session": "neo", "name": "x", "pane_id": "w1:p1", "status": "idle", "last_active": self.now, "session_id": "s1"}
        for run_id, want in ((a, ("you", "PR to review")), (None, ("progress", "Open, idle"))):
            with patch.object(tasks, "open_agents", return_value={("neo", "x"): {**agent, "run_id": run_id}}):
                row = self.rows()[0]
            self.assertEqual((row["group"], row["word"], row["id"]), (*want, None))
            self.assertFalse({"agent", "run"} & row.keys())

    def test_another_persons_prs_stay_theirs(self):
        a, url = self.run_(slack_user=OTHER), PR.format("shop", 7)
        self.saw(a, url, self.now)
        self.check({url: info(created=self.now)})
        self.assertEqual((len(self.page()["reviews"]), len(self.page(OTHER)["reviews"])), (0, 1))


if __name__ == "__main__":
    unittest.main()
