import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";

import { cleanTitle } from "../home/glance";
import { useUndo } from "../app/Undo";
import { closeSoon } from "../sessions/closing";
import { Composer } from "./Composer";
import { useAgentFeed, useRunFeed, type Feed, type RunMeta } from "./feeds";
import { Log } from "./Log";
import { MediaContext, useRunMedia } from "../media/media";
import { Gallery } from "../media/Tiles";
import { Viewer } from "../media/Viewer";
import { DigestPanel, useDigest } from "./Digest";
import { reconcile, type OutboxItem } from "./outbox";
import { CloseSession, Rename } from "./SessionTools";
import { isLive, liveRunFor, liveTarget, rememberLive } from "./live";
import { routeHref, type Route } from "../app/router";
import type { AgentDetail, TaskRow } from "../api/types";
import "./session.css";

type AgentRoute = Extract<Route, { name: "agent" }>;
type RunRoute = Extract<Route, { name: "run" }>;

function useOutbox(events: Feed<unknown>["events"], post: (text: string, id: string) => Promise<unknown>, after: () => void, final?: boolean) {
  const [outbox, setOutbox] = useState<OutboxItem[]>([]);
  useEffect(() => {
    setOutbox((o) => (o.length ? reconcile(o, events, Date.now()) : o));
  }, [events]);
  useEffect(() => {
    if (!outbox.some((o) => o.state === "sent" && !o.final)) return;
    const t = window.setInterval(() => setOutbox((o) => reconcile(o, events, Date.now())), 5000);
    return () => window.clearInterval(t);
  }, [outbox, events]);
  const deliver = (item: OutboxItem) => {
    post(item.text, item.id)
      .then(() => {
        setOutbox((o) => o.map((x) => (x.id === item.id ? { ...x, state: "sent", at: Date.now(), final } : x)));
        after();
      })
      .catch((e) => setOutbox((o) => o.map((x) => (x.id === item.id ? { ...x, state: "failed", error: e instanceof Error ? e.message : String(e) } : x))));
  };
  const send = (text: string) => {
    const item: OutboxItem = { id: `${Date.now()}-${Math.random()}`, text, at: Date.now(), state: "sending" };
    setOutbox((o) => [...o, item]);
    deliver(item);
  };
  const retry = (id: string) => {
    const item = outbox.find((o) => o.id === id);
    if (!item) return;
    const again = { ...item, state: "sending" as const, at: Date.now(), error: undefined };
    setOutbox((o) => o.map((x) => (x.id === id ? again : x)));
    deliver(again);
  };
  return { outbox, send, retry };
}

function Ended({ runId }: { runId?: string | null }) {
  return (
    <div className="ended">
      <p className="endtitle">This session has ended.</p>
      <p>Its pane is closed or now runs another session.{" "}
        {runId && <><a href={`#/run/${encodeURIComponent(runId)}/log`}>Open its run</a> or </>}
        <a href="#/">go back home</a>.</p>
    </div>
  );
}

