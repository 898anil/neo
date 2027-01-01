import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";

// A picture, video or page (HTML the agent made to explain something) of a run (cos/media.py). refs: how the conversation names it.
export type MediaItem = { key: string; name: string; type: "image" | "video" | "page"; size: number | null; mtime: number | null; refs: string[] };
export type Media = { runId?: string; items: MediaItem[]; open: (key: string) => void };

export const MediaContext = createContext<Media>({ items: [], open: () => {} });
export const useMedia = () => useContext(MediaContext);
export const mediaUrl = (runId: string, key: string) => `/api/runs/${encodeURIComponent(runId)}/media/${encodeURIComponent(key)}`;

export const pageTitle = (name: string) => name.replace(/\.neo\.html$/, "").replace(/-/g, " ");

const EVERY_MS = 6000;

// What the run has to show, asked for again (at most every few seconds) as the conversation grows.
export function useRunMedia(runId: string | undefined, stamp: number): MediaItem[] {
  const [items, setItems] = useState<MediaItem[]>([]);
  const asked = useRef(0);
  const current = useRef(runId);
  current.current = runId;
  useEffect(() => { asked.current = 0; setItems([]); }, [runId]);
  useEffect(() => {
    if (!runId) return;
    const ask = () => {
      asked.current = Date.now();
      api<{ media: MediaItem[] }>(`/api/runs/${encodeURIComponent(runId)}/media`)
        // An answer still counts when the conversation grew meanwhile, just not when another run is open now.
        .then((d) => { if (current.current === runId && Array.isArray(d?.media)) setItems((was) => (JSON.stringify(was) === JSON.stringify(d.media) ? was : d.media)); })
        .catch(() => {}); // the conversation reads without them
    };
    const wait = Math.max(0, asked.current + EVERY_MS - Date.now());
    // Again once things are quiet: a file is often named just before it is written.
    const timers = [window.setTimeout(ask, wait), window.setTimeout(ask, wait + EVERY_MS * 2)];
    return () => timers.forEach((t) => window.clearTimeout(t));
  }, [runId, stamp]);
  return items;
}

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const mentions = (text: string, ref: string) => text.includes(ref) && new RegExp(`(?<![\\w.-])${escape(ref)}(?![\\w-]|\\.\\w)`).test(text);

/** The items a text names, by path or by file name. A name two files share says nothing about which. */
export function mentioned(items: MediaItem[], text: string): MediaItem[] {
  if (!text || !items.length) return [];
  const shared = new Set(items.map((i) => i.name).filter((n, at, all) => all.indexOf(n) !== at));
  return items.filter((i) => i.refs.some((r) => (r !== i.name || !shared.has(r)) && mentions(text, r)) || (!shared.has(i.name) && mentions(text, i.name)));
}

export function useMentioned(text: string): MediaItem[] {
  const { items } = useMedia();
  return useMemo(() => mentioned(items, text), [items, text]);
}

export function fileSize(bytes: number | null): string {
  if (!bytes) return "";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(bytes < 10 * 1024 * 1024 ? 1 : 0)} MB`;
}
