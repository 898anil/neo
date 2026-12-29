import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import { OPEN_NEW_TASK } from "../task/NewTask";
import { Watches } from "./Watches";

const finding = (id: string, severity: string, over = {}) => ({
  id, watch_id: "sentry", watch: "Sentry", title: `Finding ${id}`, what: `What ${id}`, evidence: "500 events", next_step: "Check the handler",
  link: "https://sentry.io/x", repo: "acme/shop-api", severity, status: "new", first_seen: "2026-12-16T18:05:03Z", last_seen: "2026-12-18T18:05:03Z",
  times_seen: 3, run_id: "r-w1", task: "Fix the handler", cwd: "/home/neo-anil/code/shop-api", in_repo: true, work: null, ...over,
});
const data = {
  findings: [finding("f1", "high"), finding("f2", "low"), finding("f3", "medium", { status: "working", work: { session: "neo", pane_id: "w2:p1" } })],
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
    return reply(data);
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); resetApiCache(); });

it("lists new findings with severity counts, and the ones being fixed", async () => {
  render(<Watches />);
  expect(await screen.findByRole("button", { name: /High 1/ })).toBeInTheDocument();
  const found = screen.getByRole("list", { name: "Found by your watches" });
  expect(within(found).getAllByRole("link").map((a) => a.textContent)).toEqual([expect.stringContaining("Finding f1"), expect.stringContaining("Finding f2")]);
  const fixing = screen.getByRole("list", { name: "Being fixed" });
  expect(within(fixing).getByRole("link")).toHaveAttribute("href", "#/agent/neo/w2%3Ap1");
});

it("opens a finding with what, evidence and next step", async () => {
  render(<Watches findingId="f1" />);
  const pane = await screen.findByRole("region", { name: "Finding f1" });
  expect(within(pane).getByText("500 events")).toBeInTheDocument();
  expect(within(pane).getByText("Check the handler")).toBeInTheDocument();
  expect(within(pane).getByRole("link", { name: "Open in Sentry" })).toHaveAttribute("href", "https://sentry.io/x");
  expect(within(pane).getByRole("link", { name: "How the watch found it" })).toHaveAttribute("href", "#/run/r-w1");
});

it("Start working on it opens New task filled in from the finding", async () => {
  const seen: unknown[] = [];
  const on = (e: Event) => seen.push((e as CustomEvent).detail);
  window.addEventListener(OPEN_NEW_TASK, on);
  render(<Watches findingId="f1" />);
  fireEvent.click(await screen.findByRole("button", { name: "Start working on it" }));
  window.removeEventListener(OPEN_NEW_TASK, on);
  expect(seen).toEqual([{ prompt: "Fix the handler", cwd: "/home/neo-anil/code/shop-api", where: "branch", finding: "f1" }]);
});

it("dismisses a finding", async () => {
  render(<Watches findingId="f1" />);
  fireEvent.click(await screen.findByRole("button", { name: "Dismiss" }));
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
