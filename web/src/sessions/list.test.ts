import type { TaskRow } from "../api/types";
import { groupOf, inFilter, openPr, prWord, taskHref, taskPlace, taskTitle, toEpoch, toneOf } from "./list";

const row = (over: Partial<TaskRow>): TaskRow => ({ id: "r1", title: "T", bucket: "done", word: "Done", line: "", source: "slack", repo: "", at: 1, live: false, ...over });

it("opens a live task as its agent and an ended one as its record", () => {
  expect(taskHref(row({ live: true, session: "neo", pane: "w4:p1", sid: "s1" }))).toBe("#/agent/neo/w4%3Ap1/s1");
  expect(taskHref(row({}))).toBe("#/run/r1/log");
});

it("says where a task lives", () => {
  expect(taskPlace(row({ repo: "shop-api", live: true }))).toBe("Slack · shop-api · live");
  expect(taskPlace(row({ source: "terminal", repo: "shop-api", live: true }))).toBe("Terminal · shop-api");
  expect(taskPlace(row({ source: "schedule" }))).toBe("Scheduled");
});

it("filters by where a task stands", () => {
  const rows = [row({ id: "a", bucket: "needs" }), row({ id: "b" })];
  expect(inFilter(rows, "you").map((r) => r.id)).toEqual(["a"]);
  expect(inFilter(rows, "all")).toHaveLength(2);
});

it("reads times sent as date strings or as seconds", () => {
  expect(toEpoch("2026-12-18T16:00:00+00:00")).toBe(Date.parse("2026-12-18T16:00:00Z") / 1000);
  expect(toEpoch(12)).toBe(12);
  expect(toEpoch(null)).toBe(0);
});

it("puts a task where the server says, and by its state when it does not", () => {
  expect(groupOf(row({ group: "progress" }))).toBe("progress");
  expect((["needs", "failed", "stopped", "running", "waiting", "done"] as const).map((bucket) => groupOf(row({ bucket })))).toEqual(["you", "you", "you", "progress", "progress", "close"]);
});

it("colours what is wrong, what waits for you, what runs and what is live", () => {
  expect([row({ bucket: "failed" }), row({ group: "you", word: "CI failing" }), row({ group: "you" }), row({ bucket: "running" }), row({ word: "Live" }), row({})].map(toneOf))
    .toEqual(["err", "err", "warn", "info", "ok", "quiet"]);
});

it("names a task by neo's few words, and its pull requests by where they are", () => {
  expect(taskTitle(row({ title: "long one", headline: "Ship the export" }))).toBe("Ship the export");
  const pr = { url: "https://x.invalid/1", number: 1, repo: "shop" };
  expect(prWord({ ...pr, state: "MERGED", deploy: "waiting" })).toBe("merged, not live yet");
  expect(prWord({ ...pr, state: "MERGED" })).toBe("merged, deploy not confirmed");
  expect(prWord({ ...pr, state: "OPEN", ci: "FAILURE" })).toBe("open, CI failing");
  expect(openPr(row({ prs: [{ ...pr, state: "MERGED" }, { ...pr, number: 2, state: "OPEN" }] }))?.number).toBe(2);
});