function Shell(props: {
  title: string; path: string; slack?: string | null; status?: string; facts: [string, React.ReactNode][]; digestKey?: string;
  feed: Feed<unknown>; actions: React.ReactNode; post: (t: string, id: string) => Promise<unknown>; final?: boolean; placeholder: string; locked?: boolean; notice?: React.ReactNode;
  runId?: string; quick?: boolean; cwd?: string; page?: string; onPageClosed?: () => void;
}) {
  const { outbox, send, retry } = useOutbox(props.feed.events, props.post, props.feed.refresh, props.final);
  const digest = useDigest(props.digestKey);
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const before = useRef(0); // earlier events loaded in front are not news
  const anchor = useRef<number | null>(null); // distance from the bottom to keep while earlier events load
  const items = useRunMedia(props.runId, props.feed.events.length);
  const [shown, setShown] = useState<{ key: string; name?: string } | null>(null);
  const files = useRef(items);
  files.current = items;
  const open = useCallback((key: string) => setShown({ key, name: files.current.find((i) => i.key === key)?.name }), []);
  // Saved again, a file has a new key: what you have open stays open, in its newest version.
  const at = !shown || items.some((i) => i.key === shown.key) ? shown?.key : items.filter((i) => i.name === shown.name).at(-1)?.key ?? shown.key;
  const media = useMemo(() => ({ runId: props.runId, items, open }), [props.runId, items, open]);
  const { page, onPageClosed } = props;
  const wanted = page ? items.filter((i) => i.type === "page" && i.name === page).at(-1)?.key : undefined;
  const [pageLost, setPageLost] = useState(false);
  const pageOpen = useRef(false);
  useEffect(() => { // a link to a page opens it, once: what you open after that is yours
    if (!page || pageOpen.current) return;
    if (wanted) { open(wanted); setPageLost(false); pageOpen.current = true; return; }
    const t = window.setTimeout(() => setPageLost(true), PAGE_WAIT_MS);
    return () => window.clearTimeout(t);
  }, [page, wanted, open]);
  const closeViewer = useCallback(() => {
    setShown(null);
    if (pageOpen.current) onPageClosed?.();
  }, [onPageClosed]);
  const [away, setAway] = useState(false); // scrolled up, reading something earlier
  const count = props.feed.events.length;
  const seen = useRef(count);
  if (!away) seen.current = count;
  const fresh = Math.max(0, count - seen.current - ((props.feed.prepended || 0) - before.current));
  if (!away) before.current = props.feed.prepended || 0;
  const older = props.feed.older;
  const loadOlder = useCallback(async () => {
    const el = scroller.current;
    if (!el || !older?.has || older.loading) return;
    anchor.current = el.scrollHeight - el.scrollTop;
    await older.load();
  }, [older]);
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    if (anchor.current !== null) {
      el.scrollTop = el.scrollHeight - anchor.current; // what you were reading stays where it was
      anchor.current = null;
    } else if (stick.current) el.scrollTop = el.scrollHeight;
  }, [props.feed.events, outbox, items]);
  const inner = useRef<HTMLDivElement>(null);
  useEffect(() => { // pictures take their height when they arrive: stay at the end if that is where you were
    if (!inner.current || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => {
      const el = scroller.current;
      if (el && stick.current) el.scrollTop = el.scrollHeight;
    });
    watch.observe(inner.current);
    return () => watch.disconnect();
  }, []);
  const latest = () => {
    const el = scroller.current;
    if (!el) return;
    stick.current = true;
    setAway(false);
    el.scrollTop = el.scrollHeight;
  };
  return (
    <MediaContext.Provider value={media}>
    <div className="session">
      <div className="convo" ref={scroller} onScroll={(e) => {
        const el = e.currentTarget;
        const left = el.scrollHeight - el.scrollTop - el.clientHeight;
        stick.current = left < 80;
        setAway(left > 400);
        if (el.scrollTop < 600) void loadOlder(); // near the top: fetch the page before
      }}>
        <div className="convo-inner" ref={inner}>
          <div className="path m">{props.path}</div>
          <header className="convo-head">
            <h1 className="ellipsis" title={props.title}>{props.title}</h1>
            <div className="statusline">
              {props.status && <span className={`state-${props.status}`}>{props.status}</span>}
              {props.slack && <a href={props.slack} target="_blank" rel="noreferrer">Slack thread</a>}
              {props.actions}
            </div>
          </header>
          <div className="digest-inline"><DigestPanel {...digest} /></div>
          <Log events={props.feed.events} outbox={outbox} onRetry={retry} older={older} prepended={props.feed.prepended} working={props.status === "working" || props.status === "running"} />
        </div>
      </div>
      <div className="composer-wrap">
        {away && <button type="button" className="latest" onClick={latest}>{fresh > 0 ? `${fresh} new below` : "Jump to latest"} ↓</button>}
        {pageLost && <p className="composer-note" role="status">That page is no longer on the machine. Ask neo to make it again.</p>}
        {props.notice && <p className="composer-note">{props.notice}</p>}
        <Composer onSend={send} placeholder={props.placeholder} disabled={props.locked} quick={props.quick && !outbox.length} target={{ run: props.runId, cwd: props.cwd }} />
      </div>
      <aside className="side">
        <DigestPanel {...digest} />
        <Gallery />
        <div className="facts">
          {props.facts.filter(([, v]) => v).map(([k, v]) => (
            <div key={k}><span>{k}</span><b>{v}</b></div>
          ))}
        </div>
      </aside>
      {at && props.runId && <Viewer items={items} at={at} runId={props.runId} onMove={open} onClose={closeViewer} />}
    </div>
    </MediaContext.Provider>
  );
}

