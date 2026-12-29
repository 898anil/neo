import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { DigestData, DigestStatus } from "../api/types";
import { elapsed } from "../home/glance";

const STATE: Record<DigestData["state"], string> = {
  working: "Working", needs_you: "Waiting on you", blocked: "Blocked", done: "Done", failed: "Failed", stopped: "Stopped",
};
const MARK: Record<DigestData["plan"][number]["status"], string> = { done: "✓", doing: "●", todo: "○", failed: "✕", skipped: "–" };
const CHECK: Record<DigestData["checks"][number]["status"], string> = { pass: "passed", fail: "failed", pending: "running", none: "" };
// The model sometimes writes "Nothing now" instead of leaving needs_you empty.
const needsNothing = (s: string) => /^\s*(nothing|none|no action|n\/a)\b/i.test(s);
const safeUrl = (u: string) => (/^https?:\/\//i.test(u) ? u : undefined);

export function DigestView({ data: d }: { data: DigestData }) {
  const done = d.plan.filter((p) => p.status === "done").length;
  return (
    <section className={`digest st-${d.state}`} aria-label="Summary">
      <div className="dg-top">
        <span className={`dg-state st-${d.state}`}>{STATE[d.state] || d.state}</span>
        {d.state_note && <span className="dg-note">{d.state_note}</span>}
      </div>
      <h2 className="dg-head">{d.outcome_headline || d.intent}</h2>
      {d.outcome_headline && d.intent && <p className="dg-intent">{d.intent}</p>}
      {d.needs_you && !needsNothing(d.needs_you) && (
        <div className="dg-needs"><b>Needs you</b><span>{d.needs_you}</span></div>
      )}
      {d.plan.length > 0 && (
        <div className="dg-plan">
          <div className="dg-label">Plan <span>{done} of {d.plan.length} done</span></div>
          <ol className="plan">
            {d.plan.map((p, i) => (
              <li key={i} data-status={p.status}>
                <span className="mk" aria-label={p.status}>{MARK[p.status]}</span>
                <span className="sp">{p.step}</span>
                {p.note && <span className="nt">{p.note}</span>}
              </li>
            ))}
          </ol>
        </div>
      )}
      {(d.numbers.length > 0 || d.checks.length > 0) && (
        <div className="dg-facts">
          {d.numbers.map((n, i) => (
            <div key={`n${i}`} className={`dg-num t-${n.tone}`}><b className="num">{n.value}</b><span>{n.label}</span></div>
          ))}
          {d.checks.map((c, i) => (
            <div key={`c${i}`} className={`dg-check c-${c.status}`}>
              {safeUrl(c.url) ? <a href={safeUrl(c.url)} target="_blank" rel="noreferrer">{c.label}</a> : <span>{c.label}</span>}
              {CHECK[c.status] && <em>{CHECK[c.status]}</em>}
            </div>
          ))}
        </div>
      )}
      {d.next && <p className="dg-next"><b>Next</b> {d.next}</p>}
      {d.evidence.length > 0 && (
        <ul className="dg-links">
          {d.evidence.map((e, i) => (
            <li key={`e${i}`}>{safeUrl(e.url) ? <a href={safeUrl(e.url)} target="_blank" rel="noreferrer">{e.label}</a> : e.label}</li>
          ))}
        </ul>
      )}
      {d.changes.length > 0 && (
        <details className="dg-files">
          <summary>{d.changes.length} {d.changes.length === 1 ? "file" : "files"} changed</summary>
          <ul>
            {d.changes.map((c, i) => (
              <li key={i} className="m">{c.path}{c.added != null && <span className="add"> +{c.added}</span>}{c.removed != null && <span className="rm"> −{c.removed}</span>}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

// Kept across screens, so going back to a session shows its summary at once.
const memo = new Map<string, DigestStatus>();

// `waitMs`: ask only after staying this long. Asking can start a new summary, so stepping past ten items must not start ten.
export function useDigest(key?: string, waitMs = 0) {
  const [state, setState] = useState<DigestStatus | undefined>(() => (key ? memo.get(key) : undefined));
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!key) return;
    let alive = true;
    let timer = 0;
    const load = async () => {
      try {
        const r = await api<DigestStatus>(`/api/digest?key=${encodeURIComponent(key)}`);
        if (!alive) return;
        memo.set(key, r);
        setState(r);
        timer = window.setTimeout(load, r.status === "writing" || r.writing ? 5000 : 60000);
      } catch {
        if (alive) timer = window.setTimeout(load, 30000);
      }
    };
    if (waitMs) timer = window.setTimeout(load, waitMs);
    else void load();
    return () => { alive = false; window.clearTimeout(timer); };
  }, [key, tick, waitMs]);
  const refresh = useCallback(async () => {
    if (!key) return;
    setState((s) => ({ ...(s || { status: "writing" }), writing: true }));
    await api(`/api/digest/refresh`, { method: "POST", json: { key } }).catch(() => undefined);
    setTick((t) => t + 1);
  }, [key]);
  return { state, refresh };
}

export function DigestPanel({ state, refresh }: ReturnType<typeof useDigest>) {
  if (!state || state.skipped) return null;
  if (state.status !== "ready" || !state.data) {
    if (state.status === "writing" || state.writing) return <p className="dg-wait">Writing a summary of this session…</p>;
    return (
      <p className="dg-wait">
        {state.failed ? "Couldn't write a summary." : "No summary yet."}{" "}
        <button type="button" className="link" onClick={refresh}>{state.failed ? "Retry" : "Write one"}</button>
      </p>
    );
  }
  return (
    <>
      <DigestView data={state.data} />
      <p className="dg-foot">
        {state.writing ? "Updating the summary…" : `Summary from ${state.made_at ? elapsed(Math.max(0, Date.now() / 1000 - state.made_at)) : "earlier"}${state.made_at && Date.now() / 1000 - state.made_at >= 60 ? " ago" : ""}.`}{" "}
        {!state.writing && <button type="button" className="link" onClick={refresh}>Refresh</button>}
      </p>
    </>
  );
}
