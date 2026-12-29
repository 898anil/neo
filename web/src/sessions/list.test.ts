import type { TaskRow } from "../api/types";
import { inFilter, taskHref, taskPlace, toEpoch } from "./list";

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
  expect(inFilter(rows, "needs").map((r) => r.id)).toEqual(["a"]);
  expect(inFilter(rows, "all")).toHaveLength(2);
});

it("reads times sent as date strings or as seconds", () => {
  expect(toEpoch("2026-12-18T16:00:00+00:00")).toBe(Date.parse("2026-12-18T16:00:00Z") / 1000);
  expect(toEpoch(12)).toBe(12);
  expect(toEpoch(null)).toBe(0);
});
