"""Dashboard v2: served at /v2/ to whoever may see the dashboard, and the card fields its glance reads."""

import json
from pathlib import Path
import unittest
import unittest.mock

from cos import cards, server
from tests.test_dashboard_people import Base


class V2RouteTest(Base):
    def setUp(self):
        super().setUp()
        self.root = server.STATIC / "v2"
        (self.root / "assets").mkdir(parents=True, exist_ok=True)
        self.made = []
        for rel, text in (("index.html", '<!doctype html><div id="root"></div>'), ("assets/app-t3st.js", "export {}")):
            path = self.root / rel
            if not path.exists():
                path.write_text(text)
                self.made.append(path)

    def tearDown(self):
        for path in self.made:
            path.unlink()
        super().tearDown()

    def raw(self, path, token="owner-secret"):
        h = self.handler(path, headers={"Authorization": f"Bearer {token}"} if token else None)
        del h._static  # the real file server, not the Base stub
        h.requestline, h.log_request = f"GET {path} HTTP/1.1", lambda *a: None
        h.do_GET()
        head, _, body = h.wfile.getvalue().partition(b"\r\n\r\n")
        status = int(head.split(b" ")[1]) if head else (h.out[-1][0] if h.out else 0)
        headers = dict(line.split(": ", 1) for line in head.decode().split("\r\n")[1:] if ": " in line)
        return status, headers, body

    def test_v2_index_is_served_to_the_owner(self):
        status, headers, body = self.raw("/v2/")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/html"))
        self.assertIn(b'<div id="root"', body)
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_v2_assets_get_their_type_and_cache(self):
        status, headers, _ = self.raw("/v2/assets/app-t3st.js")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/javascript; charset=utf-8")
        self.assertEqual(headers["Cache-Control"], "public, max-age=31536000, immutable")

    def test_v2_unknown_route_falls_back_to_index(self):
        status, headers, body = self.raw("/v2/item/whatever")
        self.assertEqual(status, 200)
        self.assertIn(b'<div id="root"', body)

    def test_v2_refuses_paths_outside_its_folder(self):
        for path in ("/v2/../server.py", "/v2/%2e%2e/server.py", "/v2/assets/../../server.py"):
            with self.subTest(path=path):
                status, _, body = self.raw(path)
                self.assertNotIn(b"import", body)
                self.assertIn(status, (200, 404))
                if status == 200:
                    self.assertIn(b'<div id="root"', body)

    def test_v2_needs_the_same_access_as_the_dashboard(self):
        status, _, body = self.raw("/v2/", token=None)
        self.assertEqual(status, 403)
        self.assertNotIn(b'<div id="root"', body)

    # v2 is the default: / sends the browser to /v2/, and the classic dashboard stays at /v1.

    def test_root_redirects_to_v2(self):
        status, headers, body = self.raw("/")
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], "/v2/")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(body, b"")

    def test_root_remembers_a_good_token_and_drops_it_from_the_address(self):
        with unittest.mock.patch.object(server.Handler, "_token_ok", return_value=True):
            status, headers, _ = self.raw("/?token=owner-secret")
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], "/v2/")
        self.assertIn("cos_token=owner-secret;", headers["Set-Cookie"])
        self.assertIn("HttpOnly", headers["Set-Cookie"])

    def test_root_does_not_remember_a_bad_token(self):
        h = self.handler("/?token=nope", headers={"Authorization": "Bearer owner-secret"})
        h.requestline, h.log_request = "GET /?token=nope HTTP/1.1", lambda *a: None
        with unittest.mock.patch.object(server.Handler, "_token_ok", return_value=False):
            h._to_default_dashboard()
        self.assertNotIn(b"Set-Cookie", h.wfile.getvalue())

    def test_root_needs_the_same_access_as_the_dashboard(self):
        status, headers, _ = self.raw("/", token=None)
        self.assertEqual(status, 403)
        self.assertNotIn("Location", headers)

    def test_classic_dashboard_is_at_v1(self):
        h = self.handler("/v1", headers={"Authorization": "Bearer owner-secret"})
        h.do_GET()
        self.assertEqual(h.out[-1], (200, "index.html"))


