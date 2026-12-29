"""deploy/linux/guard/neo_guard.py: what it stops, when it restarts neo, and what it only reports."""
import importlib.util
import json
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

FOLDER = Path(__file__).resolve().parent.parent / "deploy/linux/guard"


def load(name):
    spec = importlib.util.spec_from_file_location(name, FOLDER / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard, hook = load("neo_guard"), load("neo_notice_hook")


class Runaways(unittest.TestCase):
    def test_stops_only_what_is_over_the_limit_then_kills_it(self):
        kills, warned, told = [], {}, []
        kill = lambda pid, _start, sig: kills.append((pid, sig))
        procs = [(1, "a", "neo-kim", "ffmpeg", 17.0), (2, "b", "neo-kim", "claude", 1.0)]
        self.assertEqual(len(guard.stop_runaways(procs, warned, 0, kill, lambda *a: told.append((a, list(kills))))), 1)
        self.assertEqual(guard.stop_runaways(procs, warned, 5, kill), [])
        guard.stop_runaways(procs, warned, 10, kill)
        self.assertEqual(kills, [(1, signal.SIGTERM), (1, signal.SIGKILL)])
        self.assertEqual([(a[0], before) for a, before in told], [("neo-kim", [])])  # told once, before the kill

    def test_ffmpeg_has_a_lower_limit_and_gets_a_hint(self):
        told = []
        procs = [(1, "a", "neo-kim", "ffmpeg", 11.0), (2, "b", "neo-kim", "node", 11.0)]
        guard.stop_runaways(procs, {}, 0, lambda *a: None, lambda *a: told.append(a))
        self.assertEqual(len(told), 1)
        self.assertIn("concat demuxer", told[0][1])

    def test_a_reused_pid_is_not_killed(self):
        kills, warned = [], {(1, "old"): 0}
        guard.stop_runaways([(1, "new", "neo-kim", "claude", 1.0)], warned, 60, lambda *a: kills.append(a))
        self.assertEqual((kills, warned), ([], {}))


class ProcessList(unittest.TestCase):
    def test_a_name_that_is_not_text_does_not_break_it(self):
        with tempfile.TemporaryDirectory() as folder:
            entry = Path(folder) / "42"
            entry.mkdir()
            (entry / "status").write_bytes(b"Name:\t\xff\xfe\nUid:\t1001\t1001\nRssAnon:\t 1048576 kB\n")
            (entry / "stat").write_bytes(b"42 (\xff) S " + b" ".join(str(n).encode() for n in range(4, 30)))
            with mock.patch.object(guard.pwd, "getpwuid", return_value=mock.Mock(pw_name="neo-kim")):
                found = list(guard.people_processes(Path(folder)))
        self.assertEqual([(f[0], f[1], f[2], f[4]) for f in found], [(42, "22", "neo-kim", 1.0)])


class Kills(unittest.TestCase):
    def test_kernel_and_earlyoom_lines(self):
        kernel = ("Memory cgroup out of memory: Killed process 10246 (ffmpeg) total-vm:39624056kB, anon-rss:38060776kB, "
                  "file-rss:37792kB, shmem-rss:0kB, UID:1037 pgtables:76472kB oom_score_adj:0")
        uid, text = guard.parse_kill(kernel)
        self.assertEqual(uid, 1037)
        self.assertIn("36 GB", text)
        early = 'sending SIGTERM to process 55 uid 1037 "node": badness 900, VmRSS 20480 MiB'
        self.assertEqual(guard.parse_kill(early)[0], 1037)
        self.assertIsNone(guard.parse_kill("sending SIGTERM when mem <=  6.00% and swap <= 10.00%,"))


class Hook(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.notices, self.seen = Path(folder.name) / "neo-kim", Path(folder.name) / "seen"

    def write(self, at, text):
        with self.notices.open("a") as fh:
            fh.write(json.dumps({"at": at, "text": text}) + "\n")

    def look(self, now, session="s1", **event):
        return hook.look({"session_id": session, **event}, self.notices, self.seen, now, sleep=self.on_wait)

    def on_wait(self, _seconds):
        self.write(1000, "late notice")

    def test_each_session_hears_it_once(self):
        self.write(1000, "ffmpeg was stopped")
        self.assertIn("ffmpeg was stopped", self.look(1001))
        self.assertEqual(self.look(1002), "")
        self.assertIn("ffmpeg was stopped", self.look(1003, session="s2"))

    def test_new_sessions_skip_old_notices_but_resumed_ones_hear_them(self):
        self.look(100, session="old")
        self.write(1000, "The server restarted")
        self.assertEqual(self.look(9000, session="new"), "")
        self.assertIn("The server restarted", self.look(9000, session="old"))

    def test_waits_for_the_notice_after_a_killed_command(self):
        self.assertIn("late notice", self.look(1001, tool_name="Bash", error="Exit code 137 Killed"))
        self.assertEqual(self.look(1002, tool_name="Bash", tool_response="fine"), "")


class Dashboard(unittest.TestCase):
    def test_asks_the_address_neo_listens_on(self):
        asked = []
        with mock.patch.object(guard.urllib.request, "urlopen", side_effect=lambda url, timeout: asked.append(url) or 1 / 0):
            for host in ("", "0.0.0.0", "100.64.0.1"):
                with self.assertRaises(ZeroDivisionError):
                    guard.dashboard_ok(host, "1")
        self.assertEqual(asked, [f"http://{h}:1/login" for h in ("127.0.0.1", "127.0.0.1", "100.64.0.1")])

    def test_a_broken_answer_counts_as_down(self):
        with mock.patch.object(guard.urllib.request, "urlopen", side_effect=guard.http.client.IncompleteRead(b"")):
            self.assertFalse(guard.dashboard_ok("", "1"))


class HealthSteps(unittest.TestCase):
    def test_restarts_after_three_failures_and_reports_recovery(self):
        health = guard.Health({})
        bad = {"dashboard": "neo's dashboard is not answering"}
        self.assertEqual([health.step(bad, {}, t)[1] for t in (0, 60, 120, 180)], [False, False, True, False])
        self.assertEqual(health.step({}, {}, 240), (["Recovered: dashboard is fine again."], False))

    def test_a_guard_with_no_answer_yet_changes_nothing(self):
        self.assertIsNone(Checks().check({}))

    def test_one_blip_says_nothing(self):
        health = guard.Health({})
        health.step({"slack": "x"}, {}, 0)
        self.assertEqual(health.step({}, {}, 60), ([], False))

    def test_restart_limits_hold_and_survive_a_guard_restart(self):
        state, restarts = {}, []
        health = guard.Health(state)
        for minute in range(300):
            if minute == 100:
                health = guard.Health(state)
            if health.step({"slack": "x"}, {}, 1e6 + minute * 60)[1]:
                restarts.append(minute)
        self.assertEqual(len(restarts), 3)
        self.assertTrue(all(b - a >= 15 for a, b in zip(restarts, restarts[1:])))

    def test_reported_problems_never_restart(self):
        health = guard.Health({})
        out = [health.step({}, {"service": "neo's service is inactive"}, t * 60) for t in range(10)]
        self.assertFalse(any(restart for _, restart in out))
        self.assertEqual(sum(len(said) for said, _ in out), 1)


class Checks(unittest.TestCase):
    def check(self, state, dash=True, table="0 0 10.0.0.2:5 52.1.1.1:443 users:((\"python\",pid=7,fd=1))", uptime=9999):
        with mock.patch.object(guard, "service_state", return_value=state), \
             mock.patch.object(guard, "dashboard_ok", return_value=dash), \
             mock.patch.object(guard, "run", return_value=table), \
             mock.patch.object(guard.os, "statvfs", return_value=mock.Mock(f_bavail=50, f_blocks=100)):
            return guard.check({"NEO_DASHBOARD_PORT": "1"}, uptime)

    ACTIVE = {"ActiveState": "active", "MainPID": "7", "ActiveEnterTimestampMonotonic": "0", "UnitFileState": "enabled"}

    def test_healthy(self):
        self.assertEqual(self.check(self.ACTIVE), ({}, {}))

    def test_dashboard_and_slack_are_fixable(self):
        only_local = "0 0 127.0.0.1:8788 127.0.0.1:443 users:((\"python\",pid=7,fd=1))"
        self.assertEqual(set(self.check(self.ACTIVE, dash=False, table=only_local)[0]), {"dashboard", "slack"})

    def test_a_starting_neo_is_left_alone(self):
        self.assertIsNone(self.check(self.ACTIVE, dash=False, uptime=60))

    def test_stopped_is_reported_and_moved_away_is_not(self):
        self.assertIn("service", self.check({"ActiveState": "inactive", "UnitFileState": "enabled"})[1])
        self.assertEqual(self.check({"ActiveState": "inactive", "UnitFileState": "disabled"}), ({}, {}))


if __name__ == "__main__":
    unittest.main()
