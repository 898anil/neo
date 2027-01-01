import { useEffect, useRef, useState } from "react";
import { laterTimes, whenText, type When } from "./times";

// Remind me later: the row leaves Home until the time you pick, then comes back first and neo tells you in Slack.
export function Later({ title, onPick, open, setOpen }: { title: string; onPick: (w: When) => void; open: boolean; setOpen: (o: boolean) => void }) {
  const box = useRef<HTMLSpanElement>(null);
  const [now, setNow] = useState(() => new Date());
  const close = useRef(setOpen);
  close.current = setOpen;
  useEffect(() => {
    if (!open) return;
    setNow(new Date());
    box.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus();
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) close.current(false); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);
  const onKey = (e: React.KeyboardEvent) => {
    if (!open) return;
    const items = [...(box.current?.querySelectorAll<HTMLElement>("[role=menuitem]") || [])];
    const at = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === "Escape") { setOpen(false); box.current?.querySelector("button")?.focus(); }
    else if (e.key === "ArrowDown") items[(at + 1) % items.length]?.focus();
    else if (e.key === "ArrowUp") items[(at - 1 + items.length) % items.length]?.focus();
    else { e.stopPropagation(); return; }
    e.preventDefault();
    e.stopPropagation();
  };
  return (
    <span className="later" ref={box} onKeyDown={onKey} onBlur={(e) => { if (open && e.relatedTarget && !box.current?.contains(e.relatedTarget)) setOpen(false); }}>
      <button type="button" className="btn" aria-haspopup="menu" aria-expanded={open} aria-label={`Remind me later: ${title}`} title="Remind me later (L)" onClick={() => setOpen(!open)}>Later</button>
      {open && (
        <span className="later-menu" role="menu" aria-label="Remind me">
          {laterTimes(now).map((w) => (
            <button key={w.label} type="button" role="menuitem" onClick={() => { setOpen(false); onPick(w); }}>
              {w.label} <span className="num">{whenText(w.at, now.getTime() / 1000)}</span>
            </button>
          ))}
        </span>
      )}
    </span>
  );
}