export function Session({ route }: { route: AgentRoute | RunRoute }) {
  return route.name === "agent" ? <AgentSession route={route} /> : <RunSession id={route.id} log={route.log} page={route.page} />;
}

function AgentSession({ route }: { route: AgentRoute }) {
  const [fast, setFast] = useState(false);
  const feed = useAgentFeed(route.session, route.pane, fast);
  const d: AgentDetail | undefined = feed.meta;
  const base = `/api/agents/${encodeURIComponent(route.session)}/${encodeURIComponent(route.pane)}`;
  const leave = useLeave();
  const act = (action: string) => api(`${base}/${action}`, { method: "POST", json: {} }).then(feed.refresh);
  if (d && route.sid && d.session_id && d.session_id !== route.sid) return <Ended runId={liveRunFor(routeHref(route))} />; // the pane moved on
  if (feed.gone) return <Ended runId={d?.run_id} />;
  if (!d) return <p className="loading">Opening the session…</p>;
  const busy = d.status === "working" || d.status === "unknown"; // closing it asks first
  const actions = (
    <>
      {d.status === "blocked" && (
        <>
          <button type="button" className="btn pri" onClick={() => act("approve")}>Approve</button>
          <button type="button" className="btn" onClick={() => act("deny")}>Deny</button>
        </>
      )}
      {d.status === "working" && <button type="button" className="btn" onClick={() => act("interrupt")}>Stop</button>}
      <Rename title={cleanTitle(d.title || d.name || "")}
        save={(text) => api(`${base}/rename`, { method: "POST", json: { text } }).then(feed.refresh)} />
      <CloseSession working={busy} close={() => leave({ id: d.run_id || null, session: route.session, pane: route.pane, sid: d.session_id, live: true, bucket: d.status === "blocked" ? "needs" : "done" }, busy)} />
    </>
  );
  return (
    <Shell
      title={cleanTitle(d.title || d.name || "Session")}
      path={`${d.repo || d.cwd || route.session} / ${route.pane}`}
      status={d.status}
      slack={d.slack_url}
      feed={feed as Feed<unknown>}
      actions={actions}
      placeholder="Message the agent"
      runId={d.run_id || undefined}
      cwd={d.cwd || undefined}
      quick={d.attention === "reply"}
      digestKey={d.session_id ? `agent:${d.session_id}` : undefined}
      post={async (text) => {
        setFast(true);
        window.setTimeout(() => setFast(false), 30000);
        return api(`${base}/prompt`, { method: "POST", json: { text } });
      }}
      facts={[["Engine", d.engine], ["Folder", d.cwd], ["Slack", d.slack_url ? <a href={d.slack_url} target="_blank" rel="noreferrer">Thread</a> : null]]}
    />
  );
}

const PAGE_WAIT_MS = 15000; // the list of files is asked for twice in that time
const REOPEN_TRIES = 60; // every 2 seconds

/** Closes this task and goes back to the list; Undo there keeps it. */
function useLeave() {
  const { schedule } = useUndo();
  return (t: Pick<TaskRow, "id" | "live"> & Partial<TaskRow>, working = false) => {
    closeSoon(schedule, [t as TaskRow], undefined, working);
    location.hash = "#/sessions";
  };
}

