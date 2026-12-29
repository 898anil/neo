import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { Home as HomeData } from "../api/types";
import { useKeys } from "../app/keys";
import { rowHref } from "../app/open";
import { useUndo } from "../app/Undo";
import { useScrollMemory } from "../app/scrollMemory";
import { prefetchHref } from "../session/feeds";
import { AskRow } from "./AskRow";
import { deriveGlance, type Ask, type Line } from "./glance";
import { Rail } from "./Rail";
import "./home.css";

const GLYPH: Record<Line["glyph"], string> = { back: "↺", run: "●", wait: "◐" };
const GLYPH_LABEL: Record<Line["glyph"], string> = { back: "Came back", run: "Running", wait: "Waiting on others" };

export function Home({ home, refresh }: { home: HomeData; refresh: () => Promise<void> }) {
  const { schedule } = useUndo();
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const [sel, setSel] = useState(0);
  const view = useMemo(() => {
    const visible = { ...home, decide: home.decide.filter((r) => !closed.has(r.key)), unfinished: home.unfinished?.filter((r) => !closed.has(r.key)) };
    return deriveGlance(visible, home.now || Date.now() / 1000);
  }, [home, closed]);
  // Rows keep their places between polls: a new ask joins at the end, so a number key still
  // points at the row you were looking at.
  const order = useRef<string[]>([]);
  const pane = useRef<HTMLElement>(null);
  useScrollMemory("home", pane);
  const asks = useMemo(() => {
    const known = new Set(view.asks.map((a) => a.key));
    order.current = [...order.current.filter((k) => known.has(k)), ...view.asks.map((a) => a.key).filter((k) => !order.current.includes(k))];
    const byKey = new Map(view.asks.map((a) => [a.key, a]));
    return order.current.map((k) => byKey.get(k)!);
  }, [view.asks]);
  const current = Math.min(sel, Math.max(0, asks.length - 1));

  useEffect(() => {
    const t = window.setTimeout(() => { api("/api/home/seen", { method: "POST", json: {} }).catch(() => {}); }, 3000);
    return () => window.clearTimeout(t);
  }, []);

  const open = (a: Ask) => { location.hash = `#/item/${encodeURIComponent(a.key)}`; };
  const primary = (a: Ask) => {
    if (a.primary.kind === "open") return open(a);
    schedule(`${a.primary.label}: ${a.headline}`, async () => {
      await api("/api/home/do", { method: "POST", json: { key: a.key } });
      void refresh();
    });
  };
  const close = (a: { key: string }) => {
    setClosed((s) => new Set(s).add(a.key));
    api("/api/home/close", { method: "POST", json: { key: a.key } })
      .then(refresh)
      .catch(() => setClosed((s) => { const n = new Set(s); n.delete(a.key); return n; }));
  };

  const keys: Record<string, () => void> = {
    j: () => setSel(Math.min(current + 1, asks.length - 1)),
    k: () => setSel(Math.max(current - 1, 0)),
    ArrowDown: () => setSel(Math.min(current + 1, asks.length - 1)),
    ArrowUp: () => setSel(Math.max(current - 1, 0)),
    Enter: () => asks[current] && open(asks[current]),
  };
  asks.slice(0, 9).forEach((a, i) => { keys[String(i + 1)] = () => primary(a); });
  useKeys(keys);

  return (
    <div className="home">
      <section className="glance" aria-label="What needs you" ref={pane}>
        <h1 className="verdict">{view.verdict} <span>{view.rest}</span></h1>
        {view.since && <p className="since">{view.since}</p>}
        {asks.length > 0 && (
          <div className="asks" role="listbox" aria-label="Things that need you">
            {asks.map((a, i) => (
              <AskRow key={a.key} ask={a} n={i + 1} selected={i === current}
                onPrimary={() => primary(a)} onSecondary={() => close(a)} onOpen={() => open(a)} onSelect={() => setSel(i)} />
            ))}
          </div>
        )}
        {view.stopped.length > 0 && (
          <section className="now" aria-label="Stopped before finishing">
            <h2>Stopped before finishing</h2>
            {view.stopped.map((s) => (
              <div key={s.key} className="run stopped">
                <span className={`g ${s.failed ? "back" : "wait"}`} aria-label={s.failed ? "Failed" : "Stopped"}>{s.failed ? "×" : "◐"}</span>
                <a className="ellipsis" href={rowHref(s.key, s.href)}>{s.title}</a>
                <span className="live ellipsis">{s.line}</span>
                <span className="el num">{s.elapsed}</span>
                <button type="button" className="btn" aria-label={`Close ${s.title}`} onClick={() => close(s)}>Close</button>
              </div>
            ))}
          </section>
        )}
        {view.happening.length > 0 && (
          <section className="now" aria-label="Happening now">
            <h2>Happening now <a className="h2link" href="#/sessions/running">All running</a> <a className="h2link" href="#/sessions">All sessions</a></h2>
            {view.happening.map((l) => (
              <a key={l.key} className="run" href={rowHref(l.key, l.href)} onPointerEnter={() => void prefetchHref(rowHref(l.key, l.href))}>
                <span className={`g ${l.glyph}${l.glyph === "run" ? " pulse" : ""}`} aria-label={GLYPH_LABEL[l.glyph]}>{GLYPH[l.glyph]}</span>
                <span className="ellipsis">{l.title}</span>
                <span className="live ellipsis">{l.live}</span>
                <span className="el num">{l.elapsed}</span>
              </a>
            ))}
            {view.moreHappening > 0 && <a className="more" href="#/sessions/running">and {view.moreHappening} more</a>}
          </section>
        )}
      </section>
      <Rail g={view} />
    </div>
  );
}
