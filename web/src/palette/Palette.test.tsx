import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { Home } from "../api/types";
import { Palette } from "./Palette";

const home = { now: 1, since: null, counts: {}, in_flight: [], others: [], moved: [], regressed: [],
  decide: [{ key: "run:a", kind: "run", title: "Let v2.724.1 ship", href: "#/run/a", at: 1 }] } as unknown as Home;

beforeEach(() => {
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    if (String(input).endsWith("/api/ask") && init?.method === "POST") return Promise.resolve(new Response('{"id":"20261218-1-ask"}', { status: 201 }));
    return Promise.resolve(new Response('{"agents":[{"session":"neo","pane_id":"w5:p1","session_id":"s2","title":"Nightly agents dashboard","status":"working"}],"runs":[]}'));
  });
  location.hash = "";
});
afterEach(() => vi.restoreAllMocks());

const open = () => fireEvent.keyDown(window, { key: "k", metaKey: true });

it("opens with Cmd+K and closes with Escape", async () => {
  render(<Palette home={home} />);
  expect(screen.queryByRole("dialog")).toBeNull();
  open();
  expect(await screen.findByRole("dialog")).toBeInTheDocument();
  fireEvent.keyDown(screen.getByRole("combobox"), { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

it("finds a session by its title and opens it", async () => {
  render(<Palette home={home} />);
  open();
  const input = await screen.findByRole("combobox");
  fireEvent.change(input, { target: { value: "nightly agents" } });
  await screen.findByText("Nightly agents dashboard");
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(location.hash).toBe("#/agent/neo/w5%3Ap1/s2"));
});

it("asks Neo and opens the answer's run", async () => {
  render(<Palette home={home} />);
  open();
  const input = await screen.findByRole("combobox");
  fireEvent.change(input, { target: { value: "where is the ATC doc" } });
  fireEvent.click(await screen.findByText("Ask Neo: where is the ATC doc"));
  await waitFor(() => expect(location.hash).toBe("#/run/20261218-1-ask"));
  const post = vi.mocked(fetch).mock.calls.find(([u, i]) => String(u).endsWith("/api/ask") && i?.method === "POST")!;
  expect(post[1]!.body).toBe('{"question":"where is the ATC doc"}');
});

it("still offers Ask Neo when the search also matches a session", async () => {
  render(<Palette home={home} />);
  open();
  const input = await screen.findByRole("combobox");
  fireEvent.change(input, { target: { value: "nightly agents" } });
  await screen.findByText("Nightly agents dashboard");
  expect(screen.getByText("Ask Neo: nightly agents")).toBeInTheDocument();
});

it("asks only once when Enter is pressed twice", async () => {
  vi.mocked(fetch).mockImplementation((input, init) => {
    if (String(input).endsWith("/api/ask") && init?.method === "POST") return new Promise(() => {});
    return Promise.resolve(new Response('{"agents":[],"runs":[]}'));
  });
  render(<Palette home={home} />);
  open();
  const input = await screen.findByRole("combobox");
  fireEvent.change(input, { target: { value: "zzqq question" } });
  await screen.findByText("Ask Neo: zzqq question");
  fireEvent.click(screen.getByText("Ask Neo: zzqq question"));
  fireEvent.click(await screen.findByText("Asking…"));
  const asks = vi.mocked(fetch).mock.calls.filter(([u, i]) => String(u).endsWith("/api/ask") && i?.method === "POST");
  expect(asks).toHaveLength(1);
});

it("finds an older task by its words, not only its title", async () => {
  vi.mocked(fetch).mockImplementation((input) => Promise.resolve(new Response(String(input).startsWith("/api/tasks")
    ? '{"rows":[{"id":"r9","title":"Quarterly numbers","bucket":"done","word":"Done","line":"","at":1,"live":false}],"total":1}' : '{"agents":[],"runs":[]}')));
  render(<Palette home={home} />);
  open();
  fireEvent.change(await screen.findByRole("combobox"), { target: { value: "warehouse revenue" } });
  fireEvent.click(await screen.findByText("Quarterly numbers"));
  await waitFor(() => expect(location.hash).toBe("#/run/r9/log"));
});
