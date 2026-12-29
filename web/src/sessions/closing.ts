import { useSyncExternalStore } from "react";
import { api } from "../api/client";
import type { TaskRow } from "../api/types";
import { taskKey } from "./list";

type Item = Pick<TaskRow, "id"> & { session?: string; pane?: string; sid?: string | null; bucket?: string; working?: boolean };
type Failed = { failed: { key: string; why: string }[] };

// Tasks on their way out: off the list at once, back if you press Undo or Neo refuses. Kept outside the page, so it holds when you leave it.
let leaving: ReadonlySet<string> = new Set();
const watchers = new Set<() => void>();
const set = (next: Set<string>) => { leaving = next; watchers.forEach((w) => w()); };
export const useLeaving = () => useSyncExternalStore((w) => { watchers.add(w); return () => watchers.delete(w); }, () => leaving);
export const hide = (keys: string[]) => set(new Set([...leaving, ...keys]));
export const show = (keys: string[]) => set(new Set([...leaving].filter((k) => !keys.includes(k))));

// Opened by hand in a terminal, not by Neo: closed one at a time, never with "close all".
export const byHand = (r: TaskRow) => !r.id && !r.by_neo;
export const closable = (r: TaskRow) => !r.closed && r.bucket !== "running";
const item = (r: TaskRow): Item => ({ id: r.id, ...(r.live ? { session: r.session, pane: r.pane, sid: r.sid, bucket: r.bucket } : {}) });

export async function closeTasks(items: Item[]): Promise<void> {
  const r = await api<Failed>("/api/tasks/close", { method: "POST", json: { items } });
  if (r.failed.length) {
    show(r.failed.map((f) => f.key));
    throw new Error(items.length === 1 ? `It is still open: ${r.failed[0].why}.` : `${r.failed.length} of ${items.length} are still open: ${r.failed[0].why}.`);
  }
}

type Schedule = (label: string, run: () => Promise<unknown>, undone?: () => void) => void;
/** Hides them now and closes them once the time to undo is over. */
export function closeSoon(schedule: Schedule, rows: TaskRow[], refresh: () => Promise<unknown> = async () => {}, working = false): void {
  const keys = rows.map(taskKey);
  hide(keys);
  schedule(rows.length === 1 ? "Close 1 task" : `Close ${rows.length} tasks`, async () => {
    try {
      await closeTasks(rows.map((r) => ({ ...item(r), ...(working ? { working } : {}) })));
      await refresh(); // the list now says closed by itself
    } catch (e) {
      show(keys);
      void refresh();
      throw e;
    }
    show(keys);
  }, () => show(keys));
}

export const putBack = (r: TaskRow) => api("/api/tasks/reopen", { method: "POST", json: { items: [{ id: r.id }] } });
