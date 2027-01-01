"""Pictures and videos on a run's page: which ones a run mentions, which may be shown, and how they are served."""

import io
import json
import os
import sys
import threading
import time
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

from cos import accounts, media, server
from cos.runner import Run
from tests.test_accounts import load_script
from tests.test_dashboard_people import AJAY, OWNER, Base

PNG = b"\x89PNG\r\n\x1a\n" + b"p" * 100
PAGE = b"<!DOCTYPE html><title>Why</title><script>1</script>"
MP4 = b"\x00\x00\x00\x20ftypisom" + b"v" * 1000


class RefsTest(unittest.TestCase):
    def rows(self, events, prompt="", cwd="/w"):
        seen = media.Mentions(prompt, cwd)
        seen.feed(events)
        return seen.rows()

    def names(self, *events, prompt="", cwd="/w"):
        rows = self.rows([{"kind": k, "body": b} for k, b in events], prompt, cwd)
        return [r.get("slack") or r["tries"][0] for r in rows]

    def test_paths_attachments_and_posts(self):
        prompt = "Look\n- IMG_5075.png: `neo-slack file F0D0U832PJN`\n- notes.pdf: `neo-slack file F0D0U832PJX`"
        self.assertEqual(self.names(("text", "Saved `~/out/a.PNG` and [film](/w/b.mp4)."), ("tool_result", "posted https://x.slack.com/files/U1ABC/F0AAAAAAA/cut.mp4"),
                                    prompt=prompt), ["F0D0U832PJN", "~/out/a.PNG", "/w/b.mp4", "F0AAAAAAA"])

    def test_web_addresses_and_lookalikes_are_not_files(self):
        self.assertEqual(self.names(("text", "https://a.com/x.png img.example.com/y.png.html a.pngx cdn://q/z.gif")), [])

    def test_a_relative_path_is_tried_where_the_command_ran(self):
        rows = self.rows([{"kind": "tool_call", "body": "cd sub && make out/a.png"}, {"kind": "tool_result", "body": "wrote b.png"}])
        self.assertEqual([r["tries"] for r in rows], [["/w/sub/out/a.png", "/w/out/a.png"], ["/w/sub/b.png", "/w/b.png"]])
        self.assertEqual([r["said"] for r in rows], [True, False])


    def test_long_odd_text_is_quick(self):
        start = time.monotonic()
        self.rows([{"kind": "text", "body": sep.join("a" * 4000) + ".png"} for sep in "+-.=,/@~"])
        self.assertLess(time.monotonic() - start, 1)


class LookTest(Base):
    """The same rules in neo and in neo-run."""

    def setUp(self):
        super().setUp()
        self.home = self.dir / "home"
        for name, data in {"code/a.png": PNG, "code/b.mp4": MP4, ".ssh/c.png": PNG, "code/.git/d.png": PNG, ".cache/tmp/e.png": PNG,
                           ".cache/tmp/.x/f.png": PNG, "code/fake.png": b"-----BEGIN KEY", "code/page.svg": b"<svg/>", "neo-pages/why.neo.html": PAGE, "code/index.html": PAGE, "code/odd.neo.html": b"KEY=1",
                           "code/big.neo.html": PAGE + b" " * media.MAX_PAGE_BYTES, ".ssh/h.neo.html": PAGE, "code/empty.png": b""}.items():
            path = self.home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        (self.dir / "outside.png").write_bytes(PNG)
        os.symlink(self.dir / "outside.png", self.home / "code" / "link.png")
        os.mkfifo(self.home / "code" / "pipe.png")
        self.neo_run = load_script("neo-run")

    def test_only_real_media_inside_the_home_and_no_hidden_folder(self):
        paths = [str(self.home / p) for p in ("code/a.png", "code/b.mp4", ".ssh/c.png", "code/.git/d.png", ".cache/tmp/e.png", ".cache/tmp/.x/f.png",
                                              "code/fake.png", "code/page.svg", "code/empty.png", "code/link.png", "code/pipe.png", "code/no.png", "code",
                                              "neo-pages/why.neo.html", "code/index.html", "code/odd.neo.html", "code/big.neo.html", ".ssh/h.neo.html")]
        paths += ["~/code/a.png", str(self.home / "code/../../outside.png"), str(self.dir / "outside.png")]
        want = {str(self.home / "code/a.png"), str(self.home / "code/b.mp4"), str(self.home / ".cache/tmp/e.png"), "~/code/a.png", str(self.home / "neo-pages/why.neo.html")}
        out = io.BytesIO()
        self.neo_run.media(self.home, {"look": paths}, out)
        there = json.loads(out.getvalue())
        here = {}
        for p in paths:
            seen = media.look(p, self.home)
            if seen:
                os.close(seen[0])
                here[p] = seen[1]
        self.assertEqual(set(there), want)
        self.assertEqual(there, here)
        self.assertEqual(there["~/code/a.png"]["type"], "image/png")

    def test_neo_run_reads_only_what_may_be_shown(self):
        for path, want in (("code/b.mp4", (0, MP4)), (".ssh/c.png", (1, b"")), ("code/fake.png", (1, b"")), ("code/link.png", (1, b""))):
            out = io.BytesIO()
            self.assertEqual((self.neo_run.media(self.home, {"read": str(self.home / path)}, out), out.getvalue()), want)

    def test_both_know_the_same_types(self):
        for head in (PNG, MP4, b"GIF89a", b"RIFF1234WEBP", b"\xff\xd8\xff", b"\x1aE\xdf\xa3", b"0000ftypheic", b"0000ftypqt  ", b"0000ftypavif", b"<svg", b""):
            self.assertEqual(media.sniff(head), self.neo_run.media_type(head))


