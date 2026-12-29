import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import type { Overview } from "../api/types";
import { NewTask, openNewTask, recentFolders } from "./NewTask";

const ov = (owner: boolean): Overview => ({
  agents: [{ session: "neo", pane_id: "w1:p1", status: "idle", cwd: "/home/neo-anil/code" }],
  runs: [{ id: "r0", cwd: "/home/neo/slack-claude-bot/runs/20261217-1" }, { id: "r1", cwd: "/home/neo-anil/code/shop-api" }],
  viewer: { owner }, default_engine: "claude",
});

const reply = (body: unknown, status = 201) => Promise.resolve(new Response(JSON.stringify(body), { status }));
beforeEach(() => { localStorage.clear(); location.hash = "#/"; vi.spyOn(globalThis, "fetch"); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); resetApiCache(); });

const open = (o: Overview) => {
  render(<NewTask overview={o} />);
  act(() => openNewTask());
};
const sent = () => JSON.parse(String((vi.mocked(fetch).mock.calls.at(-1)![1] as RequestInit).body));

it("suggests your folders, not Neo's own run folders", () => {
  expect(recentFolders(ov(true))).toEqual(["/home/neo-anil/code", "/home/neo-anil/code/shop-api"]);
});

it("starts a live agent in the folder and opens it", async () => {
  vi.mocked(fetch).mockImplementation(() => reply({ session: "neo", pane_id: "w9:p1" }));
  open(ov(true));
  fireEvent.change(screen.getByLabelText("Task"), { target: { value: "fix the login test" } });
  fireEvent.click(screen.getByRole("button", { name: "Start task" }));
  await waitFor(() => expect(location.hash).toBe("#/agent/neo/w9%3Ap1"));
  expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).toBe("/api/live");
  expect(sent()).toMatchObject({ prompt: "fix the login test", cwd: "/home/neo-anil/code", engine: "claude", mode: "full", branch: false });
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("starts a background run on a new branch with Codex", async () => {
  vi.mocked(fetch).mockImplementation(() => reply({ id: "20261218-1" }));
  open(ov(true));
  fireEvent.click(screen.getByRole("radio", { name: "Codex" }));
  fireEvent.click(screen.getByRole("radio", { name: "In the background" }));
  fireEvent.click(screen.getByRole("radio", { name: "On a new branch" }));
  fireEvent.click(screen.getByRole("button", { name: "shop-api" }));
  fireEvent.change(screen.getByLabelText("Task"), { target: { value: "bump deps" } });
  fireEvent.keyDown(screen.getByLabelText("Task"), { key: "Enter", metaKey: true });
  await waitFor(() => expect(location.hash).toBe("#/run/20261218-1"));
  expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).toBe("/api/runs");
  expect(sent()).toMatchObject({ engine: "codex", branch: true, cwd: "/home/neo-anil/code/shop-api" });
});

it("a teammate gets the task box only, and it runs in the background", async () => {
  vi.mocked(fetch).mockImplementation(() => reply({ id: "r2" }));
  open(ov(false));
  expect(screen.queryByLabelText("Folder")).toBeNull();
  expect(screen.queryByRole("radio", { name: "Live" })).toBeNull();
  fireEvent.change(screen.getByLabelText("Task"), { target: { value: "summarise my week" } });
  fireEvent.click(screen.getByRole("button", { name: "Start task" }));
  await waitFor(() => expect(location.hash).toBe("#/run/r2"));
});

it("keeps what you wrote and says why when it cannot start", async () => {
  vi.mocked(fetch).mockImplementation(() => reply({ error: "no such folder" }, 400));
  open(ov(true));
  fireEvent.change(screen.getByLabelText("Task"), { target: { value: "do it" } });
  fireEvent.click(screen.getByRole("button", { name: "Start task" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("no such folder");
  expect(screen.getByLabelText("Task")).toHaveValue("do it");
  expect(screen.getByRole("button", { name: "Start task" })).toBeEnabled();
});

it("cannot start without a task, and remembers your choices next time", () => {
  open(ov(true));
  expect(screen.getByRole("button", { name: "Start task" })).toBeDisabled();
  fireEvent.click(screen.getByRole("radio", { name: "In the background" }));
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  act(() => openNewTask());
  expect(screen.getByRole("radio", { name: "In the background" })).toHaveAttribute("aria-checked", "true");
});

it("says a folder is needed when none is known yet", () => {
  open({ agents: [], runs: [], viewer: { owner: true } });
  fireEvent.change(screen.getByLabelText("Task"), { target: { value: "do it" } });
  expect(screen.getByRole("button", { name: "Start task" })).toBeDisabled();
  expect(screen.getByText("Enter the folder to work in.")).toBeInTheDocument();
});

it("fills in the folder when your sessions load after the dialog opened", () => {
  const { rerender } = render(<NewTask overview={undefined} />);
  act(() => openNewTask());
  expect(screen.getByLabelText("Folder")).toHaveValue("");
  expect(screen.getByText("Loading your folders…")).toBeInTheDocument();
  rerender(<NewTask overview={ov(true)} />);
  expect(screen.getByLabelText("Folder")).toHaveValue("/home/neo-anil/code");
});

it("opens filled in from a finding and sends the finding with the task", async () => {
  vi.mocked(fetch).mockImplementation(() => reply({ id: "r-9" }));
  render(<NewTask overview={ov(true)} />);
  act(() => openNewTask({ prompt: "Fix the handler", cwd: "/home/neo-anil/code/shop-api", where: "branch", finding: "f1" }));
  expect(screen.getByLabelText("Task")).toHaveValue("Fix the handler");
  expect(screen.getByLabelText("Folder")).toHaveValue("/home/neo-anil/code/shop-api");
  expect(screen.getByRole("radio", { name: "On a new branch" })).toHaveAttribute("aria-checked", "true");
  fireEvent.click(screen.getByRole("radio", { name: "In the background" }));
  fireEvent.click(screen.getByRole("button", { name: "Start task" }));
  await waitFor(() => expect(location.hash).toBe("#/run/r-9"));
  expect(sent()).toMatchObject({ prompt: "Fix the handler", branch: true, finding: "f1" });
});
