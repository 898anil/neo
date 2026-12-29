import { useEffect, useRef, useState, type RefObject } from "react";

// A browser opens six connections to a site. Previews are whole files, so they take three at most: opening another run, the live
// stream and what you click never wait for a page of pictures.
export const AT_ONCE = 3;

/** A line in which so many at a time are let through. The returned function takes a place: start is called when its turn comes, and what
 *  it returns gives the turn back, or leaves the line; call that as often as you like. */
export function makeLine(atOnce: number): (start: () => void) => () => void {
  const waiting: (() => void)[] = [];
  let busy = 0;
  const next = () => {
    while (busy < atOnce && waiting.length) {
      busy += 1;
      waiting.shift()!();
    }
  };
  return (start) => {
    let state: "waiting" | "loading" | "over" = "waiting";
    const go = () => { state = "loading"; start(); };
    waiting.push(go);
    next();
    return () => {
      if (state === "waiting") waiting.splice(waiting.indexOf(go), 1);
      else if (state === "loading") busy -= 1;
      state = "over";
      next();
    };
  };
}
export const takeTurn = makeLine(AT_ONCE);

/** go: load now, because it is in view and its turn came. done: call it when it has loaded or failed. */
export function useTurn(box: RefObject<HTMLImageElement | HTMLVideoElement | null>): { go: boolean; done: () => void } {
  const [go, setGo] = useState(false);
  const over = useRef<() => void>(() => {});
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const line = () => { over.current = takeTurn(() => setGo(true)); };
    let watch: IntersectionObserver | undefined;
    if (typeof IntersectionObserver === "undefined") line();
    else {
      watch = new IntersectionObserver((seen) => {
        if (!seen.some((s) => s.isIntersecting)) return;
        watch?.disconnect();
        line();
      }, { rootMargin: "300px", scrollMargin: "300px" } as IntersectionObserverInit); // scrollMargin: the conversation and the side panel scroll by themselves
      watch.observe(el);
    }
    return () => {
      watch?.disconnect();
      el.removeAttribute("src"); // stops the download: an element off the page would go on with it
      if (el instanceof HTMLVideoElement) el.load();
      over.current();
    };
  }, [box]);
  return { go, done: () => over.current() };
}
