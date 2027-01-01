import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { Finding, Home, SystemWatch, Watch, WatchData } from "../api/types";
import { usePoll } from "../api/usePoll";
import { useUndo } from "../app/Undo";
import { rowHref } from "../app/open";
import { followUps } from "../home/glance";
import { Later } from "../home/Later";
import { whenText, type When } from "../home/times";
import { hide, show, useLeaving } from "../sessions/closing";
import { toEpoch } from "../sessions/list";
import { openNewTask } from "../task/NewTask";
import { countBySeverity, findingWork, pickFindings, SEVERITIES, topFindings, type FindingFilter } from "./findings";
import { WatchEditor } from "./WatchEditor";
import "./watches.css";

const SEV: Record<string, string> = { high: "High", medium: "Medium", low: "Low" };
const EVERY: Record<number, string> = { 30: "Every 30 minutes", 60: "Every hour", 120: "Every 2 hours", 240: "Every 4 hours", 360: "Every 6 hours", 1440: "Once a day" };
const PAGE = 100;
const enc = encodeURIComponent;
function ago(t?: string | null) {
  if (!t) return "";
  const s = Math.max(0, Date.now() / 1000 - toEpoch(t));
  return s < 3600 ? `${Math.max(1, Math.round(s / 60))}m` : s < 86400 ? `${Math.round(s / 3600)}h` : `${Math.round(s / 86400)}d`;
}
const where = (f: Finding) => [f.watch, f.repo?.split("/").pop(), (f.times_seen || 0) > 1 ? `seen ${f.times_seen} times` : null].filter(Boolean).join(" · ");

const rowKey = (f: Finding) => `finding:${f.id}`;
const fix = (f: Finding) => openNewTask({ prompt: f.task || f.title, cwd: f.cwd, where: f.in_repo ? "branch" : "folder", finding: f.id });
const full = (id: string) => api<Finding>(`/api/findings/${enc(id)}`); // the list has only a few words of each

// One that matters now, with everything you can do about it.
function TopRow({ f, current, act, onError }: { f: Finding; current: boolean; act: (f: Finding, what: "dismiss" | When) => void; onError: (e: string) => void }) {
  const [menu, setMenu] = useState(false);
  const start = () => full(f.id).then(fix, (e) => onError(e instanceof Error ? e.message : String(e)));
  return (
    <li className="top">
      <a href={`#/watches/${enc(f.id)}`} aria-current={current ? "true" : undefined}>
        <span className={`sev sev-${f.severity}`} aria-label={SEV[f.severity]} />
        <span className="t">{f.title}</span>
        <span className="when m">{ago(f.last_seen)}</span>
        <span className="s">{f.what}</span>
      </a>
      <span className="row-acts">
        <button type="button" className="btn pri" aria-label={`Fix: ${f.title}`} onClick={() => void start()}>Fix</button>
        <Later title={f.title} open={menu} setOpen={setMenu} onPick={(w) => act(f, w)} />
        <button type="button" className="btn" aria-label={`Ignore: ${f.title}`} title="You see it again only if it gets worse" onClick={() => act(f, "dismiss")}>Ignore</button>
      </span>
    </li>
  );
}

