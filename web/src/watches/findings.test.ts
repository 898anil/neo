import type { Finding } from "../api/types";
import { countBySeverity, pickFindings, topFindings } from "./findings";

const f = (id: string, severity: string, last_seen: string, over: Partial<Finding> = {}): Finding =>
  ({ id, title: `T ${id}`, watch: "Sentry", watch_id: "sentry", severity, status: "new", last_seen, ...over }) as Finding;
const all = [
  f("a", "low", "2026-12-18T10:00:00Z"),
  f("b", "high", "2026-12-17T10:00:00Z"),
  f("c", "high", "2026-12-18T09:00:00Z", { watch: "Production errors", watch_id: "prod-logs", title: "usage records lost" }),
  f("d", "medium", "2026-12-18T11:00:00Z", { status: "working" }),
];

it("new findings: most severe first, then most recent", () => {
  expect(pickFindings(all, {}).map((x) => x.id)).toEqual(["c", "b", "a"]);
});
it("filters by severity, watch and text", () => {
  expect(pickFindings(all, { severity: "high" }).map((x) => x.id)).toEqual(["c", "b"]);
  expect(pickFindings(all, { watch: "prod-logs" }).map((x) => x.id)).toEqual(["c"]);
  expect(pickFindings(all, { q: "USAGE" }).map((x) => x.id)).toEqual(["c"]);
});
it("being fixed is its own list", () => {
  expect(pickFindings(all, { status: "working" }).map((x) => x.id)).toEqual(["d"]);
});
it("counts new findings by severity", () => {
  expect(countBySeverity(all)).toEqual({ high: 2, medium: 0, low: 1 });
});
it("opens with at most five, and never a low one", () => {
  expect(topFindings(all).map((x) => x.id)).toEqual(["c", "b"]);
  expect(topFindings(Array.from({ length: 9 }, (_, i) => f(`m${i}`, "medium", "2026-12-18T10:00:00Z")))).toHaveLength(5);
});
