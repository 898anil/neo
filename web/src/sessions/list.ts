import type { TaskPr, TaskRow } from "../api/types";
import { cleanTitle } from "../home/glance";
import { routeHref, type SessionFilter } from "../app/router";

export const FILTER_LABEL: Record<SessionFilter, string> = {
  all: "All", you: "Needs you", progress: "In progress", close: "Safe to close", closed: "Closed",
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

export const inFilter = (rows: TaskRow[], filter: SessionFilter) => rows.filter((r) => (filter === "closed" ? !!r.closed : !r.closed && (filter === "all" || groupOf(r) === filter)));

export const GROUPS = ["you", "progress", "close"] as const;
export type Group = (typeof GROUPS)[number];
export const GROUP_LABEL: Record<Group, string> = { you: "Needs you", progress: "In progress", close: "Safe to close" };
const BY_BUCKET: Record<TaskRow["bucket"], Group> = { needs: "you", failed: "you", stopped: "you", running: "progress", waiting: "progress", done: "close" };
export const groupOf = (r: TaskRow): Group => r.group || BY_BUCKET[r.bucket];

// neo's own few words for the goal when it wrote some, else the title you gave the task or its first message.
export const taskTitle = (r: TaskRow, most?: number) => cleanTitle(r.headline || r.title, most);

export type Tone = "err" | "warn" | "info" | "ok" | "quiet";
export function toneOf(r: TaskRow): Tone {
  if (r.bucket === "failed" || r.word === "CI failing") return "err";
  if (groupOf(r) === "you") return "warn";
  if (r.bucket === "running") return "info";
  return r.word === "Live" ? "ok" : "quiet";
}

export const openPr = (r: TaskRow) => r.prs?.find((p) => p.state === "OPEN");
const PR_WORD = { live: "live", none: "merged", waiting: "merged, not live yet", unknown: "merged, deploy not confirmed" };
export const prWord = (p: TaskPr) => (p.state === "MERGED" ? PR_WORD[p.deploy || "unknown"] : p.state === "CLOSED" ? "closed without merging" : p.ci === "FAILURE" || p.ci === "ERROR" ? "open, CI failing" : "open");
