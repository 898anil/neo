import { useLayoutEffect, type RefObject } from "react";

const positions = new Map<string, number>();

// Panes keep their scroll position between visits, as in a native app.
export function useScrollMemory(id: string, ref: RefObject<HTMLElement | null>): void {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.scrollTop = positions.get(id) ?? 0;
    const save = () => positions.set(id, el.scrollTop);
    el.addEventListener("scroll", save, { passive: true });
    return () => {
      save();
      el.removeEventListener("scroll", save);
    };
  }, [id, ref]);
}
