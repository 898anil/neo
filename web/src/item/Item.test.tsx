import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { Home, HomeRow } from "../api/types";
import { UndoProvider } from "../app/Undo";
import { Item } from "./Item";

const NOW = 1797605933;
const loopRow = {
  key: "loop:ab", kind: "loop", title: "[PROD][FIRING] UsageGovernorUsageWriteFailing (1)", href: "#/run/r1", at: NOW - 600,
  do_it: "promote the fix", repo: "shop-api", pr_href: "https://github.com/x/pull/1",
  card: { recommend: "Promote v2.737 to stage", did: "Found the cause in the usage writer.", risk: "Not checked on stage" },
  loop: { stage: "fix_pr", history: [{ stage: "detected", at: NOW - 900, note: "fired" }, { stage: "rca", at: NOW - 800, note: "writer drops rows" }, { stage: "fix_pr", at: NOW - 700, note: "PR #1" }] },
} as unknown as HomeRow;
const home = { now: NOW, since: null, counts: {}, decide: [loopRow], in_flight: [], others: [], moved: [], regressed: [] } as Home;

afterEach(() => vi.restoreAllMocks());

it("shows the alert, Neo's recommendation and its path", () => {
  render(<UndoProvider delayMs={30}><Item itemKey="loop:ab" home={home} refresh={async () => {}} /></UndoProvider>);
  expect(screen.getByRole("heading", { name: "UsageGovernorUsageWriteFailing" })).toBeInTheDocument();
  expect(screen.getByText("Promote v2.737 to stage")).toBeInTheDocument();
  expect(screen.getByText("Found the cause in the usage writer.")).toBeInTheDocument();
  expect(screen.getByText("Fix opened")).toBeInTheDocument();
  expect(screen.getByText("writer drops rows")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open the run" })).toHaveAttribute("href", "#/run/r1");
});

it("Cmd+. runs the quick fix through Undo", async () => {
  const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response('{"ok":true}', { status: 202 }));
  render(<UndoProvider delayMs={30}><Item itemKey="loop:ab" home={home} refresh={async () => {}} /></UndoProvider>);
  fireEvent.keyDown(window, { key: ".", metaKey: true });
  expect(screen.getByRole("status", { name: "Undo" })).toBeInTheDocument();
  await waitFor(() => expect(fetch.mock.calls.some(([u]) => String(u).endsWith("/api/home/do"))).toBe(true));
});

it("says so when the item is no longer on the list", () => {
  render(<UndoProvider><Item itemKey="loop:gone" home={home} refresh={async () => {}} /></UndoProvider>);
  expect(screen.getByText("This item is no longer on your list.")).toBeInTheDocument();
});
