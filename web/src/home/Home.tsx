import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { Home as HomeData } from "../api/types";
import { useKeys } from "../app/keys";
import { rowHref } from "../app/open";
import { useUndo } from "../app/Undo";
import { useScrollMemory } from "../app/scrollMemory";
import { prefetchHref } from "../session/feeds";
import { AskRow } from "./AskRow";
import { deriveGlance, type Ask, type Line, type Put } from "./glance";
import { Later } from "./Later";
import { whenText, type When } from "./times";
import { Rail } from "./Rail";
import { closeSoon, useLeaving } from "../sessions/closing";
import { taskHref, taskKey } from "../sessions/list";
import "./home.css";

const GLYPH: Record<Line["glyph"], string> = { back: "↺", run: "●", wait: "◐" };
const GLYPH_LABEL: Record<Line["glyph"], string> = { back: "Came back", run: "Running", wait: "Waiting on others" };

export function Home({ home, refresh }: { home: HomeData; refresh: () => Promise<void> }) {
  const { schedule } = useUndo();
  const leaving = useLeaving();
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const [sel, setSel] = useState(0);
  const view = useMemo(() => {
    const visible = { ...home, decide: home.decide.filter((r) => !closed.has(r.key)), unfinished: home.unfinished?.filter((r) => !closed.has(r.key)), reviews: home.reviews?.filter((r) => !closed.has(r.key) && !(r.task && leaving.has(taskKey(r.task)))) };
    return deriveGlance(visible, home.now || Date.now() / 1000);
  }, [home, closed, leaving]);
  // Rows keep their places between polls: a new ask joins at the end, so a number key still
  // points at the row you were looking at.
  const order = useRef<string[]>([]);
  const pane = useRef<HTMLElement>(null);
  useScrollMemory("home", pane);
  const asks = useMemo(() => {
    const known = new Set(view.asks.map((a) => a.key));
    const fresh = view.asks.filter((a) => !order.current.includes(a.key));
    order.current = [...fresh.filter((a) => a.reminded).map((a) => a.key), ...order.current.filter((k) => known.has(k)), ...fresh.filter((a) => !a.reminded).map((a) => a.key)]; // its time has come: it goes first
    const byKey = new Map(view.asks.map((a) => [a.key, a]));
    return order.current.map((k) => byKey.get(k)!);
  }, [view.asks]);
  const current = Math.min(sel, Math.max(0, asks.length - 1));

  useEffect(() => {
    const t = window.setTimeout(() => { api("/api/home/seen", { method: "POST", json: {} }).catch(() => {}); }, 3000);
    return () => window.clearTimeout(t);
  }, []);

  const open = (a: Ask) => { location.hash = a.task ? taskHref(a.task) : `#/item/${encodeURIComponent(a.key)}`; };
  const primary = (a: Ask) => {
    if (a.primary.kind === "open") return open(a);
    if (a.primary.kind === "pr") return void window.open(a.pr, "_blank", "noreferrer");
    schedule(`${a.primary.label}: ${a.headline}`, async () => {
      await api("/api/home/do", { method: "POST", json: { key: a.key } });
      void refresh();
    });
  };
  const hide = (key: string) => setClosed((s) => new Set(s).add(key));
  const show = (key: string) => setClosed((s) => { const n = new Set(s); n.delete(key); return n; });
  const close = (a: { key: string; task?: Ask["task"] }) => {
    if (a.task) return closeSoon(schedule, [a.task], refresh); // it can end an agent, so with the time to undo
    hide(a.key);
    const mention = /^mention:(.+)$/.exec(a.key)?.[1];
    (mention ? api(`/api/mentions/${encodeURIComponent(mention)}/dismiss`, { method: "POST", json: {} }) : api("/api/home/close", { method: "POST", json: { key: a.key } }))
      .then(refresh)
      .finally(() => show(a.key)) // the page leaves it out by itself now, until it asks something new
      .catch(() => {});
  };
  const [menu, setMenu] = useState<string>(); // the row whose Later menu is open
  const later = (a: { key: string; puts: Put[] }, title: string, w: When) => {
    hide(a.key);
    schedule(`Remind me ${whenText(w.at, Date.now() / 1000)}: ${title}`, async () => {
      try {
        await api("/api/home/later", { method: "POST", json: { items: a.puts, until: w.at } });
        await refresh(); // the page leaves it out by itself now, and brings it back when its time comes
      } finally {
        show(a.key);
      }
    }, () => show(a.key));
  };

  const keys: Record<string, () => void> = {
    j: () => setSel(Math.min(current + 1, asks.length - 1)),
    k: () => setSel(Math.max(current - 1, 0)),
    ArrowDown: () => setSel(Math.min(current + 1, asks.length - 1)),
    ArrowUp: () => setSel(Math.max(current - 1, 0)),
    Enter: () => asks[current] && open(asks[current]),
    l: () => asks[current] && setMenu(asks[current].key),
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
                onPrimary={() => primary(a)} onSecondary={() => close(a)} onOpen={() => open(a)} onSelect={() => setSel(i)}
                onLater={(w) => later(a, a.headline, w)} laterOpen={menu === a.key} setLaterOpen={(o) => setMenu(o ? a.key : undefined)} />
            ))}
          </div>
        )}
        {view.stopped.length > 0 && (
          <section className="now" aria-label="Stopped before finishing">
            <h2>Stopped before finishing</h2>
            {view.stopped.map((s) => (
              <div key={s.key} className="run stopped">
                <span className={`g ${s.failed ? "back" : "wait"}`} aria-label={s.failed ? "Failed" : "Stopped"}>{s.failed ? "×" : "◐"}</span>
                <a className="ellipsis" href={rowHref(s.key, s.href)} title={s.line}>{s.title}</a>
                <span className="el num">{s.elapsed}</span>
                <Later title={s.title} onPick={(w) => later(s, s.title, w)} open={menu === s.key} setOpen={(o) => setMenu(o ? s.key : undefined)} />
                <button type="button" className="btn" aria-label={`Close ${s.title}`} onClick={() => close(s)}>Close</button>
              </div>
            ))}
          </section>
        )}
        {view.happening.length > 0 && (
          <section className="now" aria-label="Happening now">
            <h2>Happening now <a className="h2link" href="#/sessions/progress">All in progress</a> <a className="h2link" href="#/sessions">All sessions</a></h2>
            {view.happening.map((l) => l.group ? (
              <details key={l.key} className="back-group">
                <summary className="run"><Row l={l} /></summary>
                {l.group.map((g) => <a key={g.key} className="run" href={rowHref(g.key, g.href)}><Row l={g} /></a>)}
              </details>
            ) : (
              <a key={l.key} className="run" href={rowHref(l.key, l.href)} onPointerEnter={() => void prefetchHref(rowHref(l.key, l.href))}><Row l={l} /></a>
            ))}
            {view.moreHappening > 0 && <a className="more" href="#/sessions/progress">and {view.moreHappening} more</a>}
          </section>
        )}
        {(view.closable > 0 || view.later > 0) && (
          <p className="leftover">
            {view.closable > 0 && <a href="#/sessions/close">{view.closable} finished {view.closable === 1 ? "task is" : "tasks are"} safe to close</a>}
            {view.later > 0 && <span>{view.later} put off for later</span>}
          </p>
        )}
      </section>
      <Rail g={view} />
    </div>
  );
}

function Row({ l }: { l: Line }) {
  return (
    <>
      <span className={`g ${l.glyph}${l.glyph === "run" ? " pulse" : ""}`} aria-label={GLYPH_LABEL[l.glyph]}>{GLYPH[l.glyph]}</span>
      <span className="ellipsis">{l.title}</span>
      <span className={`live ellipsis${l.glyph === "run" ? "" : " state"}`} title={l.live}>{l.group ? "" : l.glyph === "run" ? l.live : GLYPH_LABEL[l.glyph]}</span>
      <span className="el num">{l.elapsed}</span>
    </>
  );
}
