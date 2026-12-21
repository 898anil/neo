"""Loops settled from GitHub alone: closed PRs, docs-only and apply-on-merge merges, quiet alerts."""
import unittest
import unittest.mock

from cos import loop_reconcile as lr
from cos.home import build

NOW = 1_800_000_000.0
H = 3600
INFRIE = "https://github.com/AnyTeamAI/anyteam-infrie/pull/{}"
BACKIE = "https://github.com/AnyTeamAI/anyteam-backie/pull/{}"
DESIGN = "https://github.com/AnyTeamAI/anyteam-design/pull/{}"


def loop(lid, kind="pr", stage="merged", prs=(), title=None, **kw):
    return {"id": lid, "kind": kind, "key": f"k:{lid}", "title": title or lid, "stage": stage, "status": "open",
            "regressed": False, "links": {"prs": list(prs)}, "stage_at": NOW - 54 * H, "created_at": NOW - 55 * H,
            "updated_at": NOW - 54 * H, "history": [], **kw}


def pr(state="MERGED", merged_at=NOW - 20 * 24 * H, files=("src/app.py",)):
    return lr.PR(state=state, merged_at=merged_at if state == "MERGED" else None, files=tuple(files))


ENV = {"NEO_ON_MERGE_REPOS": "anyteam-infrie", "NEO_NO_DEPLOY_REPOS": "anyteam-design"}


@unittest.mock.patch.dict("os.environ", ENV)
class PlanTest(unittest.TestCase):
    def test_docs_only_merge_is_done(self):
        l = loop("d", prs=[BACKIE.format(1)])
        act = lr.plan(l, {BACKIE.format(1): pr(files=("docs/a.md", "README.md"))}, None, NOW)
        self.assertTrue(act["close"])
        self.assertIn("nothing to deploy", act["note"])

    def test_a_no_deploy_repo_merge_is_done_whatever_it_touched(self):
        l = loop("d", prs=[DESIGN.format(2)])
        self.assertTrue(lr.plan(l, {DESIGN.format(2): pr(files=("site/x.ts",))}, None, NOW)["close"])

    def test_own_pr_in_an_apply_on_merge_repo_is_done_at_its_merge_time(self):
        l = loop("i", prs=[INFRIE.format(3)])
        act = lr.plan(l, {INFRIE.format(3): pr(files=("kustomize/envs/dev-green/x.yaml",))}, None, NOW)
        self.assertEqual((act["stage"], act["at"], act["close"]), ("deployed", NOW - 20 * 24 * H, True))

    def test_alert_fix_in_an_apply_on_merge_repo_is_in_prod_only_when_it_touched_prod(self):
        prod = lr.plan(loop("a", kind="alert", prs=[INFRIE.format(4)]),
                       {INFRIE.format(4): pr(files=("kustomize/envs/prod/backie/x.yaml",))}, None, NOW)
        self.assertEqual((prod["stage"], prod["close"]), ("deployed", False))
        stage_only = lr.plan(loop("a", kind="alert", prs=[INFRIE.format(5)]),
                             {INFRIE.format(5): pr(files=("kustomize/envs/stage/x.yaml",))}, None, NOW)
        self.assertIsNone(stage_only)

    def test_an_app_merge_moves_a_fix_pr_loop_to_merged_at_the_real_time(self):
        act = lr.plan(loop("b", kind="alert", stage="fix_pr", prs=[BACKIE.format(6)]), {BACKIE.format(6): pr()}, None, NOW)
        self.assertEqual((act["stage"], act["at"], act["close"]), ("merged", NOW - 20 * 24 * H, False))

    def test_an_app_merge_already_at_merged_is_left_to_the_deploy_check(self):
        self.assertIsNone(lr.plan(loop("b", prs=[BACKIE.format(7)]), {BACKIE.format(7): pr()}, None, NOW))

    def test_every_pr_closed_without_merging_closes_the_loop(self):
        l = loop("c", stage="fix_pr", prs=[BACKIE.format(8), BACKIE.format(9)])
        act = lr.plan(l, {BACKIE.format(8): pr("CLOSED"), BACKIE.format(9): pr("CLOSED")}, None, NOW)
        self.assertTrue(act["close"])
        self.assertIn("closed without merging", act["note"])

    def test_one_open_pr_keeps_it_open(self):
        l = loop("c", stage="fix_pr", prs=[BACKIE.format(8), BACKIE.format(9)])
        self.assertIsNone(lr.plan(l, {BACKIE.format(8): pr("CLOSED"), BACKIE.format(9): pr("OPEN")}, None, NOW))

    def test_an_unreadable_pr_changes_nothing(self):
        self.assertIsNone(lr.plan(loop("u", stage="fix_pr", prs=[BACKIE.format(10)]), {}, None, NOW))

    def test_a_quiet_alert_with_only_an_rca_is_closed_and_a_recent_one_is_not(self):
        quiet = lr.plan(loop("q", kind="alert", stage="rca"), {}, NOW - 49 * H, NOW)
        self.assertTrue(quiet["close"])
        self.assertIn("fires again", quiet["note"])
        self.assertIsNone(lr.plan(loop("q", kind="alert", stage="rca"), {}, NOW - 10 * H, NOW))

    def test_loops_past_merged_and_other_peoples_loops_are_left_alone(self):
        self.assertIsNone(lr.plan(loop("x", stage="deployed", prs=[BACKIE.format(11)]), {BACKIE.format(11): pr("CLOSED")}, None, NOW))
        self.assertIsNone(lr.plan(loop("x", owner="U1", stage="fix_pr", prs=[BACKIE.format(12)]), {BACKIE.format(12): pr("CLOSED")}, None, NOW))


