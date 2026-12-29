import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import type { AgentDetail, BoardEvent } from "../api/types";
import { eventSig, mergeEvents } from "./events";

// older: earlier events exist before what is loaded (a long run opens on its tail). prepended: how many
// events were added in front, so drawn blocks keep their keys when that happens.
export type Older = { has: boolean; loading: boolean; load: () => Promise<void> };
export type Feed<M> = {
  meta?: M; events: BoardEvent[]; gone: boolean; error?: string; refresh: () => void; older?: Older; prepended?: number;
};
export const TAIL = 150;
export type RunMeta = { id: string; title?: string; prompt?: string; status?: string; cost_usd?: number; repo?: string; slack_url?: string; cwd?: string; mode?: string;
  runtime?: string; herdr_session?: string; herdr_pane?: string; session_id?: string | null;
  can_reply?: boolean; continued_by?: string | null; conclusion?: { state?: string } | null };

// Sessions you opened stay in memory, so going back to one paints at once and only new events
// are fetched. Bounded: the least recently opened are dropped.
type Cached = { meta?: unknown; events: BoardEvent[]; count: number; start?: number | null; prepended?: number };
const CACHE_SIZE = 24;
const cache = new Map<string, Cached>();
function remember(key: string, value: Cached) {
  cache.delete(key);
  cache.set(key, value);
  while (cache.size > CACHE_SIZE) cache.delete(cache.keys().next().value!);
}
export function resetFeedCache(): void {
  cache.clear();
}

const nextFrame = (fn: () => void) =>
  typeof requestAnimationFrame === "function" ? requestAnimationFrame(fn) : window.setTimeout(fn, 16);