class ServeTest(Base):
    def setUp(self):
        super().setUp()
        media._lists.clear()
        media._known.clear()
        media._scans.clear()
        self.work = self.dir / "work"
        self.work.mkdir()
        (self.work / "a.png").write_bytes(PNG)
        (self.work / "b.mp4").write_bytes(MP4)

    def run_(self, said="made a.png and b.mp4", **extra):
        run = Run.create("claude", "make them", str(self.work), "readonly", "slack", extra={"slack_user": OWNER, **extra})
        run.append_event({"kind": "text", "title": "Claude", "body": said, "data": {}}, 1)
        return run

    def get(self, path, **headers):
        h = self.handler(path, headers={"Authorization": "Bearer owner-secret", **{k.replace("_", "-"): v for k, v in headers.items()}})
        h.sent = []
        h.send_response = lambda code, *_: h.sent.append(int(code))
        h.send_header = lambda k, v: h.sent.append((k, v))
        h.end_headers = lambda: None
        h.do_GET()
        return h

    def rows(self, run):
        return self.get(f"/api/runs/{run.id}/media").out[-1][1]["media"]

    def test_lists_and_serves_them(self):
        run = self.run_()
        rows = self.rows(run)
        self.assertEqual([(r["name"], r["type"], r["refs"]) for r in rows], [("a.png", "image", ["a.png"]), ("b.mp4", "video", ["b.mp4"])])
        self.assertNotIn("path", rows[0])
        h = self.get(f"/api/runs/{run.id}/media/{rows[0]['key']}")
        self.assertEqual((h.sent[0], h.wfile.getvalue()), (200, PNG))
        self.assertIn(("Content-Type", "image/png"), h.sent)
        self.assertIn(("X-Content-Type-Options", "nosniff"), h.sent)

    def test_a_page_runs_cut_off_from_the_dashboard(self):
        (self.work / "why.neo.html").write_bytes(PAGE)
        (self.work / "index.html").write_bytes(PAGE)
        run = self.run_("Page: why.neo.html (also index.html)")
        rows = self.rows(run)
        self.assertEqual([(r["name"], r["type"]) for r in rows], [("why.neo.html", "page")])
        h = self.get(f"/api/runs/{run.id}/media/{rows[0]['key']}")  # opened on its own: no scripts, so it can't send itself away
        self.assertTrue(dict(s for s in h.sent if isinstance(s, tuple))["Content-Security-Policy"].endswith("sandbox"))
        h = self.get(f"/api/runs/{run.id}/media/{rows[0]['key']}", Sec_Fetch_Dest="iframe")
        self.assertEqual((h.sent[0], h.wfile.getvalue()), (200, PAGE))
        self.assertIn(("Content-Type", "text/html; charset=utf-8"), h.sent)
        policy = dict(s for s in h.sent if isinstance(s, tuple))["Content-Security-Policy"]
        self.assertIn("default-src 'none'", policy)
        self.assertIn("sandbox allow-scripts", policy)
        self.assertNotIn("allow-same-origin", policy)
        self.assertNotIn("connect-src", policy)

    def test_html_posted_in_slack_is_never_a_page(self):
        seen = media.Mentions("- x.neo.html: `neo-slack file F0D0U832PJN`", "/w").rows()
        self.assertEqual([r for r in seen if "slack" in r], [])

    def test_a_video_can_be_sought(self):
        run = self.run_()
        url = f"/api/runs/{run.id}/media/{self.rows(run)[1]['key']}"
        h = self.get(url, Range="bytes=4-11")
        self.assertEqual((h.sent[0], h.wfile.getvalue()), (206, b"ftypisom"))
        self.assertIn(("Content-Range", f"bytes 4-11/{len(MP4)}"), h.sent)
        self.assertEqual(self.get(url, Range="bytes=-3").wfile.getvalue(), b"vvv")
        self.assertEqual(self.get(url, Range="bytes=99999-").sent[0], 416)

    def test_nothing_the_run_did_not_mention(self):
        (self.work / "other.png").write_bytes(PNG)
        run, elsewhere = self.run_("made a.png"), self.run_("made other.png")
        key = self.rows(elsewhere)[0]["key"]
        self.assertEqual(self.get(f"/api/runs/{run.id}/media/{key}").out[-1][0], 404)
        self.assertEqual(self.get(f"/api/runs/{run.id}/media/..%2F..%2Fa.png").out[-1][0], 404)

    def test_files_a_tool_only_listed_count_when_made_during_the_run(self):
        os.utime(self.work / "a.png", (1, 1))
        run = self.run_("ok")
        run.append_event({"kind": "tool_result", "title": "", "body": "a.png\nb.mp4", "data": {}}, 1)
        os.utime(self.work / "b.mp4", (4e9, 4e9))
        self.assertEqual([r["name"] for r in self.rows(run)], ["b.mp4"])

    def test_a_changed_file_is_a_new_one(self):
        run = self.run_("a.png")
        old = self.rows(run)[0]["key"]
        (self.work / "a.png").write_bytes(PNG + b"more")
        self.assertEqual(self.get(f"/api/runs/{run.id}/media/{old}").out[-1][0], 404)
        self.assertNotEqual(self.rows(run)[0]["key"], old)

    def test_a_slack_attachment(self):
        run = self.run_("ok", slack_channel="D1")
        run.update_meta(prompt="see\n- shot.png: `neo-slack file F0D0U832PJN`")
        def slack(_channel, _file, limit, out):
            out.write(PNG)

        with patch("cos.slackread.file", side_effect=slack) as file:
            for _ in range(2):  # the second from neo's copy
                self.assertEqual(self.get(f"/api/runs/{run.id}/media/F0D0U832PJN").wfile.getvalue(), PNG)
        file.assert_called_once()
        self.assertEqual(file.call_args.args, ("D1", "F0D0U832PJN"))
        media._known.clear()
        with patch("cos.slackread.file", side_effect=PermissionError("not here")):
            run2 = self.run_("- shot.png: `neo-slack file F0D0U832PJN`", slack_channel="D2")
            self.assertEqual(self.get(f"/api/runs/{run2.id}/media/F0D0U832PJN").out[-1][0], 404)

    def test_in_an_account_neo_run_looks_and_reads(self):
        run = self.run_(account="neo-anil")
        script = Path(__file__).resolve().parent.parent / "deploy" / "linux" / "neo-run"
        code = ("import importlib.machinery,importlib.util,sys,json,os\nfrom pathlib import Path\n"
                f"l=importlib.machinery.SourceFileLoader('nr',{str(script)!r});m=importlib.util.module_from_spec(importlib.util.spec_from_loader('nr',l));l.exec_module(m)\n"
                f"spec=m.read_spec(int(sys.argv[1]));sys.exit(m.media(Path({str(self.dir)!r}),spec['media'],sys.stdout.buffer))")
        with patch.object(accounts, "command", lambda _a, fd: [sys.executable, "-c", code, str(fd)]):
            row = self.rows(run)[0]
            self.assertEqual(row["name"], "a.png")
            self.assertEqual(self.get(f"/api/runs/{run.id}/media/{row['key']}").wfile.getvalue(), PNG)
            self.assertEqual(self.rows(self.run_("made /etc/a.png", account="neo-anil")), [])

    def test_an_account_cannot_send_more_than_the_file_had(self):
        run = self.run_(f"made {self.work}/a.png", account="neo-anil")
        flood = "import sys\nwhile True: sys.stdout.buffer.write(b'x' * 65536)"
        with patch.object(accounts, "command", lambda _a, _fd: [sys.executable, "-c", flood]), open(self.dir / "out", "wb") as out:
            self.assertFalse(media._ask(run.meta(), {"read": "x"}, out, 20, 1000))
        self.assertLessEqual((self.dir / "out").stat().st_size, 1000)

    def test_a_file_mentioned_later_shows_and_only_what_is_new_is_read(self):
        run = self.run_("nothing yet")
        self.assertEqual(self.rows(run), [])
        run.append_event({"kind": "text", "title": "", "body": "now b.mp4", "data": {}}, 1)
        media._lists.clear()  # a few seconds later
        with patch.object(media.Mentions, "feed", autospec=True, side_effect=media.Mentions.feed) as feed:
            self.assertEqual([r["name"] for r in self.rows(run)], ["b.mp4"])
        self.assertEqual(feed.call_count, 1)

    def test_only_a_few_copies_at_once(self):
        for i in range(8):
            (self.work / f"v{i}.png").write_bytes(PNG + bytes([i]))
        run = self.run_(" ".join(f"v{i}.png" for i in range(8)))
        now, most, lock, real = [0], [0], threading.Lock(), media._copy

        def slow(*args):
            with lock:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.03)
            with lock:
                now[0] -= 1
            return real(*args)

        with patch.object(media, "_copy", slow):
            threads = [threading.Thread(target=lambda k=r["key"]: media.fetch(run, k)[0].close()) for r in media.listing(run)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual((most[0], len(list((self.dir / "media").iterdir()))), (3, 8))

    def test_whose_files(self):
        own = {"slack_user": AJAY, "account": "neo-ajay"}
        with patch.object(accounts, "enabled", return_value=True), patch.object(accounts, "owner_account", return_value="neo-anil"):
            self.assertTrue(server.may_see_files({"slack_user": OWNER, "account": "neo-anil"}, None))
            self.assertFalse(server.may_see_files(own, None))  # the owner may open the run, not the files
            self.assertTrue(server.may_see_files(own, AJAY))
            self.assertFalse(server.may_see_files({**own, "account": "neo-anil"}, AJAY))
            self.assertFalse(server.may_see_files({**own, "kind": "a2a-work"}, AJAY))
            self.assertFalse(server.may_see_files({"slack_user": OWNER, "account": "neo-ajay"}, AJAY))

    def test_copies_are_bounded(self):
        root = self.dir / "media"
        root.mkdir()
        for i in range(4):
            (root / f"f{i}").write_bytes(b"x" * 10)
            os.utime(root / f"f{i}", (i, i))
        (root / "old.part").write_bytes(b"x")
        os.utime(root / "old.part", (1, 1))
        with patch.object(media, "KEEP_BYTES", 25):
            media._sweep(root, root / "f0")
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["f0", "f3"])


