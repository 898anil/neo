"""deploy/linux: neo-billing reads only the billing tables; neo-checks writes only units it understands."""

import importlib.machinery
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

DEPLOY = Path(__file__).resolve().parent.parent / "deploy" / "linux"


def script(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(DEPLOY / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    with patch("sys.dont_write_bytecode", True):
        loader.exec_module(module)
    return module


billing, checks = script("neo-billing"), script("neo-checks")
TABLE = "acme.billing.export"


class BillingTest(unittest.TestCase):
    def test_totals_by_day_and_one_service(self):
        sql, values = billing.query(["14", "day,sku", "service=Cloud SQL"], TABLE)
        self.assertIn("INTERVAL 14 DAY", sql)
        self.assertIn("GROUP BY day_, sku_", sql)
        self.assertIn("service.description = @p0", sql)
        self.assertEqual(values, ["--parameter=p0:STRING:Cloud SQL"])

    def test_nothing_from_outside_reaches_the_sql(self):
        for bad in ([], ["7"], ["0", "day"], ["91", "day"], ["-1", "day"], ["7;", "day"], ["\u0667", "day"], ["7", ""], ["7", "day,users"],
                    ["7", "day FROM x"], ["7", "--help"], ["7", "day", "service"], ["7", "day", "x=1"], ["SELECT 1"]):
            with self.assertRaises(ValueError, msg=bad):
                billing.query(bad, TABLE)
        evil = "x' OR 1=1 -- `EXTERNAL_QUERY`"
        sql, values = billing.query(["7", "day", f"service={evil}"], TABLE)
        self.assertNotIn(evil, sql)
        self.assertEqual(values, [f"--parameter=p0:STRING:{evil}"])

    def test_it_runs_one_capped_query_from_stdin(self):
        calls = []

        def fake(cmd, **kw):
            calls.append((cmd, kw["input"]))
            return subprocess.CompletedProcess(cmd, 0, "day_,gross\n", "")
        with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
            json.dump({"project": "acme-jobs", "table": TABLE}, f)
            f.flush()
            with patch.object(billing, "CONFIG", f.name), patch.object(billing.subprocess, "run", fake), \
                    patch("sys.stdout"), patch("sys.stderr"):
                self.assertEqual(billing.main(["7", "day"]), 0)
                self.assertEqual(billing.main(["7", "SELECT"]), 2)
        ((cmd, sql),) = calls
        self.assertTrue(sql.startswith("SELECT "))
        self.assertNotIn(sql, cmd)
        self.assertTrue(any(c.startswith("--maximum_bytes_billed=") for c in cmd))


class ChecksTest(unittest.TestCase):
    def test_units_run_the_check_as_the_service_user(self):
        made = checks.units({"name": "db", "calendar": ["*-*-* 03:05:00", "*:0/30"]}, "neo", "/home/neo", "/srv/bot")
        self.assertEqual(sorted(made), ["neo-watch-db.service", "neo-watch-db.timer"])
        self.assertIn("User=neo\n", made["neo-watch-db.service"])
        self.assertIn("ExecStart=/usr/bin/python3 /home/neo/.neo/db/check.py\n", made["neo-watch-db.service"])
        self.assertEqual(made["neo-watch-db.timer"].count("OnCalendar="), 2)

    def test_it_refuses_what_could_add_lines_to_a_unit(self):
        for bad in ({"name": "../x", "calendar": ["daily"]}, {"name": "x", "calendar": ["daily\nUnit=evil"]}, {"name": "x", "calendar": []}):
            with self.assertRaises(ValueError):
                checks.units(bad, "neo", "/home/neo", "/srv/bot")

    def test_a_check_taken_off_the_list_is_removed_and_other_units_stay(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            for name, text in (("neo-watch-old.timer", checks.MARK), ("neo-watch-old.service", checks.MARK),
                               ("neo-watch-mine.timer", "[Timer]"), ("neo-watch-db.timer", checks.MARK)):
                (folder / name).write_text(text)
            with patch.object(checks, "UNITS", folder):
                self.assertEqual(checks.leftovers({"neo-watch-db.timer", "neo-watch-db.service"}), ["neo-watch-old.service", "neo-watch-old.timer"])


if __name__ == "__main__":
    unittest.main()
