import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, peek } from "./client";

export type Poll<T> = { data?: T; error?: ApiError; connected: boolean; refresh: () => Promise<void> };

// Polls a GET path while the tab is visible; hidden tabs poll rarely. Errors keep the last data.
// One request at a time: a refresh asked for mid-request runs once, right after it.
export function usePoll<T>(path: string | null, everyMs: number, hiddenEveryMs = 60000): Poll<T> {
  const [data, setData] = useState<T | undefined>(() => peek<T>(path));
  const [error, setError] = useState<ApiError>();
  const every = useRef({ everyMs, hiddenEveryMs });
  every.current = { everyMs, hiddenEveryMs };
  const run = useRef<() => Promise<void>>(async () => {});

  useEffect(() => {
    if (!path) return;
    setData(peek<T>(path)); // what this page showed last time, until the new answer is in
    let stopped = false;
    let timer: number | undefined;
    let inFlight: Promise<void> | null = null;
    let again = false;
    const tick = (): Promise<void> => {
      if (inFlight) {
        again = true;
        return inFlight;
      }
      window.clearTimeout(timer);
      inFlight = (async () => {
        try {
          const body = await api<T>(path);
          if (!stopped) {
            setData(body);
            setError(undefined);
          }
        } catch (e) {
          if (!stopped) setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
        }
        inFlight = null;
        if (stopped) return;
        if (again) {
          again = false;
          void tick();
          return;
        }
        const { everyMs: fast, hiddenEveryMs: slow } = every.current;
        timer = window.setTimeout(tick, document.hidden ? slow : fast);
      })();
      return inFlight;
    };
    run.current = tick;
    const wake = () => { if (!document.hidden) void tick(); };
    void tick();
    document.addEventListener("visibilitychange", wake);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", wake);
    };
  }, [path]);

  const refresh = useCallback(() => run.current(), []);
  return { data, error, connected: !error, refresh };
}