class GlanceHomeTest(Base):
    MOVED = {"key": "loop:a", "kind": "loop", "href": "#/run/1", "at": 5.0, "source": None, "title": "t", "line": "x" * 5000,
             "loop": {"stage": "rca", "status": "closed", "history": [{"note": "y" * 5000}]}, "card": {"did": "z" * 5000}}
    HOME = {"now": 9.0, "since": 1.0, "counts": {}, "decide": [{"key": "run:d", "loop": {"history": [1]}}],
            "moved": [MOVED], "monitoring": [{"key": "m"}], "in_flight": [], "others": [], "regressed": [], "quiet": 3}

    def get_home(self, query=""):
        h = self.handler("/api/home" + query, headers={"Authorization": "Bearer owner-secret"})
        with unittest.mock.patch("cos.home.home", return_value=json.loads(json.dumps(self.HOME))):
            h.do_GET()
        return h.out[-1]

    def test_glance_view_sends_only_what_the_glance_counts(self):
        status, body = self.get_home("?view=glance")
        self.assertEqual(status, 200)
        self.assertEqual(body["moved"], [{"key": "loop:a", "kind": "loop", "href": "#/run/1", "at": 5.0, "source": None,
                                          "loop": {"stage": "rca", "status": "closed"}}])
        self.assertEqual(body["monitoring"], [])
        self.assertEqual(body["decide"], self.HOME["decide"])  # what you open keeps its full history

    def test_plain_home_is_unchanged(self):
        status, body = self.get_home()
        self.assertEqual(body["moved"][0]["line"], "x" * 5000)
        self.assertEqual(body["monitoring"], [{"key": "m"}])