class LastFiredTest(unittest.TestCase):
    def test_the_newest_firing_of_the_same_alert_counts_open_or_closed(self):
        rows = [loop("a1", kind="alert", title="[PROD][FIRING] X (1)", created_at=NOW - 60 * H),
                {**loop("a2", kind="alert", title="[PROD][FIRING] X (2)", created_at=NOW - 5 * H), "status": "closed"},
                loop("b", kind="alert", title="[PROD][FIRING] Y (1)", created_at=NOW - H)]
        self.assertEqual(lr.last_fired(rows)["a1"], NOW - 5 * H)


@unittest.mock.patch.dict("os.environ", ENV)
class RunTest(unittest.TestCase):
    def test_applies_plans_with_history_and_real_stage_time(self):
        data = {"i": loop("i", prs=[INFRIE.format(3)])}
        store = unittest.mock.Mock()
        store.read.return_value = data
        store.update.side_effect = lambda fn: fn(data)
        fetch = lambda urls: {INFRIE.format(3): pr(files=("kustomize/envs/prod/x.yaml",))}
        with unittest.mock.patch.object(lr.loops, "STORE", store):
            done = lr.run(NOW, fetch=fetch)
        self.assertEqual([d["id"] for d in done], ["i"])
        self.assertEqual((data["i"]["stage"], data["i"]["status"], data["i"]["stage_at"]), ("deployed", "closed", NOW - 20 * 24 * H))
        self.assertEqual(data["i"]["history"][-1]["stage"], "deployed")
        self.assertIn("evidence", data["i"]["history"][-1])

    def test_a_failed_fetch_changes_nothing(self):
        data = {"c": loop("c", stage="fix_pr", prs=[BACKIE.format(8)])}
        store = unittest.mock.Mock(read=lambda: data, update=lambda fn: fn(data))
        with unittest.mock.patch.object(lr.loops, "STORE", store):
            self.assertEqual(lr.run(NOW, fetch=lambda urls: {}), [])
        self.assertEqual(data["c"]["status"], "open")


class HomeSharedPrTest(unittest.TestCase):
    def test_stalled_loops_waiting_on_one_pr_are_one_ask(self):
        url = INFRIE.format(9612)
        rows = [{**loop(i, kind="alert", stage="fix_pr", prs=[url], title=f"alert {i}"), "stalled": "Fix PR open 53h, not merged",
                 "stage_at": NOW - (53 + n) * H} for n, i in enumerate(["a", "b"])]
        out = build({"agents": [], "tasks": []}, rows, {}, since=NOW - 3600, now=NOW)
        asks = [d for d in out["decide"] if d.get("stalled")]
        self.assertEqual(len(asks), 1)
        self.assertIn("for 2 alerts", asks[0]["question"])
        self.assertEqual(sorted(asks[0]["loop_ids"]), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