class ReplyTest(Base):
    def post(self, run, text="go on", **more):
        body = json.dumps({"prompt": text, **more}).encode()
        h = self.handler(f"/api/runs/{run.id}/message", "POST", headers={"Authorization": "Bearer owner-secret"}, body=body)
        h.do_POST()
        return h.out[-1]

    def test_a_reply_on_a_closed_live_run_goes_to_its_thread(self):
        run = Run.create("claude", "x", str(self.dir), "readonly", "slack", extra={"slack_user": OWNER, "slack_channel": "D1", "slack_thread": "1.0", "runtime": "herdr"})
        run.update_meta(status="closed", runtime="herdr")
        said = []

        def reply(meta, text):
            said.append((meta["slack_thread"], text))
            done = Future()
            done.set_result(None)
            return done

        self.assertEqual(self.post(run)[0], 409)  # no bot here to take it
        with patch.object(server, "REPLY", [reply]):
            self.assertTrue(server.page_run(run.meta(), person=False)["can_reply"])
            self.assertEqual(self.post(run)[0], 202)
            self.assertEqual(self.post(run, " ")[0], 400)
            run.update_meta(continued_by="r2")
            self.assertEqual(self.post(run)[0], 409)  # the conversation went on in another run
        self.assertEqual(said, [("1.0", "go on")])

    def test_trying_again_never_sends_twice(self):
        run = Run.create("claude", "x", str(self.dir), "readonly", "slack", extra={"slack_user": OWNER, "slack_channel": "D1", "slack_thread": "1.0"})
        run.update_meta(status="closed", runtime="herdr")
        sent = []

        def reply(_meta, _text):
            sent.append(Future())
            return sent[-1]

        with patch.object(server, "REPLY", [reply]), patch.object(server, "REPLY_SECONDS", 0.05):
            self.assertEqual(self.post(run, id="m1")[0], 504)  # Slack is slow
            sent[0].set_result(None)
            self.assertEqual(self.post(run, id="m1")[0], 202)
            self.assertEqual(len(sent), 1)
            self.post(run, id="m2")
            sent[1].set_exception(RuntimeError("channel_not_found"))
            self.post(run, id="m2")  # that one never arrived: it goes again
            self.assertEqual(len(sent), 3)


if __name__ == "__main__":
    unittest.main()