function FindingPane({ f, refresh }: { f: Finding; refresh: () => Promise<void> }) {
  const [error, setError] = useState<string>();
  const work = findingWork(f);
  const set = async (action: "dismiss" | "reopen") => {
    setError(undefined);
    try {
      await api(`/api/findings/${enc(f.id)}/${action}`, { method: "POST", json: {} });
      await refresh();
      if (action === "dismiss") location.hash = "#/watches";
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  return (
    <article className="finding" role="region" aria-label={f.title}>
      <div className="path m">{SEV[f.severity] || f.severity} · {where(f)}</div>
      <h1>{f.title}</h1>
      <p className="meta">First seen {ago(f.first_seen)} ago, last {ago(f.last_seen)} ago.</p>
      {f.closed_why ? <p className="meta">Closed {ago(f.status_at)} ago. {f.closed_why}.</p> : f.recheck && <p className="meta">Checked again: {f.recheck}</p>}
      {f.what && <div className="txt">{f.what}</div>}
      {f.evidence && <><h3>Evidence</h3><div className="txt">{f.evidence}</div></>}
      {f.next_step && <><h3>Suggested next step</h3><div className="txt">{f.next_step}</div></>}
      <div className="acts">
        {f.status === "new" && (
          <button type="button" className="btn pri"
            disabled={!f.task} onClick={() => fix(f)}>
            Fix
          </button>
        )}
        {f.status === "working" && work && <a className="btn pri" href={work}>Open the agent working on it</a>}
        {/^https?:\/\//.test(f.link || "") && <a className="btn" href={f.link} target="_blank" rel="noreferrer">{/sentry/.test(f.link || "") ? "Open in Sentry" : "Open the source"}</a>}
        {f.run_id && <a className="btn" href={`#/run/${enc(f.run_id)}`}>How the watch found it</a>}
        {f.status === "dismissed" || f.status === "resolved"
          ? <button type="button" className="btn" onClick={() => void set("reopen")}>Reopen</button>
          : <button type="button" className="btn" onClick={() => void set("dismiss")}>{f.status === "working" ? "Mark as handled" : "Ignore"}</button>}
      </div>
      {error && <p className="nt-error" role="alert">{error}</p>}
    </article>
  );
}

function SystemRow({ w, refresh }: { w: SystemWatch; refresh: () => Promise<void> }) {
  const on = w.loaded !== false;
  const act = (what: string) => () => api(`/api/system-watches/${enc(w.id)}/${what}`, { method: "POST", json: {} }).then(refresh);
  return (
    <li className="watch sys">
      <span className={`lamp ${w.running ? "run" : !on ? "off" : w.last_exit || w.blind ? "bad" : "good"}`} aria-hidden />
      <span className="t">{w.name}</span>
      <span className="s">{w.loaded === false ? "Off" : w.schedule}{w.open ? `, ${w.open} open` : ""}. {w.running ? "Checking now…" : w.last_exit ? "The last check failed." : on && w.blind ? `${w.blind}.` : w.summary || w.about}</span>
      {w.kind === "check" && (
        <span className="row-acts">
          {on && <button type="button" className="btn" disabled={w.running} onClick={act("run")}>Check now</button>}
          <button type="button" className="btn" onClick={act(on ? "off" : "on")}>{on ? "Turn off" : "Turn on"}</button>
        </span>
      )}
    </li>
  );
}

// What your watches found, what is being fixed, and the watches themselves.
export function Watches({ findingId, home }: { findingId?: string; home?: Home }) {
  const poll = usePoll<WatchData>("/api/watches", 30000);
  const [filter, setFilter] = useState<FindingFilter>({});
  const [shown, setShown] = useState(PAGE);
  const [editing, setEditing] = useState<Watch | null | undefined>(undefined); // null: a new one
  const [extra, setExtra] = useState<Finding>(); // the open finding in full
  const [all, setAll] = useState(false);
  const [error, setError] = useState<string>();
  const { schedule } = useUndo();
  const leaving = useLeaving();
  const refresh = poll.refresh;
  const act = useCallback((f: Finding, what: "dismiss" | When) => {
    const key = rowKey(f);
    hide([key]);
    schedule(what === "dismiss" ? `Ignore: ${f.title}` : `Back ${whenText(what.at, Date.now() / 1000)}: ${f.title}`, async () => {
      try {
        await api(`/api/findings/${enc(f.id)}/${what === "dismiss" ? "dismiss" : "later"}`, { method: "POST", json: what === "dismiss" ? {} : { until: what.at } });
        await refresh();
      } finally { show([key]); }
    }, () => show([key]));
  }, [schedule, refresh]);
  const d = poll.data;
  const listed = d?.findings.find((f) => f.id === findingId);
  useEffect(() => {
    if (!findingId) return setExtra(undefined);
    let on = true;
    full(findingId).then((f) => { if (on) setExtra(f); }, () => {});
    return () => { on = false; };
  }, [findingId, listed?.last_seen, listed?.status]);
  if (!d) return <p className="loading">Loading your watches…</p>;
  const mine = d.findings.filter((f) => !leaving.has(rowKey(f)));
  const top = topFindings(mine);
  const more = mine.filter((f) => f.status === "new").length - top.length;
  const found = pickFindings(mine, filter);
  const fixing = pickFindings(d.findings, { status: "working" });
  const n = countBySeverity(mine);
  const following = home ? followUps(home, home.now || Date.now() / 1000) : [];
  const current = extra?.id === findingId ? extra : listed;
  const toggle = (k: keyof FindingFilter, v?: string) => { setShown(PAGE); setFilter((f) => ({ ...f, [k]: f[k] === v ? undefined : v })); };
  return (
    <div className={`watches${current ? " has-pane" : ""}`}>
      <div className="col">
        <h1>Watches</h1>
        <section>
          <div className="head">
            <h2>{top.length ? `${top.length} worth a look` : "Nothing needs you"}</h2>
          </div>
          {!top.length && <p className="empty">Your watches found nothing serious that is still open.</p>}
          <ul className="flist" aria-label="Worth a look">
            {top.map((f) => <TopRow key={f.id} f={f} current={f.id === findingId} act={act} onError={setError} />)}
          </ul>
          {error && <p className="nt-error" role="alert">{error}</p>}
          {(more > 0 || all) && <button type="button" className="btn more" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "Hide the full list" : `Show all ${more + top.length}`}</button>}
        </section>
        {all && <section>
          <div className="head">
            <h2>All open</h2>
            <div className="filters">
              {SEVERITIES.map((s) => (
                <button key={s} type="button" className={`chip sev-${s}${filter.severity === s ? " on" : ""}`} aria-pressed={filter.severity === s} onClick={() => toggle("severity", s)}>
                  {SEV[s]} {n[s]}
                </button>
              ))}
              <select aria-label="Watch" value={filter.watch || ""} onChange={(e) => toggle("watch", e.target.value || undefined)}>
                <option value="">All watches</option>
                {d.watches.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
              <input className="find" type="search" placeholder="Filter" aria-label="Filter findings" value={filter.q || ""}
                onChange={(e) => { setShown(PAGE); setFilter((f) => ({ ...f, q: e.target.value })); }} />
            </div>
          </div>
          {!found.length && <p className="empty">{d.findings.some((f) => f.status === "new") ? "Nothing matches." : "Nothing new."}</p>}
          <ul className="flist" aria-label="All open">
            {found.slice(0, shown).map((f) => (
              <li key={f.id}>
                <a href={`#/watches/${enc(f.id)}`} aria-current={f.id === findingId ? "true" : undefined}>
                  <span className={`sev sev-${f.severity}`} aria-label={SEV[f.severity]} />
                  <span className="t">{f.title}</span>
                  <span className="when m">{ago(f.last_seen)}</span>
                  <span className="s">{where(f)}</span>
                </a>
              </li>
            ))}
          </ul>
          {found.length > shown && <button type="button" className="btn more" onClick={() => setShown((s) => s + PAGE)}>Show {Math.min(PAGE, found.length - shown)} more of {found.length - shown}</button>}
        </section>}
        {fixing.length > 0 && (
          <section>
            <div className="head"><h2>Being fixed</h2><span className="count">{fixing.length}</span></div>
            <ul className="flist" aria-label="Being fixed">
              {fixing.map((f) => (
                <li key={f.id}>
                  <a href={findingWork(f) || `#/watches/${enc(f.id)}`}>
                    <span className={`sev sev-${f.severity}`} aria-label={SEV[f.severity]} />
                    <span className="t">{f.title}</span>
                    <span className="when m">{ago(f.status_at || f.last_seen)}</span>
                    <span className="s">An agent is on it. From {f.watch}.</span>
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}
        {!!d.later?.length && (
          <details className="closed">
            <summary>For later <span className="count">{d.later.length}</span></summary>
            <ul className="flist" aria-label="For later">
              {d.later.map((f) => (
                <li key={f.id} className="top">
                  <a href={`#/watches/${enc(f.id)}`} aria-current={f.id === findingId ? "true" : undefined}>
                    <span className={`sev sev-${f.severity}`} aria-label={SEV[f.severity]} />
                    <span className="t">{f.title}</span>
                    <span className="s">Back {whenText(f.later || 0, Date.now() / 1000)}</span>
                  </a>
                  <span className="row-acts">
                    <button type="button" className="btn" aria-label={`Bring back: ${f.title}`}
                      onClick={() => void api(`/api/findings/${enc(f.id)}/later`, { method: "POST", json: { until: null } }).then(refresh, (e) => setError(e instanceof Error ? e.message : String(e)))}>Bring back</button>
                  </span>
                </li>
              ))}
            </ul>
          </details>
        )}
        {!!d.closed?.length && (
          <details className="closed">
            <summary>Closed lately <span className="count">{d.closed_total ?? d.closed.length}</span></summary>
            <ul className="flist" aria-label="Closed lately">
              {d.closed.map((f) => (
                <li key={f.id}>
                  <a href={`#/watches/${enc(f.id)}`} aria-current={f.id === findingId ? "true" : undefined}>
                    <span className={`sev sev-${f.severity}`} aria-label={SEV[f.severity]} />
                    <span className="t">{f.title}</span>
                    <span className="when m">{ago(f.status_at)}</span>
                    <span className="s">{f.status === "dismissed" ? "You ignored it" : f.closed_why || "It stopped"}</span>
                  </a>
                </li>
              ))}
            </ul>
          </details>
        )}
        {following.length > 0 && (
          <details className="closed">
            <summary>Alerts and fixes neo is following <span className="count">{following.length}</span></summary>
            <ul className="flist" aria-label="Alerts and fixes neo is following">
              {following.map((l) => (
                <li key={l.key}>
                  <a href={rowHref(l.key, l.href)}>
                    <span className="sev" aria-hidden />
                    <span className="t">{l.title}</span>
                    <span className="when m">{l.elapsed}</span>
                    <span className="s">{l.line}</span>
                  </a>
                </li>
              ))}
            </ul>
          </details>
        )}
        <section>
          <div className="head">
            <h2>Watches</h2>
            <span className="note">Read-only checks on a schedule.</span>
            <button type="button" className="btn" onClick={() => setEditing(null)}>Add a watch</button>
          </div>
          <ul className="wlist">
            {d.watches.map((w) => {
              const lr = w.last_run;
              return (
                <li key={w.id} className="watch">
                  <button type="button" onClick={() => setEditing(w)}>
                    <span className={`lamp ${w.running ? "run" : !w.enabled ? "off" : lr?.status === "failed" || w.blind ? "bad" : "good"}`} aria-hidden />
                    <span className="t">{w.name}</span>
                    <span className="when m">{ago(lr?.created_at)}</span>
                    <span className="s">
                      {w.enabled ? `${EVERY[w.every] || `Every ${w.every} minutes`}, ${w.hours === "always" ? "all day" : "work hours"}` : "Off"}
                      {w.open ? `, ${w.open} open` : ""}. {w.running ? "Checking now…" : lr ? (lr.status === "failed" ? "The last check failed." : w.blind ? `It can't see its data. ${w.blind}` : lr.watch_summary || "") : "Not checked yet."}
                    </span>
                  </button>
                </li>
              );
            })}
            {(d.system || []).map((w) => <SystemRow key={w.id} w={w} refresh={poll.refresh} />)}
          </ul>
        </section>
      </div>
      {current && <FindingPane key={current.id} f={current} refresh={poll.refresh} />}
      {editing !== undefined && (
        <WatchEditor watch={editing} templates={d.templates} taken={d.watches.map((w) => w.name.toLowerCase())}
          onClose={() => setEditing(undefined)} onSaved={() => void poll.refresh()} />
      )}
    </div>
  );
}
