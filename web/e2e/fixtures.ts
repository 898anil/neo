import type { Page, Route } from "@playwright/test";

const NOW = Math.floor(Date.now() / 1000);
export const home = {
  now: NOW, since: NOW - 3600, counts: {},
  decide: [
    { key: "run:a", kind: "run", title: "Ship release", href: "#/run/a", at: NOW - 600, do_it: "move the marker",
      card: { headline: "Let v2.724.1 ship", do_label: "Move marker", recommend: "Point the marker at main" } },
    { key: "agent:s1", kind: "agent", title: "Locked out user", href: "#/agent/neo/w4%3Ap1", at: NOW - 300, question: "Approve the sign-up?" },
  ],
  in_flight: [{ key: "run:c", kind: "run", title: "Nightly agents dashboard", href: "#/run/c", at: NOW, needs: "working", line: "grading run 4 of 6", opened: NOW - 2460 }],
  others: [], moved: [], closable: 12, later: 1,
  regressed: [1, 2, 3].map((i) => ({ key: `loop:${i}`, kind: "loop", title: `QueueStale ${i}`, href: "https://example.invalid/a", at: NOW - i * 900, line: "fired again" })),
};
export const overview = { viewer: { owner: true }, agents: [{ session: "neo", pane_id: "w4:p1", session_id: "s1", title: "Locked out user", status: "idle", cwd: "/home/me/code" },
  { session: "neo", pane_id: "w5:p1", session_id: "s2", title: "Nightly agents dashboard", status: "working" }], runs: [] };
export const agent = { session: "neo", pane_id: "w5:p1", session_id: "s2", title: "Nightly agents dashboard", status: "idle",
  events: [{ kind: "prompt", title: "You", body: "start grading", ts: NOW - 100 }, { kind: "text", title: "Claude", body: "Graded run 3 of 6." }], events_from: 0 };

export const digest = { status: "ready", made_at: NOW - 120, data: {
  kind: "fix", state: "working", state_note: "grading run 4", intent: "Grade the six nightly agent runs", outcome_result: "pending",
  outcome_headline: "Three of six runs graded, all passing", needs_you: "",
  plan: [{ step: "Grade runs 1 to 3", status: "done", note: "all pass" }, { step: "Grade runs 4 to 6", status: "doing", note: "" }],
  chain: { title: "", nodes: [] }, options: [], choice_why: "", choice_flip: "", numbers: [{ value: "3/6", label: "graded", tone: "ok" }],
  changes: [], checks: [], timeline: [], next: "Grade run 4", confidence: "medium", confidence_why: "", evidence: [] } };

const LONG = Array.from({ length: 30 }, (_, i) => `Paragraph ${i + 1} of the notes.`).join("\n\n");
export const tasks = { total: 3, rows: [
  { id: "r1", title: "Fix the export", bucket: "needs", word: "Needs you", line: "Pick A (rewrite) or B (patch) before I go on", source: "slack", repo: "shop-api", slack: "https://example.invalid/p1", at: NOW - 120, live: true, session: "neo", pane: "w5:p1", sid: "s2", cost: 1.5 },
  { id: "20261218-120000-abcdef", title: "Weekly numbers", bucket: "running", word: "Working", line: "Reading the warehouse tables", source: "slack", repo: "", slack: "https://example.invalid/p2", at: NOW - 30, live: false },
  { id: "r3", title: "Old question", bucket: "done", word: "Done", line: "Answered in the thread", source: "dashboard", repo: "shop-web", at: NOW - 90000, live: false, cost: 0.4, group: "close" }] };
const RUN_EVENTS = [{ kind: "prompt", title: "You", body: "Why is <https://example.invalid/t|this thread> stuck?" },
  { kind: "text", title: "Claude", body: LONG }, { kind: "tool_call", title: "Bash", body: "gh pr view 7" }, { kind: "tool_result", body: "https://example.invalid/pull/7" },
  { kind: "text", title: "Claude", body: "## Fixed\n\n- **Cause:** the `retry` flag\n- PR: [#7](https://example.invalid/pull/7)\n\n| Check | Result |\n|---|---|\n| Tests | pass |" }];

