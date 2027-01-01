import { act, fireEvent, render, screen } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import type { TaskRow } from "../api/types";
import { UndoProvider } from "../app/Undo";
import { show } from "./closing";
import { Sessions } from "./Sessions";

const row = (id: string | null, bucket: TaskRow["bucket"], more: Partial<TaskRow> = {}): TaskRow =>
  ({ id, title: `Task ${id}`, bucket, word: bucket, line: "", source: "slack", repo: "", at: 1, live: false, ...more });
let rows: TaskRow[];
let posts: { path: string; body: { items: { id: string; pane?: string }[] } }[];
let refuse: { key: string; why: string }[];
beforeEach(() => {
  vi.useFakeTimers();
  resetApiCache();
  posts = [];
  refuse = [];
  rows = [row("a", "done"), row("b", "done"), row("c", "needs"), row("d", "running"), row("e", "done", { closed: true }),
    row(null, "done", { title: "By hand", live: true, session: "neo", pane: "w1:p1" }),
    row(null, "done", { title: "Left over", live: true, session: "neo", pane: "w2:p1", sid: "s2", by_neo: true })];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    if (init?.method === "POST") {
      const body = JSON.parse(String(init.body));
      posts.push({ path: String(input), body });
      const out = new Set(refuse.map((f) => f.key));
      const closed = String(input).endsWith("/close");
      rows = rows.map((r) => (body.items.some((i: { id: string; pane?: string }) => (r.id ? i.id === r.id : i.pane === r.pane)) && !out.has(r.id!) ? { ...r, closed } : r));
      return new Response(JSON.stringify({ closed: 1, failed: refuse }));
    }
    return new Response(JSON.stringify({ rows, total: rows.length }));
  });
});
afterEach(() => { show(["a", "b", "c"]); vi.useRealTimers(); vi.restoreAllMocks(); });
const open = async (filter: "all" | "closed" = "all") => { render(<UndoProvider><Sessions filter={filter} /></UndoProvider>); await act(async () => {}); };
const later = () => act(async () => { await vi.advanceTimersByTimeAsync(5100); });

it("closes one task after the time to undo, and it is gone from the list at once", async () => {
  await open();
  expect(screen.queryByText("Task e")).toBeNull();
  expect(screen.queryByRole("button", { name: "Close Task d" })).toBeNull(); // it is working
  fireEvent.click(screen.getByRole("button", { name: "Close Task a" }));
  expect(screen.queryByText("Task a")).toBeNull();
  expect(posts).toEqual([]);
  await later();
  expect(posts).toEqual([{ path: "/api/tasks/close", body: { items: [{ id: "a" }] } }]);
  expect(screen.queryByText("Task a")).toBeNull();
});

it("Undo keeps it", async () => {
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Close Task a" }));
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(screen.getByText("Task a")).toBeInTheDocument();
  await later();
  expect(posts).toEqual([]);
});

it("closes all that are done, but no terminal you opened yourself", async () => {
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Close all 3" }));
  await later();
  expect(posts[0].body.items.map((i) => i.id || i.pane)).toEqual(["a", "b", "w2:p1"]);
  expect(screen.getByText("Task c")).toBeInTheDocument();
  expect(screen.getByText("By hand")).toBeInTheDocument();
});

it("C closes the selected task and selects the next", async () => {
  await open();
  fireEvent.keyDown(window, { key: "j" });
  fireEvent.keyDown(window, { key: "c" });
  fireEvent.keyDown(window, { key: "c" }); // the first is sent now
  await later();
  expect(posts.map((p) => p.body.items[0].id)).toEqual(["c"]); // what needs you is first; the next one is working, so C leaves it
  fireEvent.keyDown(window, { key: "j" });
  fireEvent.keyDown(window, { key: "c" });
  fireEvent.keyDown(window, { key: "c" });
  await later();
  expect(posts.map((p) => p.body.items[0].id)).toEqual(["c", "a", "b"]);
});

it("one that could not be closed comes back and says why", async () => {
  refuse = [{ key: "a", why: "it is working" }];
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Close Task a" }));
  await later();
  expect(screen.getByText("Task a")).toBeInTheDocument();
  expect(screen.getByText(/it is working/)).toBeInTheDocument();
});

it("says why the first failed while the next waits for Undo", async () => {
  refuse = [{ key: "a", why: "it is working" }];
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Close Task a" }));
  fireEvent.click(screen.getByRole("button", { name: "Close Task b" }));
  await act(async () => {});
  expect(screen.getByRole("alert")).toHaveTextContent("it is working");
  expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
});

it("closed tasks can be put back", async () => {
  await open("closed");
  fireEvent.click(screen.getByRole("button", { name: "Put back Task e" }));
  await act(async () => {});
  expect(posts[0].path).toBe("/api/tasks/reopen");
  expect(screen.queryByText("Task e")).toBeNull();
});
