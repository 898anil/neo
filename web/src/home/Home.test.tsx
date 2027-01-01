import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { Home as HomeData, HomeRow } from "../api/types";
import { UNDO_MS, UndoProvider } from "../app/Undo";
import { Home } from "./Home";

const NOW = 1797605933;
const row = (over: Partial<HomeRow>): HomeRow => ({ key: "run:x", kind: "run", title: "A task", href: "#/run/x", at: NOW - 60, ...over }) as HomeRow;
const data: HomeData = {
  now: NOW, since: NOW - 3600, counts: {}, moved: [], regressed: [], others: [],
  decide: [
    row({ key: "run:a", title: "Ship it", do_it: "move the marker", card: { headline: "Let v2.724.1 ship", do_label: "Move marker", recommend: "Point it at main" } }),
    row({ key: "agent:b", href: "#/agent/neo/w4%3Ap1", title: "Locked out user", question: "Approve sign-up?" }),
  ],
  in_flight: [row({ key: "run:c", title: "Nightly agents dashboard", needs: "working", line: "grading run 4 of 6", opened: NOW - 2460 })],
};

function setup(delay = 40) {
  const calls: string[] = [];
  let resolveClose: (r: Response) => void = () => {};
  vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = String(input);
    calls.push(url);
    if (url.endsWith("/api/home/close")) return new Promise((r) => { resolveClose = r; });
    return Promise.resolve(new Response('{"ok":true}', { status: 202 }));
  });
  const view = render(<UndoProvider delayMs={delay}><Home home={data} refresh={async () => {}} /></UndoProvider>);
  rerenderHome = (d) => view.rerender(<UndoProvider delayMs={delay}><Home home={d} refresh={async () => {}} /></UndoProvider>);
  return { calls, finishClose: () => resolveClose(new Response('{"ok":true}')) };
}

afterEach(() => { vi.restoreAllMocks(); location.hash = ""; });

it("waits five seconds before doing anything by default", () => {
  expect(UNDO_MS).toBe(5000);
});

it("shows the verdict and one row per ask with its number key", () => {
  setup();
  expect(screen.getByText("2 things need you")).toBeInTheDocument();
  const asks = screen.getAllByRole("option");
  expect(asks).toHaveLength(2);
  expect(within(asks[0]).getByRole("button", { name: /Move marker/ })).toHaveTextContent("1");
  expect(within(asks[1]).getByRole("button", { name: /Open/ })).toHaveTextContent("2");
  expect(screen.queryByText(/grading run|Nightly agents/)).toBeNull(); // it runs: nothing for you to do
});

it("runs the recommendation after the undo window", async () => {
  const { calls } = setup();
  fireEvent.keyDown(window, { key: "1" });
  expect(screen.getByRole("status", { name: "Undo" })).toHaveTextContent("Move marker: Let v2.724.1 ship");
  expect(calls.filter((c) => c.endsWith("/api/home/do"))).toHaveLength(0);
  await waitFor(() => expect(calls.filter((c) => c.endsWith("/api/home/do"))).toHaveLength(1));
});

it("Undo cancels it", async () => {
  const { calls } = setup(80);
  fireEvent.keyDown(window, { key: "1" });
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  await act(() => new Promise((r) => setTimeout(r, 160)));
  expect(calls.filter((c) => c.endsWith("/api/home/do"))).toHaveLength(0);
});

it("moves with J and K and opens with Enter", () => {
  setup();
  const asks = () => screen.getAllByRole("option");
  expect(asks()[0]).toHaveAttribute("aria-selected", "true");
  fireEvent.keyDown(window, { key: "j" });
  expect(asks()[1]).toHaveAttribute("aria-selected", "true");
  fireEvent.keyDown(window, { key: "Enter" });
  expect(location.hash).toBe("#/item/agent%3Ab");
  fireEvent.keyDown(window, { key: "k" });
  expect(asks()[0]).toHaveAttribute("aria-selected", "true");
});

it("Close removes the row before the server answers", async () => {
  const { finishClose } = setup();
  fireEvent.click(within(screen.getAllByRole("option")[1]).getByRole("button", { name: "Close" }));
  expect(screen.getAllByRole("option")).toHaveLength(1);
  expect(screen.getByText("1 thing needs you")).toBeInTheDocument();
  finishClose();
});

it("ignores number keys while typing", () => {
  const { calls } = setup();
  const input = document.createElement("input");
  document.body.appendChild(input);
  fireEvent.keyDown(input, { key: "1" });
  expect(screen.queryByRole("status", { name: "Undo" })).toBeNull();
  expect(calls.filter((c) => !c.endsWith("/api/usage"))).toHaveLength(0); // reads are fine, no action
  input.remove();
});

it("keeps rows where they were when a new ask arrives", () => {
  setup();
  const fresh = { ...data, decide: [row({ key: "run:new", title: "Brand new" }), ...data.decide] };
  cleanupAndRender(fresh);
  expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual([
    expect.stringContaining("Let v2.724.1 ship"), expect.stringContaining("Locked out user"), expect.stringContaining("Brand new"),
  ]);
});

let rerenderHome: (d: HomeData) => void = () => {};
function cleanupAndRender(d: HomeData) { rerenderHome(d); }

it("Enter on a focused button presses that button, not open", () => {
  setup();
  const close = within(screen.getAllByRole("option")[1]).getByRole("button", { name: "Close" });
  close.focus();
  fireEvent.keyDown(close, { key: "Enter" });
  expect(location.hash).toBe("");
});