export async function stubApi(page: Page, calls: string[], opts: { slowSendMs?: number } = {}) {
  await page.route("**/api/**", async (route: Route) => {
    const url = new URL(route.request().url());
    const method = route.request().method();
    calls.push(`${method} ${url.pathname}`);
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (url.pathname === "/api/home") return json(home); // ?view=glance included
    const live = url.pathname.match(/^\/api\/runs\/(live-\d)\/stream$/);
    if (live) { // live-1 is the fixture agent's conversation; live-2's pane now runs another one
      const meta = { id: live[1], title: "Live run", status: "waiting", runtime: "herdr", herdr_session: "neo", herdr_pane: "w5:p1",
        session_id: live[1] === "live-1" ? "s2" : "s-gone" };
      return route.fulfill({ status: 200, contentType: "text/event-stream", body: `event: window\ndata: {"from":0}\n\nevent: meta\ndata: ${JSON.stringify(meta)}\n\n` });
    }
    if (url.pathname === "/api/tasks") return json(tasks);
    if (url.pathname.startsWith("/api/runs/20261218-120000-abcdef")) {
      const meta = { id: "20261218-120000-abcdef", title: "Weekly numbers", status: "done", runtime: "headless", slack_url: "https://example.invalid/p2" };
      if (!url.pathname.endsWith("/stream")) return json(meta);
      return route.fulfill({ status: 200, contentType: "text/event-stream", body: `event: window\ndata: {"from":0}\n\nevent: meta\ndata: ${JSON.stringify(meta)}\n\n`
        + RUN_EVENTS.map((e, i) => `id: ${i}\nevent: timeline\ndata: ${JSON.stringify(e)}\n\n`).join("") });
    }
    if (url.pathname === "/api/overview") return json(overview);
    if (url.pathname === "/api/digest") return json(digest);
    if (url.pathname === "/api/sessions") return json({ searched: 30, total: 900, results: [
      { path: "/p/old-1", engine: "claude", mtime: 1797600000, title: url.searchParams.get("q") ? "Pages bucket setup" : "Older work", cwd: "/home/me/code", repo: "code",
        hits: url.searchParams.get("q") ? [{ who: "you", text: "publish to pages", ts: 1 }] : [] }] });
    if (url.pathname === "/api/findings/f1" && method === "GET") return json({ id: "f1", watch_id: "sentry", watch: "Sentry", title: "Login 500s on stage",
      what: "Since 14:00 the login handler throws.", evidence: "40 events", severity: "high", status: "new", first_seen: "2026-12-18T14:00:00Z",
      last_seen: "2026-12-18T18:00:00Z", task: "Fix the login handler", cwd: "/home/me/code", in_repo: false, work: null });
    if (url.pathname === "/api/watches" && method === "GET") return json({
      watches: [{ id: "sentry", name: "Sentry", every: 120, hours: "work", enabled: true, instructions: "New Sentry issues", running: false, open: 1,
        last_run: { id: "r-w1", status: "done", created_at: "2026-12-18T18:01:55Z", watch_summary: "1 new issue" } }],
      findings: [{ id: "f1", watch_id: "sentry", watch: "Sentry", title: "Login 500s on stage", what: "Since 14:00 the login handler throws.", severity: "high",
        status: "new", first_seen: "2026-12-18T14:00:00Z", last_seen: "2026-12-18T18:00:00Z", times_seen: 2, run_id: "r-w1",
        task: "Fix the login handler", cwd: "/home/me/code", in_repo: false, work: null }],
      templates: [], system: [],
    });
    if (url.pathname === "/api/work" && method === "GET") return json({ mine: [
      { number: 7, repo: "acme/shop-api", repo_name: "shop-api", title: "fix: flaky login test", url: "https://example.invalid/7", ci: "FAILURE", review: "REVIEW_REQUIRED", draft: false, size: 12, updated_at: "2026-12-18T18:00:00Z" },
    ] });
    if (url.pathname === "/api/work/fix" && method === "POST") return json({ session: "neo", pane_id: "w8:p1" });
    if (url.pathname === "/api/usage") return json({ today_usd: 12.5, week_usd: 410, claude_limits: { windows: { seven_day: { used: 0.4, resets_at: 1797699600 } } } });
    if (url.pathname === "/api/settings" && method === "GET") return json({ default_engine: "claude", notifications: { paused: false, until: null, text: "Notifications are on." } });
    if (url.pathname === "/api/live" && method === "POST") return json({ session: "neo", pane_id: "w5:p1" }, 201);
    if (url.pathname.startsWith("/api/agents/") && method === "GET") return json(agent);
    if (url.pathname.endsWith("/prompt")) {
      await new Promise((r) => setTimeout(r, opts.slowSendMs ?? 0));
      return json({ ok: true });
    }
    return json({ ok: true }, 202);
  });
}
