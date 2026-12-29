import { useLayoutEffect, useRef } from "react";

export function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el || !el.tagName) return false;
  return el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName);
}

// Single-key shortcuts for a screen. Ignored while typing and when Cmd, Ctrl or Alt is held.
export function useKeys(map: Record<string, (e: KeyboardEvent) => void>, enabled = true): void {
  const ref = useRef(map);
  ref.current = map;
  // Attached with the paint, not after it: a key pressed the moment rows appear is not lost.
  useLayoutEffect(() => {
    if (!enabled) return;
    const on = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || isTyping(e.target)) return;
      // Enter and Space belong to a focused button or link: let it press itself.
      const t = e.target as HTMLElement | null;
      if ((e.key === "Enter" || e.key === " ") && t?.closest?.("button, a, [role=button]")) return;
      if (document.querySelector("[cmdk-dialog], [data-modal-open]")) return;
      const fn = ref.current[e.key] || ref.current[e.key.toLowerCase()];
      if (fn) {
        e.preventDefault();
        fn(e);
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [enabled]);
}
