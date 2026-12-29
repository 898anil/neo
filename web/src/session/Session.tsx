import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "../api/client";

import { cleanTitle } from "../home/glance";
import { Composer } from "./Composer";
import { useAgentFeed, useRunFeed, type Feed, type RunMeta } from "./feeds";
import { Log } from "./Log";
import { DigestPanel, useDigest } from "./Digest";
import { reconcile, type OutboxItem } from "./outbox";
import { CloseSession, Rename } from "./SessionTools";
import { isLive, liveRunFor, liveTarget, rememberLive } from "./live";
import { routeHref, type Route } from "../app/router";
import type { AgentDetail } from "../api/types";
import "./session.css";

type AgentRoute = Extract<Route, { name: "agent" }>;
type RunRoute = Extract<Route, { name: "run" }>;

function useOutbox(events: Feed<unknown>["events"], post: (text: string) => Promise<unknown>, after: () => void) {
  const [outbox, setOutbox] = useState<OutboxItem[]>([]);
  useEffect(() => {
    setOutbox((o) => (o.length ? reconcile(o, events, Date.now()) : o));
  }, [events]);
  useEffect(() => {
    if (!outbox.some((o) => o.state === "sent")) return;
    const t = window.setInterval(() => setOutbox((o) => reconcile(o, events, Date.now())), 5000);
    return () => window.clearInterval(t);
  }, [outbox, events]);
  const deliver = (item: OutboxItem) => {
    post(item.text)
      .then(() => {
        setOutbox((o) => o.map((x) => (x.id === item.id ? { ...x, state: "sent", at: Date.now() } : x)));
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
  feed: Feed<unknown>; actions: React.ReactNode; post: (t: string) => Promise<unknown>; placeholder: string; locked?: boolean; notice?: React.ReactNode;
}) {
  const { outbox, send, retry } = useOutbox(props.feed.events, props.post, props.feed.refresh);
  const digest = useDigest(props.digestKey);
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const anchor = useRef<number | null>(null); // distance from the bottom to keep while earlier events load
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
  }, [props.feed.events, outbox]);
  return (
    <div className="session">
      <div className="convo" ref={scroller} onScroll={(e) => {
        const el = e.currentTarget;
        stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
        if (el.scrollTop < 600) void loadOlder(); // near the top: fetch the page before
      }}>
        <div className="convo-inner">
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
        {props.notice && <p className="composer-note">{props.notice}</p>}
        <Composer onSend={send} placeholder={props.placeholder} disabled={props.locked} />
      </div>
      <aside className="side">
        <DigestPanel {...digest} />
        <div className="facts">
          {props.facts.filter(([, v]) => v).map(([k, v]) => (
            <div key={k}><span>{k}</span><b>{v}</b></div>
          ))}
        </div>
      </aside>
    </div>
  );
}

export function Session({ route }: { route: AgentRoute | RunRoute }) {
  return route.name === "agent" ? <AgentSession route={route} /> : <RunSession id={route.id} log={route.log} />;
}

function AgentSession({ route }: { route: AgentRoute }) {
  const [fast, setFast] = useState(false);
  const feed = useAgentFeed(route.session, route.pane, fast);
  const d: AgentDetail | undefined = feed.meta;
  const base = `/api/agents/${encodeURIComponent(route.session)}/${encodeURIComponent(route.pane)}`;
  const act = (action: string) => api(`${base}/${action}`, { method: "POST", json: {} }).then(feed.refresh);
  if (d && route.sid && d.session_id && d.session_id !== route.sid) return <Ended runId={liveRunFor(routeHref(route))} />; // the pane moved on
  if (feed.gone) return <Ended runId={d?.run_id} />;
  if (!d) return <p className="loading">Opening the session…</p>;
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
      <CloseSession working={d.status === "working"}
        close={() => api(`${base}/close`, { method: "POST", json: {} }).then(() => { location.hash = "#/sessions"; })} />
    </>
  );
  return (
    <Shell
      title={cleanTitle(d.title || d.name || "Session")}
      path={`${d.repo || d.cwd || route.session} / ${route.pane}`}
      status={d.status}
      slack={d.slack_thread}
      feed={feed as Feed<unknown>}
      actions={actions}
      placeholder="Message the agent"
      digestKey={d.session_id ? `agent:${d.session_id}` : undefined}
      post={async (text) => {
        setFast(true);
        window.setTimeout(() => setFast(false), 30000);
        return api(`${base}/prompt`, { method: "POST", json: { text } });
      }}
      facts={[["Engine", d.engine], ["Folder", d.cwd], ["Slack", d.slack_thread ? <a href={d.slack_thread} target="_blank" rel="noreferrer">Thread</a> : null]]}
    />
  );
}

function RunSession({ id, log }: { id: string; log?: boolean }) {
  const feed = useRunFeed(id);
  const m: RunMeta | undefined = feed.meta;
  const target = m && !log ? liveTarget(m) : null;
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
        </>
      )}
      placeholder={live
        ? (there ? "This run is live in a terminal: open its agent to write to it" : (m.slack_url ? "This live session was closed. Reply in its Slack thread to carry on." : "This live run's terminal has ended. Start a new task to continue."))
        : running ? "Neo is working. You can follow up when this turn ends." : "Follow up"}
      locked={running || live}
      notice={live && there ? <a href={there}>Open the live agent to write to it</a> : null}
      post={(prompt) => api(`/api/runs/${encodeURIComponent(id)}/message`, { method: "POST", json: { prompt } })}
      facts={[["Status", m.status], ["Mode", m.mode], ["Cost of this run", typeof m.cost_usd === "number" ? `$${m.cost_usd.toFixed(2)}` : null],
        ["Slack", m.slack_url ? <a href={m.slack_url} target="_blank" rel="noreferrer">Thread</a> : null]]}
    />
  );
}
