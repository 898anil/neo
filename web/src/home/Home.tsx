import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { Home as HomeData } from "../api/types";
import { useKeys } from "../app/keys";
import { rowHref } from "../app/open";
import { useUndo } from "../app/Undo";
import { useScrollMemory } from "../app/scrollMemory";
import { AskRow, Asleep } from "./AskRow";
import { deriveGlance, type Ask } from "./glance";
import { whenText, type When } from "./times";
import { closeSoon, useLeaving } from "../sessions/closing";
import { taskHref, taskKey } from "../sessions/list";
import "./home.css";

const CARDS = 3; // the first few are cards, the rest are lines

export function Home({ home, refresh }: { home: HomeData; refresh: () => Promise<void> }) {
  const { schedule } = useUndo();
  const leaving = useLeaving();
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const [sel, setSel] = useState(0);
  const view = useMemo(() => {
    const visible = { ...home, decide: home.decide.filter((r) => !closed.has(r.key)), unfinished: home.unfinished?.filter((r) => !closed.has(r.key)), reviews: home.reviews?.filter((r) => !closed.has(r.key) && !(r.task && leaving.has(taskKey(r.task)))) };
    return deriveGlance(visible);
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

  const open = (a: Ask) => { location.hash = a.task ? taskHref(a.task) : a.session ? rowHref(a.key, a.href) : `#/item/${encodeURIComponent(a.key)}`; };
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
  const close = (a: Ask) => {
    if (a.task) return closeSoon(schedule, [a.task], refresh); // it can end an agent, so with the time to undo
    hide(a.key);
    const mention = /^mention:(.+)$/.exec(a.key)?.[1];
    (mention ? api(`/api/mentions/${encodeURIComponent(mention)}/dismiss`, { method: "POST", json: {} }) : api("/api/home/close", { method: "POST", json: { key: a.key } }))
      .then(refresh)
      .finally(() => show(a.key)) // the page leaves it out by itself now, until it asks something new
      .catch(() => {});
  };
  const [menu, setMenu] = useState<string>(); // the row whose Later menu is open
  const later = (a: Ask, title: string, w: When) => {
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
    ArrowRight: () => setSel(Math.min(current + 1, asks.length - 1)),
    ArrowLeft: () => setSel(Math.max(current - 1, 0)),
    Enter: () => asks[current] && open(asks[current]),
    l: () => asks[current] && setMenu(asks[current].key),
  };
  asks.slice(0, 9).forEach((a, i) => { keys[String(i + 1)] = () => primary(a); });
  useKeys(keys);

  return (
    <section className="home" aria-label="What needs you" ref={pane}>
      <div className="page">
        {asks.length > 0 ? (<>
          <h1 className="verdict">{view.verdict}</h1>
          <div className="asks" role="listbox" aria-label="Things that need you">
            {asks.map((a, i) => (
              <AskRow key={a.key} ask={a} n={i + 1} card={i < CARDS} selected={i === current}
                onPrimary={() => primary(a)} onSecondary={() => close(a)} onOpen={() => open(a)} onSelect={() => setSel(i)}
                onLater={(w) => later(a, a.headline, w)} laterOpen={menu === a.key} setLaterOpen={(o) => setMenu(o ? a.key : undefined)} />
            ))}
          </div>
        </>) : (
          <div className="clear"><Asleep /><h1 className="verdict">{view.verdict}</h1></div>
        )}
      </div>
    </section>
  );
}
