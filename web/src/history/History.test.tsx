import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import { History } from "./History";
import { PastSession } from "./PastSession";

const row = (path: string, over = {}) => ({ path, engine: "claude", mtime: Date.now() / 1000 - 3600, title: `Title ${path}`, cwd: "/home/neo-anil/code/shop-api", repo: "shop-api", hits: [], ...over });
const recent = { results: [row("/p/1"), row("/p/digest", { cwd: "/tmp/neo-digest", repo: "neo-digest" })], searched: 30, total: 2605, next_before: 1797000000.5 };
const olderPage = { results: [row("/p/old", { mtime: Date.now() / 1000 - 86400 * 9 }), row("/p/1")], searched: 0, total: 0, next_before: null };
const found = { results: [row("/p/2", { hits: [{ who: "you", text: "publish to pages.acme.com", ts: 1 }] })], searched: 747, total: 2605 };
const reply = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));
let posts: [string, unknown][] = [];
beforeEach(() => {
  posts = []; location.hash = "#/history";
  vi.spyOn(globalThis, "fetch").mockImplementation((u, init) => {
    const url = String(u);
    if (init?.method === "POST") { posts.push([url, JSON.parse(String(init.body))]); return reply({ session: "neo", pane_id: "w9:p2" }); }
    if (url.startsWith("/api/sessions?q=pages")) return reply(found);
    if (url === "/api/sessions?before=1797000000.5") return reply(olderPage);
    if (url.startsWith("/api/sessions")) return reply(recent);
    if (url.startsWith("/api/session?path=")) return reply({ ...row("/p/1"), events: [{ kind: "prompt", title: "You", body: "where is the deploy", ts: 1 }, { kind: "text", title: "Claude", body: "It is in infrie.", ts: 2 }] });
    return reply({});
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); resetApiCache(); });

it("lists recent conversations, without Neo's own digest sessions", async () => {
  render(<History />);
  const list = await screen.findByRole("list", { name: "Conversations" });
  expect(within(list).getAllByRole("link")).toHaveLength(1);
  expect(within(list).getByRole("link")).toHaveAttribute("href", `#/past/${encodeURIComponent("/p/1")}`);
  fireEvent.click(screen.getByLabelText("Include Neo's own sessions"));
  expect(within(list).getAllByRole("link")).toHaveLength(2);
});

it("searches every conversation and shows where it matched", async () => {
  render(<History />);
  const box = await screen.findByRole("searchbox", { name: "Search every agent conversation" });
  fireEvent.change(box, { target: { value: "pages.acme" } });
  fireEvent.keyDown(box, { key: "Enter" });
  expect(await screen.findByText("You: publish to pages.acme.com")).toBeInTheDocument();
  expect(screen.getByText("Searched the 747 most recent of 2,605 sessions.")).toBeInTheDocument();
});

it("shows a past conversation and continues it as a live agent", async () => {
  render(<PastSession path="/p/1" />);
  expect(await screen.findByText("It is in infrie.")).toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "and is it merged?" } });
  fireEvent.keyDown(screen.getByRole("textbox"), { key: "Enter" });
  await waitFor(() => expect(location.hash).toBe("#/agent/neo/w9%3Ap2"));
  expect(posts).toEqual([["/api/session/resume", { path: "/p/1", prompt: "and is it merged?" }]]);
});

it("shows older conversations a page at a time, without repeats", async () => {
  render(<History />);
  const list = await screen.findByRole("list", { name: "Conversations" });
  fireEvent.click(await screen.findByRole("button", { name: "Show older" }));
  expect(await within(list).findByRole("link", { name: /Title \/p\/old/ })).toBeInTheDocument();
  expect(within(list).getAllByRole("link")).toHaveLength(2); // /p/1 came back on the older page too: listed once
  expect(screen.getByText("That's everything.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Show older" })).not.toBeInTheDocument();
});
