import type { TaskRow } from "../api/types";
import { routeHref, type SessionFilter } from "../app/router";

export const FILTER_LABEL: Record<SessionFilter, string> = {
  all: "All", running: "Running", needs: "Waiting on you", waiting: "Waiting on others", done: "Done", stopped: "Stopped", failed: "Failed", closed: "Closed",
};
const SOURCE: Record<string, string> = { slack: "Slack", schedule: "Scheduled", dashboard: "Dashboard", cli: "Terminal", terminal: "Terminal", a2a: "Another neo" };

// Runs send ISO date strings, agents epoch seconds; both become epoch seconds here.
export function toEpoch(t?: number | string | null): number {
  if (typeof t === "number") return t;
  const ms = t ? Date.parse(t) : NaN;
  return Number.isFinite(ms) ? ms / 1000 : 0;
}

// A live task opens as its agent, which takes messages; one that has ended opens as its record.
export function taskHref(r: TaskRow): string {
  if (r.live && r.session && r.pane) return routeHref({ name: "agent", session: r.session, pane: r.pane, sid: r.sid || undefined });
  return r.id ? routeHref({ name: "run", id: r.id, log: true }) : "#/sessions";
}

export const taskKey = (r: TaskRow) => r.id || `${r.session}/${r.pane}`;

// Where a task lives: started from Slack, in the shop-api folder, open in a terminal.
export const taskPlace = (r: TaskRow) => [SOURCE[r.source || ""] || r.source, r.repo, r.live && r.source !== "terminal" ? "live" : ""].filter(Boolean).join(" · ");

export const inFilter = (rows: TaskRow[], filter: SessionFilter) => rows.filter((r) => (filter === "closed" ? !!r.closed : !r.closed && (filter === "all" || r.bucket === filter)));