// A live agent: ask only for what is new (?n=&sig=), quickly while it works or a message is on its way.
export function useAgentFeed(session: string, pane: string, fast: boolean): Feed<AgentDetail> {
  const key = `agent:${session}/${pane}`;
  const start = cache.get(key);
  const [meta, setMeta] = useState<AgentDetail | undefined>(start?.meta as AgentDetail | undefined);
  const [events, setEvents] = useState<BoardEvent[]>(start?.events || []);
  const [gone, setGone] = useState(false);
  const [error, setError] = useState<string>();
  const fastRef = useRef(fast);
  fastRef.current = fast;
  const kick = useRef<() => void>(() => {});

  useEffect(() => {
    let stopped = false;
    let timer: number | undefined;
    let have = cache.get(key)?.events || [];
    let lastMeta = cache.get(key)?.meta as AgentDetail | undefined;
    setEvents(have);
    setMeta(lastMeta);
    setGone(false);
    const base = `/api/agents/${encodeURIComponent(session)}/${encodeURIComponent(pane)}`;
    let inFlight = false;
    let again = false;
    const tick = async () => {
      if (inFlight) {
        again = true;
        return;
      }
      inFlight = true;
      window.clearTimeout(timer);
      const last = have[have.length - 1];
      const q = have.length ? `?n=${have.length}&sig=${encodeURIComponent(eventSig(last))}` : "";
      let working = false;
      try {
        const d = await api<AgentDetail>(base + q);
        if (stopped) return;
        const next = mergeEvents(have, d);
        if (next !== have) setEvents(next);
        have = next;
        lastMeta = { ...d, events: [] };
        setMeta(lastMeta);
        remember(key, { meta: lastMeta, events: have, count: have.length });
        setError(undefined);
        working = d.status === "working";
      } catch (e) {
        if (stopped) return;
        if (e instanceof ApiError && e.status === 404) {
          setGone(true);
          cache.delete(key);
          inFlight = false;
          return;
        }
        setError(e instanceof Error ? e.message : String(e));
      }
      inFlight = false;
      if (stopped) return;
      if (again) {
        again = false;
        tick();
        return;
      }
      const every = document.hidden ? 60000 : working || fastRef.current ? 1000 : 5000;
      timer = window.setTimeout(tick, every);
    };
    kick.current = () => { tick(); };
    tick();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [key, session, pane]);

  const refresh = useCallback(() => kick.current(), []);
  return { meta, events, gone, error, refresh };
}

// A background run: its timeline streams over Server-Sent Events. Events that arrive together are
// drawn together, once per frame; after a drop, or on reopening, the stream resumes from what we have.
export function useRunFeed(id: string): Feed<RunMeta> {
  const key = `run:${id}`;
  const start = cache.get(key);
  const [meta, setMeta] = useState<RunMeta | undefined>(start?.meta as RunMeta | undefined);
  const [events, setEvents] = useState<BoardEvent[]>(start?.events || []);
  const [gone, setGone] = useState(false);
  const [error, setError] = useState<string>();
  const [windowStart, setStart] = useState<number | null>(start0(key));
  const [prepended, setPrepended] = useState(cache.get(key)?.prepended || 0);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const pos = useRef({ start: start0(key), busy: false });
  const list = useRef<BoardEvent[]>([]); // the loaded events, shared by the stream and by load()

  useEffect(() => {
    let stopped = false;
    let source: EventSource | undefined;
    let retry: number | undefined;
    const held = cache.get(key);
    list.current = held?.events || [];
    let count = held?.count || 0; // the server numbers every line, hidden ones included
    pos.current.start = held?.start ?? null; // the line the loaded events begin on; null until the server says
    setStart(pos.current.start);
    setPrepended(held?.prepended || 0);
    const save = () => remember(key, { meta: lastMeta, events: list.current, count, start: pos.current.start, prepended: cache.get(key)?.prepended || 0 });
    let lastMeta = held?.meta as RunMeta | undefined;
    let buffer: BoardEvent[] = [];
    let scheduled = false;
    setEvents(list.current);
    setMeta(lastMeta);
    setGone(false);
    const flush = () => {
      scheduled = false;
      if (stopped || !buffer.length) return;
      list.current = [...list.current, ...buffer];
      buffer = [];
      setEvents(list.current);
      save();
    };
    const final = () => ["done", "failed", "cancelled", "error"].includes(lastMeta?.status || "");
    api<RunMeta>(`/api/runs/${encodeURIComponent(id)}`)
      .then((m) => {
        if (stopped) return;
        lastMeta = m;
        setMeta(m);
        save();
      })
      .catch((e) => {
        if (stopped) return;
        if (e instanceof ApiError && e.status === 404) {
          setGone(true);
          source?.close();
        } else setError(String(e.message));
      });
    const open = () => {
      if (stopped || typeof EventSource === "undefined") return;
      // First open: only the last events, so a long run paints at once. After that: resume where we are.
      const fresh = count === 0 && pos.current.start === null;
      source = new EventSource(`/api/runs/${encodeURIComponent(id)}/stream?${fresh ? `tail=${TAIL}` : `from=${count}`}&lean=1`);
      source.addEventListener("window", (m) => {
        try {
          const from = Number(JSON.parse((m as MessageEvent).data).from) || 0;
          count = from;
          pos.current.start = from;
          setStart(from);
          save();
        } catch {
          /* without a window the stream starts at the beginning */
        }
      });
      source.addEventListener("timeline", (m) => {
        count += 1;
        try {
          const e = JSON.parse((m as MessageEvent).data) as BoardEvent;
          if (e.kind !== "debug") buffer.push(e);
        } catch {
          /* a line we cannot read still counts toward the position */
        }
        if (!scheduled) {
          scheduled = true;
          nextFrame(flush);
        }
      });
      source.addEventListener("meta", (m) => {
        try {
          lastMeta = JSON.parse((m as MessageEvent).data);
          setMeta(lastMeta);
          save();
        } catch {
          /* keep the last meta */
        }
      });
      source.onopen = () => setError(undefined);
      source.onerror = () => {
        source?.close();
        if (stopped) return;
        setError("Reconnecting");
        retry = window.setTimeout(open, final() ? 10000 : 2000);
      };
    };
    open();
    return () => {
      stopped = true;
      if (buffer.length) {
        list.current = [...list.current, ...buffer]; // counted already, so keep them for the next visit
        buffer = [];
      }
      save();
      source?.close();
      window.clearTimeout(retry);
    };
  }, [key, id]);

  // Earlier events, a page at a time, put in front of what is loaded.
  const load = useCallback(async () => {
    const from = pos.current.start;
    if (!from || pos.current.busy) return;
    pos.current.busy = true;
    setLoadingOlder(true);
    try {
      const page = await api<{ from: number; events: BoardEvent[] }>(`/api/runs/${encodeURIComponent(id)}/events?before=${from}&n=${TAIL}`);
      const held = cache.get(key);
      const all = [...page.events, ...list.current];
      list.current = all;
      const added = (held?.prepended || 0) + page.events.length;
      pos.current.start = page.from;
      remember(key, { ...(held || { count: 0 }), events: list.current, start: page.from, prepended: added });
      setEvents(list.current);
      setStart(page.from);
      setPrepended(added);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      pos.current.busy = false;
      setLoadingOlder(false);
    }
  }, [id, key]);

  return { meta, events, gone, error, refresh: () => {}, older: { has: !!windowStart, loading: loadingOlder, load }, prepended };
}

const start0 = (key: string) => cache.get(key)?.start ?? null;

// Hovering a link to a live agent loads it in the background, so the click opens instantly.
// Runs are not warmed: opening a stream for every hover would cost more than it saves.
export async function prefetchHref(href: string): Promise<void> {
  const m = /^#\/agent\/([^/]+)\/([^/]+)/.exec(href);
  if (!m) return;
  const session = decodeURIComponent(m[1]);
  const pane = decodeURIComponent(m[2]);
  const key = `agent:${session}/${pane}`;
  if (cache.has(key)) return;
  try {
    const d = await api<AgentDetail>(`/api/agents/${m[1]}/${m[2]}`);
    if (!cache.has(key)) remember(key, { meta: { ...d, events: [] }, events: mergeEvents([], d), count: d.events.length });
  } catch {
    /* the click will load it normally */
  }
}
