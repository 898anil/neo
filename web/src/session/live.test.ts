import { liveTarget } from "./live";

const live = { id: "r1", runtime: "herdr", status: "waiting", herdr_session: "neo", herdr_pane: "w6:p1", session_id: "sid-9" };

it("a live run opens as its agent, pinned to its conversation", () => {
  expect(liveTarget(live)).toBe("#/agent/neo/w6%3Ap1/sid-9");
});
it("a background run stays a run", () => {
  expect(liveTarget({ ...live, runtime: "headless" })).toBeNull();
  expect(liveTarget({ id: "r2", status: "running" })).toBeNull();
});
it("a closed live run, or one without a pane, stays a run", () => {
  expect(liveTarget({ ...live, status: "closed" })).toBeNull();
  expect(liveTarget({ ...live, herdr_pane: undefined })).toBeNull();
});

it("remembers which run sent you to an agent, for the ended page's link", async () => {
  const { rememberLive, liveRunFor } = await import("./live");
  rememberLive("#/agent/neo/w6%3Ap1/sid-9", "r1");
  expect(liveRunFor("#/agent/neo/w6%3Ap1/sid-9")).toBe("r1");
  expect(liveRunFor("#/agent/neo/w6%3Ap1/other")).toBeUndefined();
});
