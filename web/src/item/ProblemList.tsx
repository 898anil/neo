import { useRef } from "react";
import type { Home, HomeRow } from "../api/types";
import { useScrollMemory } from "../app/scrollMemory";
import { cleanTitle, elapsed } from "../home/glance";

export function listRows(home: Home): { row: HomeRow; glyph: string; tone: string }[] {
  return [
    ...home.decide.map((row) => ({ row, glyph: "●", tone: row.loop?.stalled ? "wait" : row.card?.result === "failed" ? "err" : "warn" })),
    ...home.regressed.map((row) => ({ row, glyph: "↺", tone: "err" })),
    ...home.others.map((row) => ({ row, glyph: "◐", tone: "wait" })),
  ];
}

export function ProblemList({ home, current }: { home: Home; current: string }) {
  const rows = listRows(home);
  const pane = useRef<HTMLElement>(null);
  useScrollMemory("list", pane);
  return (
    <nav className="plist" aria-label="Your list" ref={pane}>
      <div className="plist-h"><span>Your list</span><span className="num">{rows.length}</span></div>
      {rows.map(({ row, glyph, tone }) => (
        <a key={row.key} href={`#/item/${encodeURIComponent(row.key)}`} className={`pi${row.key === current ? " on" : ""}`} aria-current={row.key === current ? "page" : undefined}>
          <span className={`g m ${tone}`}>{glyph}</span>
          <span className="t ellipsis">{cleanTitle(row.title)}</span>
          <span className="age m">{elapsed(Math.max(0, home.now - row.at))}</span>
          <span className="w ellipsis">{row.repo || row.stage_label || row.kind}</span>
        </a>
      ))}
    </nav>
  );
}
