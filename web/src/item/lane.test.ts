import type { Loop } from "../api/types";
import { loopLane } from "./lane";

const h = (stage: string, at: number, note = "", regressed = false) => ({ stage, at, note, regressed });

it("marks stages done up to the current one, then todo", () => {
  const loop: Loop = { stage: "merged", history: [h("detected", 1, "fired"), h("rca", 2, "cause"), h("fix_pr", 3, "PR #1"), h("merged", 4)] };
  const lane = loopLane(loop);
  expect(lane.map((s) => [s.label, s.state])).toEqual([
    ["Fired", "done"], ["Cause found", "done"], ["Fix opened", "done"], ["Fix merged", "now"],
    ["In production", "todo"], ["Quiet for 24h", "todo"],
  ]);
  expect(lane[0]).toMatchObject({ note: "fired", at: 1 });
});

it("shows the RCA write-up only when it happened", () => {
  const lane = loopLane({ stage: "fix_pr", history: [h("detected", 1), h("rca", 2), h("rca_doc", 3, "doc"), h("fix_pr", 4)] });
  expect(lane.map((s) => s.label)).toContain("RCA written");
});

it("marks where a regressed loop fell back to", () => {
  const loop: Loop = { stage: "rca", regressed: true, history: [h("detected", 1), h("rca", 2), h("fix_pr", 3), h("merged", 4), h("deployed", 5), h("rca", 6, "Fired again", true)] };
  const lane = loopLane(loop);
  const now = lane.find((s) => s.state === "now")!;
  expect(now).toMatchObject({ label: "Cause found", note: "came back: Fired again", at: 6 });
  expect(lane.find((s) => s.label === "In production")!.state).toBe("todo");
});

it("treats a closed loop as finished at its stage", () => {
  const lane = loopLane({ stage: "rca", status: "closed", history: [h("detected", 1), h("rca", 2, "nobody needs to act")] });
  expect(lane.map((s) => s.state)).toEqual(["done", "done"]);
  expect(lane).toHaveLength(2);
});
