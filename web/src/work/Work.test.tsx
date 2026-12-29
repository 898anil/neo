import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import type { PullRequest } from "../api/types";
import { orderPrs, Work } from "./Work";

const pr = (n: number, over: Partial<PullRequest> = {}): PullRequest => ({
  number: n, repo: "acme/shop-api", repo_name: "shop-api", title: `PR ${n}`, url: `https://github.com/x/${n}`,
  ci: "SUCCESS", review: "REVIEW_REQUIRED", draft: false, size: 10, updated_at: "2026-12-18T18:42:35Z", ...over,
});
const work = { mine: [pr(1), pr(2, { ci: "FAILURE" }), pr(3, { review: "APPROVED" }), pr(4, { draft: true, review: "APPROVED" })] };
const reply = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));
let posts: [string, unknown][] = [];
beforeEach(() => {
  posts = []; location.hash = "#/prs";
  vi.spyOn(globalThis, "fetch").mockImplementation((u, init) => {
    const url = String(u);
    if (init?.method === "POST") {
      posts.push([url, JSON.parse(String(init.body))]);
      if (url.endsWith("/fix")) return reply({ session: "neo", pane_id: "w7:p1" });
      if (url.endsWith("/review")) return reply({ run_id: "r-77" });
      return reply({ ok: true });
    }
    return reply(work);
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); resetApiCache(); });

it("puts failing CI first, then ready to merge", () => {
  expect(orderPrs(work.mine).map((p) => p.number)).toEqual([2, 3, 1, 4]);
});

it("sums up what needs you", async () => {
  render(<Work engine="claude" mayMerge />);
  expect(await screen.findByText("1 failing CI, 1 ready to merge.")).toBeInTheDocument();
});

it("Fix CI starts an agent on the failing PR and opens it", async () => {
  render(<Work engine="codex" mayMerge />);
  fireEvent.click(await screen.findByRole("button", { name: /PR 2/ }));
  fireEvent.click(screen.getByRole("button", { name: "Fix CI with Codex" }));
  await waitFor(() => expect(location.hash).toBe("#/agent/neo/w7%3Ap1"));
  expect(posts).toEqual([["/api/work/fix", { repo: "acme/shop-api", number: 2 }]]);
});

it("Merge asks twice and only on an approved, green, non-draft PR", async () => {
  render(<Work engine="claude" mayMerge />);
  fireEvent.click(await screen.findByRole("button", { name: /PR 3/ }));
  const panel = screen.getByRole("region", { name: "PR 3" });
  fireEvent.click(within(panel).getByRole("button", { name: "Merge" }));
  expect(posts).toEqual([]);
  fireEvent.click(within(panel).getByRole("button", { name: "Click again to squash-merge" }));
  await waitFor(() => expect(posts).toEqual([["/api/work/merge", { repo: "acme/shop-api", number: 3 }]]));
  fireEvent.click(screen.getByRole("button", { name: /PR 4/ }));
  expect(within(screen.getByRole("region", { name: "PR 4" })).queryByRole("button", { name: "Merge" })).toBeNull();
});

it("teammates without full access cannot merge", async () => {
  render(<Work engine="claude" mayMerge={false} />);
  fireEvent.click(await screen.findByRole("button", { name: /PR 3/ }));
  expect(screen.queryByRole("button", { name: "Merge" })).toBeNull();
});

it("Review starts a run and opens it", async () => {
  render(<Work engine="claude" mayMerge />);
  fireEvent.click(await screen.findByRole("button", { name: /PR 1/ }));
  fireEvent.click(screen.getByRole("button", { name: "Review with Claude" }));
  await waitFor(() => expect(location.hash).toBe("#/run/r-77"));
});

it("says when GitHub could not be read", async () => {
  vi.mocked(fetch).mockImplementation(() => reply({ mine: [], error: "gh: rate limited" }));
  render(<Work engine="claude" mayMerge />);
  expect(await screen.findByText(/Couldn't refresh from GitHub: gh: rate limited/)).toBeInTheDocument();
  expect(screen.getByText("You have no open pull requests.")).toBeInTheDocument();
});
