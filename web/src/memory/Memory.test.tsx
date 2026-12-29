import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import { Memory } from "./Memory";

const mem = (review: unknown = null) => ({
  dir: "/home/neo/.neo/memory",
  files: [
    { name: "me.md", entries: [{ text: "Prefers short answers" }, { text: "Works in IST" }] },
    { name: "repos/shop-infra.md", entries: [{ text: "Deploys go through deploy-component" }] },
    { name: "lessons.md", entries: [] },
  ],
  review,
});
const review = { id: "rv1", date: "2026-12-18", stepped: 3, runs: 40, buckets: { approvals: 2 }, failed: 1, blocks: 0, posted: true,
  proposals: [
    { n: 1, kind: "rule", text: "Never restart neo during a deploy", why: "You stopped it twice", applied: false },
    { n: 2, kind: "owner_action", text: "Rotate the bot token", applied: false },
    { n: 3, kind: "lesson", text: "Check CI before merging", applied: true },
  ] };
const reply = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));
let posts: unknown[] = [];
beforeEach(() => {
  posts = [];
  vi.spyOn(globalThis, "fetch").mockImplementation((_u, init) => {
    if (init?.method === "POST") {
      posts.push(JSON.parse(String(init.body)));
      return reply({ results: [{ n: 1, message: "Added the rule" }], review: { ...review, proposals: review.proposals.map((p) => (p.n === 1 ? { ...p, applied: true } : p)) } });
    }
    return reply(mem(review));
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); resetApiCache(); });

it("groups what Neo remembers by file, newest first", async () => {
  render(<Memory />);
  const mine = await screen.findByRole("region", { name: "What you told me" });
  expect(within(mine).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Works in IST", "Prefers short answers"]);
  expect(screen.getByRole("region", { name: "Shared notes: shop-infra" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Shared lessons from mistakes" })).toBeNull();
});

it("filters memory", async () => {
  render(<Memory />);
  fireEvent.change(await screen.findByRole("searchbox", { name: "Filter memory" }), { target: { value: "deploy" } });
  expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Deploys go through deploy-component"]);
});

it("applies a proposal from the nightly review", async () => {
  render(<Memory />);
  const rv = await screen.findByRole("region", { name: "Autonomy review, 2026-12-18" });
  expect(within(rv).getByText("Only you can do this one")).toBeInTheDocument();
  fireEvent.click(within(rv).getByRole("button", { name: "Apply" }));
  await waitFor(() => expect(posts).toEqual([{ review: "rv1", which: [1] }]));
  expect(await screen.findByText("Added the rule")).toBeInTheDocument();
  expect(within(rv).queryByRole("button", { name: "Apply" })).toBeNull();
});
