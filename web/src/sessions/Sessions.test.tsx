import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import type { TaskRow } from "../api/types";
import { Sessions } from "./Sessions";

const NOW = Date.now() / 1000;
const rows: TaskRow[] = [
  { id: "r1", title: "Fix the export", bucket: "needs", word: "Needs you", line: "pick A or B", source: "slack", repo: "shop-api", slack: "https://x.slack.com/p1", at: NOW - 60, live: false, cost: 1.5 },
  { id: "r2", title: "Weekly numbers", bucket: "done", word: "Done", line: "", source: "dashboard", repo: "", at: NOW - 7200, live: false },
];
let urls: string[];
beforeEach(() => {
  urls = [];
  resetApiCache();
  localStorage.clear();
  vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = new URL(String(input), "http://x");
    urls.push(url.pathname + url.search);
    const q = url.searchParams.get("q");
    const found = q ? [{ ...rows[1], id: "old", title: "From last spring" }] : rows;
    return Promise.resolve(new Response(JSON.stringify({ rows: found, total: q ? 1 : 2 }), { headers: { ETag: `"${url.search}"` } }));
  });
});
afterEach(() => vi.restoreAllMocks());

it("shows where each task stands and links to its Slack thread", async () => {
  render(<Sessions filter="all" />);
  expect(await screen.findByRole("link", { name: "Fix the export" })).toHaveAttribute("href", "#/run/r1/log");
  expect(screen.getByRole("link", { name: "Needs you 1" })).toBeInTheDocument();
  expect(screen.queryByText("pick A or B")).toBeNull(); // one line a task: the words are behind the arrow
  fireEvent.click(screen.getByRole("button", { name: "Latest status of Fix the export" }));
  const panel = screen.getByRole("region", { name: "Latest status" });
  expect(panel).toHaveTextContent("pick A or B");
  expect(panel).toHaveTextContent("Slack · shop-api · $1.50");
  expect(screen.getByRole("link", { name: "Slack thread" })).toHaveAttribute("href", "https://x.slack.com/p1");
});

it("searches on the server once you stop typing, keeping the list up meanwhile", async () => {
  render(<Sessions filter="all" />);
  await screen.findByText("Fix the export");
  const box = screen.getByRole("searchbox");
  fireEvent.change(box, { target: { value: "spr" } });
  fireEvent.change(box, { target: { value: "spring" } });
  expect(screen.getByText("Fix the export")).toBeInTheDocument();
  expect(await screen.findByText("From last spring")).toBeInTheDocument();
  expect(urls.filter((u) => u.includes("q="))).toEqual(["/api/tasks?q=spring"]);
});

it("asks for automatic runs only when ticked", async () => {
  render(<Sessions filter="all" />);
  await screen.findByText("Fix the export");
  expect(urls).toEqual(["/api/tasks"]);
  fireEvent.click(screen.getByRole("checkbox", { name: "Include automatic runs" }));
  await waitFor(() => expect(urls).toContain("/api/tasks?automatic=1"));
});

it("draws the last list at once when you come back", async () => {
  const first = render(<Sessions filter="all" />);
  await screen.findByText("Fix the export");
  first.unmount();
  vi.mocked(fetch).mockImplementation(() => new Promise(() => {}));
  render(<Sessions filter="all" />);
  expect(screen.getByText("Fix the export")).toBeInTheDocument();
});

it("says so when the list cannot be loaded", async () => {
  vi.mocked(fetch).mockResolvedValue(new Response('{"error":"broken"}', { status: 500 }));
  render(<Sessions filter="all" />);
  expect(await screen.findByRole("alert")).toHaveTextContent("broken");
});

it("opens a row to its latest status, and keeps the row's link for the task", async () => {
  const running: TaskRow = { id: "r3", title: "Deploy it", bucket: "running", word: "Working", line: "Roll out to dev", source: "slack", at: NOW, live: false, slack: "https://x.slack.com/p3",
    doing: { line: "Roll out to dev", said: "The build passed, so **dev** is next.", step: "Roll out to dev", step_at: new Date((NOW - 180) * 1000).toISOString() } };
  vi.mocked(fetch).mockImplementation((input) => Promise.resolve(new Response(JSON.stringify(String(input).includes("/api/digest") ? { status: "none" } : { rows: [running, ...rows], total: 3 }))));
  render(<Sessions filter="all" />);
  const button = await screen.findByRole("button", { name: "Latest status of Deploy it" });
  expect(button).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("region", { name: "Latest status" })).toBeNull();
  fireEvent.click(button);
  const panel = screen.getByRole("region", { name: "Latest status" });
  expect(panel).toHaveTextContent("Now Roll out to devfor 3m");
  expect(panel).toHaveTextContent("The build passed, so dev is next.");
  expect(panel).toHaveTextContent("Open the task");
  await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([u]) => String(u).includes("/api/digest?key=run%3Ar3"))).toBe(true));
  fireEvent.click(button);
  expect(screen.queryByRole("region", { name: "Latest status" })).toBeNull();
});

it("E opens the chosen row", async () => {
  render(<Sessions filter="all" />);
  await screen.findByText("Fix the export");
  fireEvent.keyDown(window, { key: "j" });
  fireEvent.keyDown(window, { key: "e" });
  expect(screen.getByRole("region", { name: "Latest status" })).toHaveTextContent("pick A or B");
});

it("groups tasks by what they ask of you, and offers to close only the finished ones", async () => {
  const pr = (state: "OPEN" | "MERGED", deploy?: "live" | "waiting") => [{ url: `https://x.invalid/${state}`, number: 7, repo: "shop", state, deploy }];
  const at = NOW - 60, base = { bucket: "done" as const, line: "", at, live: false };
  const list: TaskRow[] = [
    { ...base, id: "live", title: "Shipped", group: "close", word: "Live", prs: pr("MERGED", "live") },
    { ...base, id: "asked", title: "Asked", group: "close", word: "Done" },
    { ...base, id: "merged", title: "Merged one", group: "progress", word: "Merged, not live yet", prs: pr("MERGED", "waiting") },
    { ...base, id: "pr", title: "Has a PR", group: "you", word: "PR to review", prs: pr("OPEN") },
    { ...base, id: "off", title: "Put off", bucket: "needs", group: "progress", word: "Reminder set", later: NOW + 86400 * 2 },
  ];
  vi.mocked(fetch).mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ rows: list, total: 5 }))));
  render(<Sessions filter="all" />);
  const names = async (name: string) => within(await screen.findByRole("region", { name })).getAllByRole("listitem").map((r) => r.querySelector(".opens")!.textContent);
  expect(await names("Needs you")).toEqual(["Has a PR"]);
  expect(await names("In progress")).toEqual(["Merged one", "Put off"]);
  expect(await names("Safe to close")).toEqual(["Shipped", "Asked"]);
  expect(screen.getByRole("link", { name: "Open the PR of Has a PR" })).toHaveAttribute("href", "https://x.invalid/OPEN");
  expect(screen.getByRole("button", { name: "Close all 2" })).toBeInTheDocument();
  expect(screen.getByText(/^Reminder \w+/)).toBeInTheDocument();
});
