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
  expect(screen.getByText("2 things need you.")).toBeInTheDocument();
  const asks = screen.getAllByRole("option");
  expect(asks).toHaveLength(2);
  expect(within(asks[0]).getByRole("button", { name: /Move marker/ })).toHaveTextContent("1");
  expect(within(asks[1]).getByRole("button", { name: /Open/ })).toHaveTextContent("2");
  expect(screen.getByText("grading run 4 of 6")).toBeInTheDocument();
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
  expect(screen.getByText("1 thing needs you.")).toBeInTheDocument();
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

it("lists what stopped before finishing, and closes it", async () => {
  const { calls } = setup();
  rerenderHome({ ...data, decide: [], unfinished: [row({ key: "agent:u", href: "#/agent/neo/w9%3Ap1", title: "Migrate the table", line: "half the rows moved", result: "partial" })] });
  const section = screen.getByRole("region", { name: "Stopped before finishing" });
  expect(within(section).getByRole("link", { name: "Migrate the table" })).toHaveAttribute("href", "#/agent/neo/w9%3Ap1/u");
  expect(within(section).getByText("half the rows moved")).toBeInTheDocument();
  expect(screen.getByText("1 stopped before finishing.")).toBeInTheDocument();
  fireEvent.click(within(section).getByRole("button", { name: "Close Migrate the table" }));
  expect(screen.queryByRole("region", { name: "Stopped before finishing" })).toBeNull();
  expect(calls).toContain("/api/home/close");
});
