import { useEffect, useRef, useState } from "react";
import type { TaskList, TaskRow } from "../api/types";
import { usePoll } from "../api/usePoll";
import { routeHref, SESSION_FILTERS, type SessionFilter } from "../app/router";
import { useKeys } from "../app/keys";
import { useScrollMemory } from "../app/scrollMemory";
import { elapsed } from "../home/glance";
import { prefetchHref } from "../session/feeds";
import { useUndo } from "../app/Undo";
import { whenText } from "../home/times";
import { openNewTask } from "../task/NewTask";
import { byHand, closable, closeSoon, putBack, useLeaving } from "./closing";
import { Latest } from "./Latest";
import { FILTER_LABEL, GROUP_LABEL, GROUPS, groupOf, inFilter, openPr, taskHref, taskKey, taskTitle, toneOf } from "./list";
import "./sessions.css";

const ROUTINE_KEY = "neo.v2.routine";
const TYPING_MS = 250;

export function Sessions({ filter }: { filter: SessionFilter }) {
  const [routine, setRoutine] = useState(() => localStorage.getItem(ROUTINE_KEY) === "1");
  const [typed, setTyped] = useState("");
  const [query, setQuery] = useState("");
  const pane = useRef<HTMLDivElement>(null);
  useScrollMemory(`sessions:${filter}`, pane);
  useEffect(() => localStorage.setItem(ROUTINE_KEY, routine ? "1" : "0"), [routine]);
  useEffect(() => {
    const t = window.setTimeout(() => setQuery(typed.trim()), TYPING_MS);
    return () => window.clearTimeout(t);
  }, [typed]);
  const params = new URLSearchParams({ ...(query && { q: query }), ...(routine && { automatic: "1" }) }).toString();
  const [busy, setBusy] = useState(false); // something is running: its line changes by the second
  const poll = usePoll<TaskList>(`/api/tasks${params && `?${params}`}`, busy ? 4000 : 10000);
  useEffect(() => setBusy(!!poll.data?.rows.some((r) => r.bucket === "running")), [poll.data]);
  const last = useRef<TaskList>(undefined); // the list you had stays up while a search is on its way
  if (poll.data) last.current = poll.data;
  const data = poll.data || last.current;
  const [trouble, setTrouble] = useState<string>();
  const leaving = useLeaving();
  const { schedule } = useUndo();
  const all = (data?.rows || []).filter((r) => !leaving.has(taskKey(r)));
  const found = query ? all.filter((r) => filter === "all" || inFilter([r], filter).length) : inFilter(all, filter); // a search finds closed ones too
  const sections = query || filter === "closed" ? [{ group: undefined, rows: found }] : GROUPS.map((group) => ({ group, rows: found.filter((r) => groupOf(r) === group) })).filter((s) => s.rows.length > 0);
  const rows = sections.flatMap((s) => s.rows); // as they are on the page, for the keys
  const sweep = query ? [] : rows.filter((r) => groupOf(r) === "close" && closable(r) && !byHand(r));
  const now = Date.now() / 1000;
  const find = useRef<HTMLInputElement>(null);
  const [sel, setSel] = useState<string | null>(null); // the row's key: it stays on its task as the list moves
  const move = (by: number) => {
    const at = rows.findIndex((r) => taskKey(r) === sel);
    const next = rows[at < 0 ? (by > 0 ? 0 : rows.length - 1) : Math.min(rows.length - 1, Math.max(0, at + by))];
    if (!next) return;
    setSel(taskKey(next));
    document.getElementById(`task-${taskKey(next)}`)?.scrollIntoView?.({ block: "nearest" });
  };
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set()); // rows showing their latest status
  const toggle = (r: TaskRow) => setOpen((was) => {
    const next = new Set(was);
    if (!next.delete(taskKey(r))) next.add(taskKey(r));
    return next;
  });
  const chosen = rows.find((r) => taskKey(r) === sel);
  const close = (r: TaskRow) => {
    if (!closable(r)) return;
    if (taskKey(r) === sel) { // the next one is selected, so C, C, C clears a list
      const at = rows.indexOf(r);
      const next = rows[at + 1] || rows[at - 1];
      setSel(next ? taskKey(next) : null);
    }
    closeSoon(schedule, [r], poll.refresh);
  };
  useKeys({
    j: () => move(1), ArrowDown: () => move(1), k: () => move(-1), ArrowUp: () => move(-1),
    Enter: () => { if (chosen) location.hash = taskHref(chosen); },
    s: () => { if (chosen?.slack) window.open(chosen.slack, "_blank", "noreferrer"); },
    c: () => { if (chosen) close(chosen); },
    e: () => { if (chosen) toggle(chosen); },
    "/": () => find.current?.focus(),
  });
  return (
    <div className="sessions" ref={pane}>
      <div className="sessions-inner">
        <div className="sessions-top">
          <div className="sessions-head">
            <h1>Sessions</h1>
            <input ref={find} className="find" type="search" onKeyDown={(e) => {
              if (e.key === "ArrowDown" || e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); setSel(rows[0] ? taskKey(rows[0]) : null); }
              if (e.key === "Escape") e.currentTarget.blur();
            }} placeholder="Search every task" value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="Search every task" />
            <button type="button" className="btn pri" onClick={() => openNewTask()}>New task</button>
          </div>
          <div className="filters">
            <nav aria-label="Show">
              {SESSION_FILTERS.map((f) => (
                <a key={f} href={routeHref({ name: "sessions", filter: f })} aria-current={f === filter ? "page" : undefined} className={`f-${f}`}>
                  {FILTER_LABEL[f]} <span className="num">{inFilter(all, f).length}</span>
                </a>
              ))}
            </nav>
            <label className="routine">
              <input type="checkbox" checked={routine} onChange={(e) => setRoutine(e.target.checked)} /> Include automatic runs
            </label>
          </div>
        </div>
        {trouble && <p className="empty" role="alert">{trouble}</p>}
        {!data && !poll.error && <p className="loading">Loading sessions…</p>}
        {!data && poll.error && <p className="empty" role="alert">Couldn't load your sessions: {poll.error.message}</p>}
        {data && rows.length === 0 && (
          <p className="empty">{filter === "closed" && !query && "Tasks you close are kept here. "}{query ? `No task matches “${query}”.` : "Nothing here."} {filter !== "all" && <a href="#/sessions">Show all sessions</a>}</p>
        )}
        <div className="slist" role="list" aria-busy={typed.trim() !== query || !poll.data}>
          {sections.map(({ group, rows: part }) => (
            <section key={group || "all"} className="sgroup" aria-label={group ? GROUP_LABEL[group] : "Tasks"}>
              {group && (
                <header>
                  <h2>{GROUP_LABEL[group]} <span className="num">{part.length}</span></h2>
                  {group === "close" && sweep.length > 1 && (
                    <button type="button" className="btn sweep" title="Takes them off this list and ends any agent that is still open but idle" onClick={() => closeSoon(schedule, sweep, poll.refresh)}>Close all {sweep.length}</button>
                  )}
                </header>
              )}
              {part.map((r) => {
                const key = taskKey(r), title = taskTitle(r, 160), pr = openPr(r);
                return (
                  <div key={key} id={`task-${key}`} role="listitem" className={`srow g-${groupOf(r)}${key === sel ? " sel" : ""}`} aria-current={key === sel ? "true" : undefined}>
                    <span className={`sdot t-${toneOf(r)}${r.bucket === "running" ? " pulse" : ""}`} aria-hidden />
                    <a className="ellipsis opens" href={taskHref(r)} title={title} onPointerEnter={() => void prefetchHref(taskHref(r))}>{title}</a>
                    {r.bucket === "running" && r.line && <span className="ellipsis sline">{r.line}</span>}
                    <span className={`stat t-${toneOf(r)}`}>{r.later ? `Reminder ${whenText(r.later, now)}` : r.word}</span>
                    <span className="age num">{r.at ? elapsed(Math.max(0, now - r.at)) : ""}</span>
                    <button type="button" className="expand" aria-expanded={open.has(key)} aria-controls={`latest-${key}`} aria-label={`Latest status of ${title}`} title="Latest status (E)" onClick={() => toggle(r)}>
                      <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden><path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></svg>
                    </button>
                    <span className="acts">
                      {groupOf(r) === "you" && !r.closed && (pr && r.bucket === "done"
                        ? <a className="btn" href={pr.url} target="_blank" rel="noreferrer" aria-label={`Open the PR of ${title}`}>Open PR</a>
                        : <a className="btn" href={taskHref(r)} aria-label={`${r.bucket === "needs" ? "Answer" : "Look at"} ${title}`}>{r.bucket === "needs" ? "Answer" : "Look"}</a>)}
                      {r.closed ? <button type="button" className="btn end" aria-label={`Put back ${title}`} onClick={() => { setTrouble(undefined); putBack(r).then(poll.refresh, (e: Error) => setTrouble(`Couldn't put it back: ${e.message}`)); }}>Put back</button>
                        : closable(r) && <button type="button" className="btn end" aria-label={`Close ${title}`} title={r.live ? "Ends the agent and takes the task off this list" : "Takes the task off this list"} onClick={() => close(r)}>Close</button>}
                    </span>
                    {open.has(key) && <Latest row={r} id={`latest-${key}`} now={now} />}
                  </div>
                );
              })}
            </section>
          ))}
        </div>
        {data && !query && filter !== "closed" && !leaving.size && data.total > inFilter(all, "all").length && <p className="empty">Showing the {inFilter(all, "all").length} most recent of {data.total}. Search to find an older one.</p>}
        {data && !query && data.total <= inFilter(all, "all").length && all.length > 0 && <p className="empty">These are the last two weeks. Search covers everything before that too.</p>}
      </div>
    </div>
  );
}
