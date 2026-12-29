import type { BoardEvent } from "../api/types";

// Same as event_sig in cos/server.py: Python's len() counts code points, so spread the string.
export function eventSig(e: BoardEvent): string {
  return `${e.kind || ""}|${e.title || ""}|${[...(e.body || "")].length}`;
}

const same = (a: BoardEvent, b: BoardEvent) => a.kind === b.kind && a.title === b.title && a.body === b.body && a.ts === b.ts;

// The server sends only new events when our copy lines up (events_from = how many we keep), or all of them.
// Unchanged events keep their object identity so React does not redraw them.
export function mergeEvents(have: BoardEvent[], resp: { events: BoardEvent[]; events_from?: number }): BoardEvent[] {
  const from = resp.events_from ?? 0;
  if (from > 0 && resp.events.length === 0 && from === have.length) return have;
  const kept = have.slice(0, from);
  const incoming = resp.events.map((e, i) => {
    const old = have[from + i];
    return old && same(old, e) ? old : e;
  });
  return [...kept, ...incoming];
}

export function tsMillis(ts: BoardEvent["ts"]): number | null {
  if (ts === undefined || ts === null || ts === "") return null;
  if (typeof ts === "number") return ts > 1e12 ? ts : ts * 1000;
  const n = Number(ts);
  if (!Number.isNaN(n)) return n > 1e12 ? n : n * 1000;
  const d = Date.parse(ts);
  return Number.isNaN(d) ? null : d;
}
