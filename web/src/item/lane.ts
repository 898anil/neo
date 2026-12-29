import type { Loop, LoopEvent } from "../api/types";

const STAGES: [string, string][] = [
  ["detected", "Fired"], ["rca", "Cause found"], ["rca_doc", "RCA written"], ["fix_pr", "Fix opened"],
  ["merged", "Fix merged"], ["deployed", "In production"], ["verified", "Quiet for 24h"],
];

export type Step = { stage: string; label: string; state: "done" | "now" | "todo"; note?: string; at?: number };

// An alert's path from firing to verified quiet, with the latest note for each stage it reached.
export function loopLane(loop: Loop): Step[] {
  const history = loop.history || [];
  const seen = new Set(history.map((e) => e.stage));
  const stages = STAGES.filter(([s]) => s !== "rca_doc" || seen.has("rca_doc"));
  const current = Math.max(0, stages.findIndex(([s]) => s === loop.stage));
  const closed = loop.status === "closed";
  const latest = (stage: string): LoopEvent | undefined => [...history].reverse().find((e) => e.stage === stage);
  const shown = closed ? stages.slice(0, current + 1) : stages;
  return shown.map(([stage, label], i) => {
    const e = latest(stage);
    const state = closed || i < current ? "done" : i === current ? "now" : "todo";
    const note = e?.note ? (e.regressed && i === current ? `came back: ${e.note}` : e.note) : undefined;
    return { stage, label, state, note: state === "todo" ? undefined : note, at: state === "todo" ? undefined : e?.at };
  });
}
