import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import { Session } from "./Session";

const detail = (over = {}) => ({
  session: "neo", pane_id: "w4:p1", session_id: "sid-1", title: "Nightly agents dashboard", status: "idle",
  events: [{ kind: "prompt", title: "You", body: "start", ts: 1797600000 }, { kind: "text", title: "Claude", body: "Done with step one." }],
  events_from: 0, ...over,
});

afterEach(() => { vi.restoreAllMocks(); resetApiCache(); });

function mockFetch(handlers: { get?: () => Response; post?: () => Promise<Response> }) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    calls.push({ url: String(input), init });
    if ((init?.method || "GET") === "GET") return Promise.resolve(handlers.get ? handlers.get() : new Response(JSON.stringify(detail())));
    return handlers.post ? handlers.post() : Promise.resolve(new Response('{"ok":true}'));
  });
  return calls;
}

it("shows the conversation", async () => {
  mockFetch({});
  render(<Session route={{ name: "agent", session: "neo", pane: "w4:p1" }} />);
  expect(await screen.findByText("Done with step one.")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Nightly agents dashboard" })).toBeInTheDocument();
});

it("shows a sent message at once and clears the box, before the server answers", async () => {
  let answer: (r: Response) => void = () => {};
  const calls = mockFetch({ post: () => new Promise((r) => { answer = r; }) });
  render(<Session route={{ name: "agent", session: "neo", pane: "w4:p1" }} />);
  await screen.findByText("Done with step one.");
  const box = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(box, { target: { value: "now run the tests" } });
  fireEvent.keyDown(box, { key: "Enter" });
  expect(screen.getByText("now run the tests")).toBeInTheDocument();
  expect(screen.getByText("Sending")).toBeInTheDocument();
  expect(box).toHaveValue("");
  const post = calls.find((c) => c.init?.method === "POST")!;
  expect(post.url).toBe("/api/agents/neo/w4%3Ap1/prompt");
  expect(post.init!.body).toBe('{"text":"now run the tests"}');
  answer(new Response('{"ok":true}'));
  await waitFor(() => expect(screen.queryByText("Sending")).toBeNull());
});

it("keeps the text with Retry when sending fails", async () => {
  mockFetch({ post: () => Promise.resolve(new Response('{"error":"agent is busy"}', { status: 409 })) });
  render(<Session route={{ name: "agent", session: "neo", pane: "w4:p1" }} />);
  await screen.findByText("Done with step one.");
  const box = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(box, { target: { value: "try this" } });
  fireEvent.keyDown(box, { key: "Enter" });
  expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
  expect(screen.getByText(/agent is busy/)).toBeInTheDocument();
});

it("Shift+Enter adds a line instead of sending", async () => {
  const calls = mockFetch({});
  render(<Session route={{ name: "agent", session: "neo", pane: "w4:p1" }} />);
  await screen.findByText("Done with step one.");
  fireEvent.keyDown(screen.getByRole("textbox", { name: "Message" }), { key: "Enter", shiftKey: true });
  expect(calls.some((c) => c.init?.method === "POST")).toBe(false);
});

it("says the session ended when the agent is gone", async () => {
  mockFetch({ get: () => new Response('{"error":"agent not found"}', { status: 404 }) });
  render(<Session route={{ name: "agent", session: "neo", pane: "w4:p1" }} />);
  expect(await screen.findByText("This session has ended.")).toBeInTheDocument();
});

it("says the session ended when the pane now runs another session", async () => {
  mockFetch({});
  render(<Session route={{ name: "agent", session: "neo", pane: "w4:p1", sid: "an-older-one" }} />);
  expect(await screen.findByText("This session has ended.")).toBeInTheDocument();
  expect(screen.queryByText("Done with step one.")).toBeNull();
});

it("offers Approve and Deny only when the agent is waiting for approval", async () => {
  mockFetch({ get: () => new Response(JSON.stringify(detail({ status: "blocked" }))) });
  render(<Session route={{ name: "agent", session: "neo", pane: "w4:p1" }} />);
  expect(await screen.findByRole("button", { name: /Approve/ })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Deny/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Stop/ })).toBeNull();
});

it("does not offer to send to a run while it is working", async () => {
  class FakeSource { addEventListener() {} close() {} onopen = null; onerror = null; }
  vi.stubGlobal("EventSource", FakeSource);
  vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response('{"id":"r1","title":"A run","status":"running"}'));
  render(<Session route={{ name: "run", id: "r1" }} />);
  expect(await screen.findByRole("textbox", { name: "Message" })).toBeDisabled();
  vi.unstubAllGlobals();
});