it("asks about what stopped before finishing, opens it, and closes it", () => {
  const { calls } = setup();
  rerenderHome({ ...data, decide: [], unfinished: [row({ key: "agent:u", href: "#/agent/neo/w9%3Ap1", title: "Migrate the table", line: "half the rows moved", result: "partial" })] });
  expect(screen.getByRole("option")).toHaveTextContent("Stopped early: half the rows moved");
  fireEvent.keyDown(window, { key: "1" });
  expect(location.hash).toBe("#/agent/neo/w9%3Ap1/u");
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.getByText("All clear")).toBeInTheDocument();
  expect(calls).toContain("/api/home/close");
});

it("the first three are cards and the rest are lines", () => {
  setup();
  rerenderHome({ ...data, decide: [1, 2, 3, 4, 5].map((i) => row({ key: `run:${i}`, title: `Ask ${i}` })) });
  expect(screen.getAllByRole("option").map((o) => o.classList.contains("card"))).toEqual([true, true, true, false, false]);
});

it("Remind me later takes the row away at once and sends the time picked", async () => {
  const bodies: unknown[] = [];
  const { calls } = setup();
  vi.mocked(fetch).mockImplementation((input, init) => { calls.push(String(input)); if (init?.body) bodies.push(JSON.parse(String(init.body))); return Promise.resolve(new Response('{"ok":true}')); });
  fireEvent.click(screen.getByRole("button", { name: "Remind me later: Let v2.724.1 ship" }));
  const before = Date.now() / 1000;
  fireEvent.click(screen.getByRole("menuitem", { name: /In 1 hour/ }));
  expect(screen.getAllByRole("option")).toHaveLength(1);
  await waitFor(() => expect(calls).toContain("/api/home/later"));
  const sent = bodies.find((b) => (b as { until?: number }).until) as { items: unknown; until: number };
  expect(sent.items).toEqual([{ key: "run:a", at: NOW - 60 }]);
  expect(Math.abs(sent.until - before - 3600)).toBeLessThan(5);
});

it("L opens the menu, Escape shuts it, and Undo keeps the row", () => {
  const { calls } = setup(80);
  fireEvent.keyDown(window, { key: "l" });
  const menu = screen.getByRole("menu", { name: "Remind me" });
  expect(document.activeElement).toBe(within(menu).getAllByRole("menuitem")[0]);
  fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
  expect(document.activeElement).toBe(within(menu).getAllByRole("menuitem")[1]);
  fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  expect(screen.queryByRole("menu")).toBeNull();
  fireEvent.keyDown(window, { key: "l" });
  fireEvent.click(screen.getByRole("menuitem", { name: /Tomorrow/ }));
  expect(screen.getAllByRole("option")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(screen.getAllByRole("option")).toHaveLength(2);
  expect(calls).not.toContain("/api/home/later");
});

it("draws how far a PR that waits for you is, and shows nothing that does not need you", () => {
  setup();
  const opened = vi.spyOn(window, "open").mockReturnValue(null);
  const task = { id: "r9", title: "Fix it", bucket: "done" as const, word: "PR to review", line: "", at: NOW, live: false,
    prs: [{ url: "https://x.invalid/7", number: 7, repo: "shop-api", state: "OPEN" as const, ci: "SUCCESS" }] };
  rerenderHome({ ...data, decide: [], closable: 41, later: 2, reviews: [row({ key: "run:r9", title: "Fix it", question: "PR to review", pr_href: "https://x.invalid/7", task })],
    regressed: [1, 2, 3].map((i) => row({ key: `loop:${i}`, kind: "loop", title: `Alert ${i}`, href: "#/x" })) });
  const track = screen.getByRole("list", { name: "How far it is" });
  expect(within(track).getAllByRole("listitem").map((l) => `${l.textContent} ${l.className}`)).toEqual(["PR ok", "Checks ok", "Merge you", "Live todo"]);
  fireEvent.keyDown(window, { key: "1" });
  expect(opened).toHaveBeenCalledWith("https://x.invalid/7", "_blank", "noreferrer");
  expect(screen.queryByText(/came back|safe to close|put off|Alert 1/)).toBeNull();
});

it("closing a finished task from Home gives the time to undo", async () => {
  const { calls } = setup(80);
  const task = { id: "r9", title: "Fix it", bucket: "done" as const, word: "PR to review", line: "", at: NOW, live: true, session: "neo", pane: "w1:p1" };
  rerenderHome({ ...data, decide: [], reviews: [row({ key: "run:r9", title: "Fix it", question: "PR to review", pr_href: "https://x.invalid/7", task })] });
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryAllByRole("option")).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(screen.getAllByRole("option")).toHaveLength(1);
  await act(() => new Promise((r) => setTimeout(r, 160)));
  expect(calls).not.toContain("/api/tasks/close");
});

it("a closed row that asks again is shown, and a reminder whose time has come goes first", async () => {
  const { finishClose } = setup();
  fireEvent.click(within(screen.getAllByRole("option")[1]).getByRole("button", { name: "Close" }));
  finishClose();
  await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(2)); // this page still has it: it asked something new
  rerenderHome({ ...data, decide: [...data.decide, row({ key: "run:back", title: "Was put off", reminded_at: NOW })] });
  expect(screen.getAllByRole("option")[0]).toHaveTextContent("ReminderWas put off");
});

it("Close on a mention dismisses it", () => {
  const { calls } = setup();
  rerenderHome({ ...data, decide: [row({ key: "mention:m1", kind: "mention", title: "Kim tagged you" })] });
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(calls).toContain("/api/mentions/m1/dismiss");
});
