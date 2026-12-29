"""Files added to a message on the dashboard (cos/attachments.py, neo-run save_file, POST /api/uploads)."""

import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from cos import accounts, attachments, media, tasks
from cos.runner import Run
from tests.test_accounts import load_script
from tests.test_dashboard_people import AJAY, OWNER, Base

DATA = b"\x89PNG\r\n\x1a\n" + b"p" * 3000


class NameTest(unittest.TestCase):
    def test_names_are_plain(self):
        for given, want in {"Screen Shot 1.png": "Screen-Shot-1.png", "../../etc/passwd": "passwd", "C:\\x\\a b.PDF": "a-b.PDF", ".ssh": "ssh", "": "file",
                            "`rm -rf`$(x).txt": "rm--rf-x-.txt", "-rf": "rf", "日本.png": "日本.png", "a" * 300 + ".jpeg": "a" * 80 + ".jpeg"}.items():
            self.assertEqual(attachments.clean_name(given), want)


class SaveTest(Base):
    def test_neo_run_saves_only_whole_files_in_its_own_folder(self):
        neo_run, home, out = load_script("neo-run"), self.dir / "home", io.BytesIO()
        home.mkdir()
        self.assertEqual(neo_run.save_file(home, "20261229-101010-abcdef/a.png", 5, io.BytesIO(b"hello and more"), out), 0)
        self.assertEqual(Path(out.getvalue().decode()).read_bytes(), b"hello")
        self.assertEqual(neo_run.save_file(home, "20261229-101010-abcde0/a.png", 9, io.BytesIO(b"short"), out), 1)
        for bad in ("../x/a.png", "20261229/../a.png", "20261229-1/.bashrc", "20261229-1/-rf", "a.png", "20261229-1/a/b.png"):
            self.assertEqual(neo_run.save_file(home, bad, 5, io.BytesIO(b"hello"), out), 1, bad)
        self.assertEqual(len(list((home / "neo-files").iterdir())), 1)

    def test_in_an_account_neo_run_writes_it(self):
        home = self.dir / "home"
        home.mkdir()
        script = Path(__file__).resolve().parent.parent / "deploy/linux/neo-run"
        code = ("import sys, json, os, pathlib, importlib.machinery, importlib.util\n"
                f"l = importlib.machinery.SourceFileLoader('nr', {str(script)!r}); s = importlib.util.spec_from_loader('nr', l)\n"
                "m = importlib.util.module_from_spec(s); l.exec_module(m)\n"
                f"spec = json.loads(os.fdopen(int(sys.argv[1])).read()); sys.exit(m.media(pathlib.Path({str(home)!r}), spec['media'], sys.stdout.buffer))")
        with patch.object(accounts, "command", lambda _a, fd: [sys.executable, "-c", code, str(fd)]):
            path = attachments.save("neo-anil", "my shot.png", io.BytesIO(DATA), len(DATA))
            self.assertEqual(Path(path).read_bytes(), DATA)
            self.assertTrue(path.startswith(str(home / "neo-files")))
            with self.assertRaises(ValueError):
                attachments.save("neo-anil", "x.png", io.BytesIO(DATA[:50]), len(DATA))
        with patch.object(accounts, "command", lambda _a, _fd: [sys.executable, "-c", "raise SystemExit(1)"]), self.assertRaises(RuntimeError):
            attachments.save("neo-anil", "x.png", io.BytesIO(DATA), len(DATA))


class UploadTest(Base):
    def post(self, query, body=DATA, token="owner-secret", **headers):
        h = self.handler(f"/api/uploads?{query}", "POST", body=body, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/octet-stream",
                                                                          "Content-Length": str(len(body)), **headers})
        h.do_POST()
        return h.out[-1]

    def test_a_file_is_kept_and_its_path_returned(self):
        status, answer = self.post(f"name={quote('Screen Shot.png')}")
        self.assertEqual((status, answer["name"]), (201, "Screen-Shot.png"))
        self.assertEqual(Path(answer["path"]).read_bytes(), DATA)

    def test_refusals(self):
        self.assertEqual(self.post("name=a", b"")[0], 400)
        self.assertEqual(self.post("name=a", **{"Content-Length": str(attachments.MAX_BYTES + 1)})[0], 413)
        self.assertEqual(self.post("name=a", **{"Content-Length": "9999999"})[0], 400)  # cut short
        self.assertEqual(self.post("name=a", **{"Content-Type": "text/plain"})[0], 403)
        self.assertEqual(self.post("name=a", Origin="https://evil.example", Host="neo.example")[0], 403)
        self.assertEqual(self.post("name=a", token="wrong")[0], 403)
        self.assertEqual(self.post("name=a&run=20261229-101010-abcdef")[0], 404)

    def test_it_goes_to_the_account_the_task_runs_in(self):
        run = Run.create("claude", "x", str(self.dir), "readonly", "slack", extra={"slack_user": OWNER, "account": "neo-anil"})
        with patch.object(attachments, "save", return_value="/home/neo-anil/neo-files/1/a.png") as save:
            self.assertEqual(self.post(f"name=a.png&run={run.id}")[0], 201)
        self.assertEqual(save.call_args.args[0], "neo-anil")

    def test_a_reopened_conversation_runs_in_neos_own_account(self):
        with patch.object(attachments, "account_for", return_value="neo-anil"), patch.object(attachments, "save", return_value="/x/a.png") as save:
            self.post("name=a.png&here=1")
        self.assertIsNone(save.call_args.args[0])

    def test_a_process_neo_may_not_signal_is_no_error(self):
        proc = unittest.mock.Mock()
        proc.terminate.side_effect = PermissionError
        media.stop(proc)

    def test_a_new_tasks_folder_decides(self):
        with patch.object(accounts, "enabled", return_value=True), patch.object(accounts, "owner_account", return_value="neo-anil"), \
                patch.object(accounts, "everyone", return_value={OWNER: "neo-anil", AJAY: "neo-ajay"}), patch.object(accounts, "home", lambda a: f"/home/{a}"):
            self.assertEqual(attachments.account_for("/home/neo-anil/code/shop"), "neo-anil")
            self.assertIsNone(attachments.account_for("/home/neo/x"))
            for other in ("/home/neo-ajay/code", "/home/neo-anil/../neo-ajay"):
                with self.assertRaises(ValueError):
                    attachments.account_for(other)


class CloseRouteTest(Base):
    def post(self, action, items, token="owner-secret"):
        body = json.dumps({"items": items}).encode()
        h = self.handler(f"/api/tasks/{action}", "POST", headers={"Authorization": f"Bearer {token}"}, body=body)
        h.do_POST()
        return h.out[-1]

    def test_close_and_put_back(self):
        run = Run.create("claude", "x", str(self.dir), "readonly", "slack", extra={"slack_user": OWNER})
        run.update_meta(status="done")
        self.assertEqual(self.post("close", [{"id": run.id}]), (200, {"closed": 1, "failed": []}))
        self.assertIn(f"owner|{run.id}", tasks._put_away.read())
        self.assertEqual(self.post("reopen", [{"id": run.id}])[0], 200)
        self.assertEqual(tasks._put_away.read(), {})

    def test_bad_requests(self):
        for items in ([], None, ["x"], [{}], [{"session": "neo", "pane": "; rm"}], [{"id": "../x"}]):
            self.assertIn(self.post("close", items)[0], (400, 404), items)


if __name__ == "__main__":
    unittest.main()
