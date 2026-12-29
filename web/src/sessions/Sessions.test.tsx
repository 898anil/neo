import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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
  expect(screen.getByText("pick A or B")).toBeInTheDocument();
  expect(screen.getByText("Slack · shop-api")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open thread" })).toHaveAttribute("href", "https://x.slack.com/p1");
  expect(screen.getByRole("link", { name: "Waiting on you 1" })).toBeInTheDocument();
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