class StreamBatchingTest(Base):
    """A run's backlog goes out in a few network writes, not one per event: over Tailscale each flush
    costs about 10 ms, so a 735-event run took 7 s to appear."""

    class Wire:
        def __init__(self):
            self.chunks, self.flushes, self.pending = [], 0, b""

        def write(self, data):
            self.pending += data

        def flush(self):
            self.flushes += 1
            self.chunks.append(self.pending)
            self.pending = b""

    def stream(self, lines, query="", encoding=None):
        from types import SimpleNamespace
        (self.dir / "run").mkdir(exist_ok=True)
        run = SimpleNamespace(id="20261218-000000-abcdef", dir=self.dir / "run", meta=lambda: {})  # no real run: never touches accounts
        (run.dir / "events.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
        headers = {"Authorization": "Bearer owner-secret", **({"Accept-Encoding": encoding} if encoding else {})}
        h = self.handler(f"/api/runs/{run.id}/stream{query}", headers=headers)
        sent_headers = {}
        h.requestline, h.log_request = "GET / HTTP/1.1", lambda *a: None
        h.send_response = lambda *a, **k: None
        h.send_header = lambda k, v: sent_headers.__setitem__(k, v)
        h.end_headers = lambda: None
        wire = h.wfile = self.Wire()
        with unittest.mock.patch("cos.server.time.sleep", side_effect=BrokenPipeError), \
             unittest.mock.patch("cos.server.fresh_meta", return_value={"status": "done", "session_id": "s", "cost_usd": 0, "turns": 1}), \
             unittest.mock.patch("cos.server.fleet.mark_run_seen"):
            h._stream(run)
        return wire, sent_headers

    def test_lean_stream_is_cut_and_compressed_and_keeps_numbering(self):
        import zlib
        big = "x" * 50_000
        lines = [{"seq": 0, "kind": "debug", "body": big},
                 {"seq": 1, "kind": "tool_call", "title": "Bash", "body": "ls", "data": {"input": {"command": big}, "status": "ok"}},
                 {"seq": 2, "kind": "tool_result", "body": big},
                 {"seq": 3, "kind": "text", "body": "the answer " + big}]
        wire, headers = self.stream(lines, "?lean=1", encoding="gzip")
        self.assertEqual(headers.get("Content-Encoding"), "gzip")
        self.assertEqual(wire.pending, b"")
        text = zlib.decompressobj(31).decompress(b"".join(wire.chunks)).decode()  # a live stream has no end marker
        events = [json.loads(l[6:]) for l in text.split("\n") if l.startswith("data: {") and '"kind"' in l][:4]
        self.assertEqual([e["kind"] for e in events], ["debug", "tool_call", "tool_result", "text"])  # numbering kept
        self.assertEqual(events[0]["body"], "")
        self.assertEqual(events[1]["data"], {"status": "ok"})
        self.assertLess(len(events[2]["body"]), 2100)
        self.assertEqual(len(events[3]["body"]), len("the answer ") + 50_000)  # answers are never cut
        self.assertLess(sum(len(c) for c in wire.chunks), 5_000)
        self.assertIn(b"event: timeline", zlib.decompressobj(31).decompress(wire.chunks[0]))  # each flush can be read on its own

    def test_tail_opens_on_the_last_events_and_says_where(self):
        lines = [{"seq": i, "kind": "debug" if i % 2 else "text", "body": f"line {i}"} for i in range(10)]
        wire, _ = self.stream(lines, "?tail=2&lean=1")
        sent = (b"".join(wire.chunks) + wire.pending).decode()
        self.assertTrue(sent.startswith('event: window\ndata: {"from": 6}'))
        self.assertEqual(sent.count("event: timeline"), 4)  # lines 6..9, the hidden ones still numbered
        self.assertIn("line 8", sent)
        self.assertNotIn("line 4", sent)

    def test_from_wins_over_tail(self):
        wire, _ = self.stream([{"seq": i, "kind": "text", "body": f"l{i}"} for i in range(5)], "?from=1&tail=1")
        sent = (b"".join(wire.chunks) + wire.pending).decode()
        self.assertNotIn("event: window", sent)
        self.assertEqual(sent.count("event: timeline"), 4)

    def test_plain_stream_is_unchanged(self):
        wire, headers = self.stream([{"seq": 0, "kind": "debug", "body": "keep me"}], encoding="gzip")
        self.assertNotIn("Content-Encoding", headers)
        self.assertIn(b"keep me", b"".join(wire.chunks))

    def test_backlog_is_sent_in_a_few_flushes(self):
        wire, _ = self.stream([{"seq": i, "kind": "text", "body": f"line {i}"} for i in range(120)])
        sent = b"".join(wire.chunks) + wire.pending
        self.assertEqual(sent.count(b"event: timeline"), 120)
        self.assertLessEqual(wire.flushes, 4)
        self.assertEqual(wire.pending, b"")  # everything written was flushed before waiting


class CardFieldsTest(unittest.TestCase):
    def test_schema_offers_headline_and_do_label_without_requiring_them(self):
        for field in ("headline", "do_label"):
            self.assertIn(field, cards.CARD_SCHEMA["properties"])
            self.assertNotIn(field, cards.CARD_SCHEMA["required"])


if __name__ == "__main__":
    unittest.main()


class DigestDataTest(unittest.TestCase):
    def test_ready_digest_carries_its_fields_for_v2(self):
        from cos import digest
        data = {"state": "done", "outcome_headline": "Root cause found", "plan": [{"step": "Read logs", "status": "done", "note": ""}]}
        out = digest._public({"kind": "rca", "data": data, "made_at": 1, "model": "m"})
        self.assertEqual(out["data"], data)
        self.assertIn("html", out)  # the classic page still draws the html

    def test_old_html_digest_has_no_data(self):
        from cos import digest
        self.assertIsNone(digest._public({"kind": "other", "html": "<p>x</p>"}).get("data"))


class RunWindowTest(unittest.TestCase):
    """A long run opens on its last events; earlier ones are fetched page by page."""

    def setUp(self):
        import tempfile
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "events.jsonl"
        kinds = ["prompt", "debug", "tool_call", "debug", "tool_result", "text", "debug", "thinking", "tool_call", "text"]
        self.path.write_text("".join(json.dumps({"seq": i, "kind": k, "body": f"e{i}"}) + "\n" for i, k in enumerate(kinds)))

    def test_tail_start_counts_only_events_the_page_draws(self):
        from cos.server import tail_start
        self.assertEqual(tail_start(self.path, 3), 5)   # text 5, tool_call 8, text 9
        self.assertEqual(tail_start(self.path, 100), 0)
        self.assertEqual(tail_start(self.path, 0), 10)

    def test_older_events_pages_backwards_with_their_start(self):
        from cos.server import older_events
        page = older_events(self.path, before=5, n=2, lean=True)
        self.assertEqual(page["from"], 2)
        self.assertEqual([e["kind"] for e in page["events"]], ["tool_call", "tool_result"])
        first = older_events(self.path, before=2, n=5, lean=True)
        self.assertEqual(first["from"], 0)
        self.assertEqual([e["body"] for e in first["events"]], ["e0"])
        self.assertEqual(older_events(self.path, before=0, n=5, lean=True), {"from": 0, "events": []})

    def test_older_events_hides_what_a_person_may_not_see(self):
        from cos.server import older_events
        page = older_events(self.path, before=10, n=10, lean=True, hide=lambda line: '"prompt"' in line)
        self.assertNotIn("prompt", [e["kind"] for e in page["events"]])
