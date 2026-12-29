import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import type { HomeRow } from "../api/types";
import { ItemActions } from "./Actions";

const reply = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));
const urls = () => vi.mocked(fetch).mock.calls.map(([u, i]) => `${(i as RequestInit)?.method || "GET"} ${String(u)}`);
const body = (n = -1) => JSON.parse(String((vi.mocked(fetch).mock.calls.at(n)![1] as RequestInit).body));
beforeEach(() => { location.hash = "#/"; vi.spyOn(globalThis, "fetch").mockImplementation(() => reply({ ok: true })); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); resetApiCache(); });

const loop: HomeRow = { key: "loop:a", kind: "loop", title: "RuntimeError in shop-api", href: "", at: 0, loop: { id: "a" }, loop_ids: ["a", "b"] };
const mention: HomeRow = {
  key: "mention:m1", kind: "mention", title: "Priya asked in #eng", href: "", at: 0,
  mention: { id: "m1", draft_reply: "Looking now.", neo_task: "Check the failing deploy" },
};

it("closes every alert a merged row carries, then refreshes", async () => {
  const refresh = vi.fn(() => Promise.resolve());
  render(<ItemActions row={loop} refresh={refresh} />);
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  await waitFor(() => expect(refresh).toHaveBeenCalled());
  expect(urls()).toEqual(["POST /api/loops/a/close", "POST /api/loops/b/close"]);
});

it("mutes an alert", async () => {
  render(<ItemActions row={loop} refresh={() => Promise.resolve()} />);
  fireEvent.click(screen.getByRole("button", { name: "Mute" }));
  await waitFor(() => expect(urls()).toContain("POST /api/loops/b/mute"));
});

it("sends your edited reply to a mention as you", async () => {
  render(<ItemActions row={mention} refresh={() => Promise.resolve()} />);
  const box = screen.getByLabelText("Reply as you");
  expect(box).toHaveValue("Looking now.");
  fireEvent.change(box, { target: { value: "On it, give me 10 minutes." } });
  fireEvent.click(screen.getByRole("button", { name: "Send as you" }));
  await waitFor(() => expect(urls()).toContain("POST /api/mentions/m1/send"));
  expect(body()).toEqual({ text: "On it, give me 10 minutes." });
});

it("hands a mention to Neo and opens the run", async () => {
  vi.mocked(fetch).mockImplementation(() => reply({ id: "20261219-1" }));
  render(<ItemActions row={mention} refresh={() => Promise.resolve()} />);
  fireEvent.click(screen.getByRole("button", { name: "Let Neo do it" }));
  await waitFor(() => expect(location.hash).toBe("#/run/20261219-1"));
});

it("says why a mention could not be handed over", async () => {
  vi.mocked(fetch).mockImplementation(() => reply({ error: "mention already answered" }, 409));
  render(<ItemActions row={mention} refresh={() => Promise.resolve()} />);
  fireEvent.click(screen.getByRole("button", { name: "Let Neo do it" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("mention already answered");
});

it("shows nothing for agents and runs", () => {
  const { container } = render(<ItemActions row={{ ...loop, kind: "agent" }} refresh={() => Promise.resolve()} />);
  expect(container).toBeEmptyDOMElement();
});
