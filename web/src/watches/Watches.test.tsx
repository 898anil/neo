import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import { OPEN_NEW_TASK } from "../task/NewTask";
import { UndoProvider } from "../app/Undo";
import { Watches } from "./Watches";

const finding = (id: string, severity: string, over = {}) => ({
  id, watch_id: "sentry", watch: "Sentry", title: `Finding ${id}`, what: `What ${id}`, evidence: "500 events", next_step: "Check the handler",
  link: "https://sentry.io/x", repo: "acme/shop-api", severity, status: "new", first_seen: "2026-12-16T18:05:03Z", last_seen: "2026-12-18T18:05:03Z",
  times_seen: 3, run_id: "r-w1", task: "Fix the handler", cwd: "/home/neo-anil/code/shop-api", in_repo: true, work: null, ...over,
});
// As the server sends them: the list has neither the evidence nor the task, one finding has everything.
const short = ({ evidence: _e, next_step: _n, task: _t, cwd: _c, in_repo: _i, ...f }: ReturnType<typeof finding>) => f;
const shut = finding("f9", "medium", { status: "resolved", closed_why: "Not seen for 14 days", status_at: "2026-12-18T18:05:03Z" });
const data = {
  closed: [short(shut)], closed_total: 1, later: [short(finding("f8", "medium", { later: 4102444800 }))],
  findings: [finding("f1", "high"), finding("f2", "low"), finding("f3", "medium", { status: "working", work: { session: "neo", pane_id: "w2:p1" } })].map(short),
  watches: [{ id: "sentry", name: "Sentry", every: 120, hours: "work", enabled: true, instructions: "New Sentry issues", running: false, open: 2,
    last_run: { id: "r-w1", status: "done", created_at: "2026-12-18T18:01:55Z", watch_summary: "2 new issues" } }],
  templates: [{ name: "CI on main", instructions: "Watch CI on main" }],
  system: [],
};
const reply = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));
let posts: [string, unknown][] = [];
beforeEach(() => {
  posts = []; location.hash = "#/watches";
  vi.spyOn(globalThis, "fetch").mockImplementation((u, init) => {
    const url = String(u);
    if (init?.method === "POST") {
      posts.push([url, JSON.parse(String(init.body || "{}"))]);
      return reply(url === "/api/watches" ? { id: "ci-main" } : { ok: true });
    }
    const one = /\/api\/findings\/(\w+)$/.exec(url)?.[1];
    if (one) return reply(one === "f9" ? shut : finding(one, "high"));
    return reply(data);
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); resetApiCache(); });

const shownIn = (name: string) => within(screen.getByRole("list", { name })).getAllByRole("link").map((a) => a.textContent);

it("opens with what matters; low ones are in the full list", async () => {
  render(<Watches />);
  expect(await screen.findByRole("heading", { name: "1 worth a look" })).toBeInTheDocument();
  expect(shownIn("Worth a look")).toEqual([expect.stringContaining("Finding f1")]);
  expect(screen.queryByRole("list", { name: "All open" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show all 2" }));
  expect(shownIn("All open")).toEqual([expect.stringContaining("Finding f1"), expect.stringContaining("Finding f2")]);
  expect(screen.getByRole("button", { name: /High 1/ })).toBeInTheDocument();
  expect(within(screen.getByRole("list", { name: "Being fixed" })).getByRole("link")).toHaveAttribute("href", "#/agent/neo/w2%3Ap1");
});

it("Fix on a row hands over the whole task, not just the title", async () => {
  const seen: unknown[] = [];
  const on = (e: Event) => seen.push((e as CustomEvent).detail);
  window.addEventListener(OPEN_NEW_TASK, on);
  render(<Watches />);
  fireEvent.click(await screen.findByRole("button", { name: "Fix: Finding f1" }));
  await waitFor(() => expect(seen).toEqual([{ prompt: "Fix the handler", cwd: "/home/neo-anil/code/shop-api", where: "branch", finding: "f1" }]));
  window.removeEventListener(OPEN_NEW_TASK, on);
});

it("Ignore and Later take the row off at once, with the time to undo", async () => {
  render(<UndoProvider delayMs={40}><Watches /></UndoProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Ignore: Finding f1" }));
  expect(screen.getByRole("heading", { name: "Nothing needs you" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(screen.getByRole("heading", { name: "1 worth a look" })).toBeInTheDocument();
  expect(posts).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Remind me later: Finding f1" }));
  fireEvent.click(screen.getByRole("menuitem", { name: /Tomorrow morning/ }));
  await waitFor(() => expect(posts.map((p) => p[0])).toEqual(["/api/findings/f1/later"]));
  expect((posts[0][1] as { until: number }).until).toBeGreaterThan(Date.now() / 1000);
});

it("one put off can be brought back", async () => {
  render(<Watches />);
  fireEvent.click(await screen.findByRole("button", { name: "Bring back: Finding f8", hidden: true }));
  await waitFor(() => expect(posts).toContainEqual(["/api/findings/f8/later", { until: null }]));
});

it("a closed one says why, and can be reopened", async () => {
  render(<Watches findingId="f9" />);
  const pane = await screen.findByRole("region", { name: "Finding f9" });
  expect(pane).toHaveTextContent("Not seen for 14 days");
  fireEvent.click(within(pane).getByRole("button", { name: "Reopen" }));
  await waitFor(() => expect(posts).toContainEqual(["/api/findings/f9/reopen", {}]));
});

it("opens a finding with what, evidence and next step", async () => {
  render(<Watches findingId="f1" />);
  const pane = await screen.findByRole("region", { name: "Finding f1" });
  expect(await within(pane).findByText("500 events")).toBeInTheDocument();
  expect(within(pane).getByText("Check the handler")).toBeInTheDocument();
  expect(within(pane).getByRole("link", { name: "Open in Sentry" })).toHaveAttribute("href", "https://sentry.io/x");
  expect(within(pane).getByRole("link", { name: "How the watch found it" })).toHaveAttribute("href", "#/run/r-w1");
});

it("Fix in the open finding opens New task filled in from the finding", async () => {
  const seen: unknown[] = [];
  const on = (e: Event) => seen.push((e as CustomEvent).detail);
  window.addEventListener(OPEN_NEW_TASK, on);
  render(<Watches findingId="f1" />);
  const start = await screen.findByRole("button", { name: "Fix" });
  await waitFor(() => expect(start).toBeEnabled()); // once the whole finding is here
  fireEvent.click(start);
  window.removeEventListener(OPEN_NEW_TASK, on);
  expect(seen).toEqual([{ prompt: "Fix the handler", cwd: "/home/neo-anil/code/shop-api", where: "branch", finding: "f1" }]);
});

it("ignores a finding", async () => {
  render(<Watches findingId="f1" />);
  fireEvent.click(await screen.findByRole("button", { name: "Ignore" }));
  await waitFor(() => expect(posts).toContainEqual(["/api/findings/f1/dismiss", {}]));
});

it("adds a watch from a template and checks it at once", async () => {
  render(<Watches />);
  fireEvent.click(await screen.findByRole("button", { name: "Add a watch" }));
  const dlg = screen.getByRole("dialog", { name: "Add a watch" });
  fireEvent.click(within(dlg).getByRole("button", { name: "CI on main" }));
  expect(within(dlg).getByLabelText("Name")).toHaveValue("CI on main");
  fireEvent.click(within(dlg).getByRole("radio", { name: "4 hours" }));
  fireEvent.click(within(dlg).getByRole("button", { name: "Add and check now" }));
  await waitFor(() => expect(posts.map((p) => p[0])).toEqual(["/api/watches", "/api/watches/ci-main/run"]));
  expect(posts[0][1]).toEqual({ name: "CI on main", instructions: "Watch CI on main", every: 240, hours: "work", enabled: true });
});

it("edits a watch: turn it off, check now, delete asks twice", async () => {
  render(<Watches />);
  fireEvent.click(await screen.findByRole("button", { name: /^Sentry/ }));
  const dlg = screen.getByRole("dialog", { name: "Watch: Sentry" });
  fireEvent.click(within(dlg).getByRole("button", { name: "Check now" }));
  await waitFor(() => expect(posts).toContainEqual(["/api/watches/sentry/run", {}]));
  fireEvent.click(await screen.findByRole("button", { name: /^Sentry/ }));
  const again = screen.getByRole("dialog", { name: "Watch: Sentry" });
  fireEvent.click(within(again).getByRole("button", { name: "Delete watch" }));
  expect(posts.some((p) => p[0].endsWith("/delete"))).toBe(false);
  fireEvent.click(within(again).getByRole("button", { name: "Click again to delete" }));
  await waitFor(() => expect(posts).toContainEqual(["/api/watches/sentry/delete", {}]));
});

it("Escape closes the watch editor", async () => {
  render(<Watches />);
  fireEvent.click(await screen.findByRole("button", { name: "Add a watch" }));
  act(() => { fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" }); });
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("keeps what neo is following in one shut line", async () => {
  const row = { kind: "loop" as const, href: "#/x", at: 1797605000 };
  render(<Watches home={{ now: 1797605933, since: null, counts: {}, in_flight: [], moved: [], decide: [], regressed: [{ ...row, key: "loop:b", title: "Queue is stale" }], others: [] }} />);
  const list = await screen.findByRole("list", { name: "Alerts and fixes neo is following", hidden: true });
  expect(list.closest("details")).not.toHaveAttribute("open");
  expect(within(list).getByRole("link", { hidden: true })).toHaveAttribute("href", "#/item/loop%3Ab");
});

it("is red and says why when a watch or a check can't see", async () => {
  const sys = { id: "s1", name: "Backups", kind: "job", loaded: true, schedule: "Every hour", about: "Backups are fresh" };
  vi.mocked(globalThis.fetch).mockImplementation(() => reply({ ...data, watches: [{ ...data.watches[0], blind: "Billing was refused" }],
    system: [{ ...sys, blind: "It has not run since Dec 17" }, { ...sys, id: "s2", name: "Releases" }] }));
  render(<Watches />);
  const lamp = async (name: string) => (await screen.findByText(name, { selector: ".wlist .t" })).closest("li")!;
  const sentry = await lamp("Sentry");
  expect(sentry).toHaveTextContent("It can't see its data. Billing was refused");
  expect(sentry.querySelector(".lamp")).toHaveClass("bad");
  const backups = await lamp("Backups");
  expect(backups).toHaveTextContent("It has not run since Dec 17.");
  expect(backups.querySelector(".lamp")).toHaveClass("bad");
  expect((await lamp("Releases")).querySelector(".lamp")).toHaveClass("good");
});