function RunSession({ id, log, page }: { id: string; log?: boolean; page?: string }) {
  const feed = useRunFeed(id);
  const m: RunMeta | undefined = feed.meta;
  const target = m && !log && !page ? liveTarget(m) : null;
  const [replied, setReplied] = useState(false);
  const closePage = useCallback(() => location.replace(routeHref({ name: "run", id })), [id]);
  const leave = useLeave();
  useEffect(() => { // a reply reopens the conversation as a new run: go there when it exists
    if (!replied) return;
    let tries = 0;
    let stopped = false; // you went somewhere else
    const t = window.setInterval(() => {
      tries += 1;
      if (tries > REOPEN_TRIES) setReplied(false);
      api<RunMeta>(`/api/runs/${encodeURIComponent(id)}`).then((now) => {
        if (now.continued_by && !stopped) location.hash = routeHref({ name: "run", id: now.continued_by });
      }).catch(() => {});
    }, 2000);
    return () => { stopped = true; window.clearInterval(t); };
  }, [replied, id]);
  useEffect(() => {
    if (!target) return;
    rememberLive(target, id);
    location.replace(target); // replace: Back skips the hop
  }, [target, id]);
  if (feed.gone) return <Ended />;
  if (!m || target) return <p className="loading">Opening the run…</p>;
  const running = m.status === "running";
  const live = isLive(m);
  const there = liveTarget(m);
  const reply = live && !!m.can_reply; // through its Slack thread, which reopens it
  const waits = !running && ["needs-you", "blocked"].includes(m.conclusion?.state || "") && !m.continued_by;
  return (
    <Shell
      title={cleanTitle(m.title || m.prompt || id)}
      path={`run / ${id}`}
      digestKey={`run:${id}`}
      status={m.status}
      slack={m.slack_url}
      feed={feed as Feed<unknown>}
      actions={(
        <>
          {running && <button type="button" className="btn" onClick={() => api(`/api/runs/${encodeURIComponent(id)}/cancel`, { method: "POST", json: {} })}>Stop</button>}
          <Rename required title={cleanTitle(m.title || m.prompt || "")}
            save={(title) => api(`/api/runs/${encodeURIComponent(id)}/rename`, { method: "POST", json: { title } }).then(feed.refresh)} />
          {!running && !there && <button type="button" className="btn" title="Takes the task off your Sessions list" onClick={() => leave({ id, live: false })}>Close</button>}
        </>
      )}
      runId={id}
      page={page}
      onPageClosed={closePage}
      quick={waits}
      placeholder={reply ? "Reply to carry on this conversation" : live
        ? (there ? "This run is live in a terminal: open its agent to write to it" : (m.slack_url ? "This live session was closed. Reply in its Slack thread to carry on." : "This live run's terminal has ended. Start a new task to continue."))
        : running ? "Neo is working. You can follow up when this turn ends." : "Follow up"}
      locked={(running || live) && !reply}
      notice={m.continued_by ? <a href={routeHref({ name: "run", id: m.continued_by })}>This conversation went on. Open where it is now</a>
        : live && there ? <a href={there}>Open the live agent to write to it</a> : replied ? "Sent. Opening the conversation as soon as it is back…" : null}
      final={reply}
      post={(prompt, message) => api(`/api/runs/${encodeURIComponent(id)}/message`, { method: "POST", json: { prompt, id: message } }).then((r) => {
        if (reply) setReplied(true);
        return r;
      })}
      facts={[["Status", m.status], ["Mode", m.mode], ["Cost of this run", typeof m.cost_usd === "number" ? `$${m.cost_usd.toFixed(2)}` : null],
        ["Slack", m.slack_url ? <a href={m.slack_url} target="_blank" rel="noreferrer">Thread</a> : null]]}
    />
  );
}
