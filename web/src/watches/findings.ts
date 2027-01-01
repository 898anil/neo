import type { Finding } from "../api/types";
import { toEpoch } from "../sessions/list";

export const SEVERITIES = ["high", "medium", "low"] as const;
const RANK: Record<string, number> = { high: 0, medium: 1, low: 2 };

export type FindingFilter = { status?: "new" | "working"; severity?: string; watch?: string; q?: string };

// New findings by default: most severe first, then the most recently seen.
export function pickFindings(all: Finding[], f: FindingFilter): Finding[] {
  const q = f.q?.trim().toLowerCase();
  return all
    .filter((x) => x.status === (f.status || "new"))
    .filter((x) => !f.severity || x.severity === f.severity)
    .filter((x) => !f.watch || x.watch_id === f.watch)
    .filter((x) => !q || [x.title, x.what, x.repo, x.watch].some((t) => t?.toLowerCase().includes(q)))
    .sort((a, b) => (RANK[a.severity] ?? 3) - (RANK[b.severity] ?? 3) || toEpoch(b.last_seen) - toEpoch(a.last_seen));
}

export function countBySeverity(all: Finding[]): Record<(typeof SEVERITIES)[number], number> {
  const n = { high: 0, medium: 0, low: 0 };
  for (const x of all) if (x.status === "new" && x.severity in n) n[x.severity as keyof typeof n]++;
  return n;
}

// What Watches opens with: a handful that matter. Low ones are only in the full list.
export const TOP = 5;
export const topFindings = (all: Finding[]): Finding[] => pickFindings(all, {}).filter((f) => f.severity !== "low").slice(0, TOP);

export const findingWork = (f: Finding) =>
  f.work?.session && f.work.pane_id ? `#/agent/${encodeURIComponent(f.work.session)}/${encodeURIComponent(f.work.pane_id)}`
    : f.work?.run_id ? `#/run/${encodeURIComponent(f.work.run_id)}` : null;
