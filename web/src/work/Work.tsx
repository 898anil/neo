import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { PullRequest, WorkData } from "../api/types";
import { usePoll } from "../api/usePoll";
import { toEpoch } from "../sessions/list";
import "./work.css";

const CI: Record<string, [string, string]> = {
  SUCCESS: ["CI passed", "good"], FAILURE: ["CI failing", "bad"], ERROR: ["CI failing", "bad"],
  PENDING: ["CI running", ""], EXPECTED: ["CI waiting", ""],
};
const failing = (p: PullRequest) => p.ci === "FAILURE" || p.ci === "ERROR";
const ready = (p: PullRequest) => p.review === "APPROVED" && p.ci === "SUCCESS" && !p.draft;
const rank = (p: PullRequest) => (failing(p) ? 0 : ready(p) ? 1 : p.draft ? 3 : 2);
export const orderPrs = (prs: PullRequest[]) => [...prs].sort((a, b) => rank(a) - rank(b) || toEpoch(b.updated_at) - toEpoch(a.updated_at));

function ago(iso?: string) {
  const s = Math.max(0, Date.now() / 1000 - toEpoch(iso));
  if (!iso) return "";
  return s < 3600 ? `${Math.max(1, Math.round(s / 60))}m` : s < 86400 ? `${Math.round(s / 3600)}h` : `${Math.round(s / 86400)}d`;
}

function Panel({ pr, who, mayMerge, refresh }: { pr: PullRequest; who: string; mayMerge: boolean; refresh: () => Promise<void> }) {
  const [busy, setBusy] = useState<string>();
  const [armed, setArmed] = useState(false);
  const [error, setError] = useState<string>();
  useEffect(() => {
    if (!armed) return;
    const t = window.setTimeout(() => setArmed(false), 4000);
    return () => window.clearTimeout(t);
  }, [armed]);
  const ref = { repo: pr.repo, number: pr.number };
  const run = (label: string, fn: () => Promise<void>) => async () => {
    setBusy(label);
    setError(undefined);
    try { await fn(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(undefined); }
  };
  const fix = run("fix", async () => {
    const r = await api<{ session?: string; pane_id?: string; run_id?: string }>("/api/work/fix", { method: "POST", json: ref });
    location.hash = r.session && r.pane_id ? `#/agent/${encodeURIComponent(r.session)}/${encodeURIComponent(r.pane_id)}` : `#/run/${encodeURIComponent(r.run_id || "")}`;
  });
  const review = run("review", async () => {
    const r = await api<{ run_id: string }>("/api/work/review", { method: "POST", json: ref });
    location.hash = `#/run/${encodeURIComponent(r.run_id)}`;
  });
  const merge = () => {
    if (!armed) { setArmed(true); return; }
    void run("merge", async () => { await api("/api/work/merge", { method: "POST", json: ref }); await refresh(); })();
  };
  return (
    <div className="pr-panel" role="region" aria-label={pr.title}>
      <p className="meta">{pr.repo} #{pr.number}{pr.branch ? ` from ${pr.branch}` : ""}. {CI[pr.ci || ""]?.[0] || "No CI"}
        {pr.review === "APPROVED" ? ", approved" : pr.review === "CHANGES_REQUESTED" ? ", changes requested" : ""}.</p>
      <div className="acts">
        {failing(pr) && <button type="button" className="btn pri" disabled={!!busy} onClick={fix}>{busy === "fix" ? "Starting…" : `Fix CI with ${who}`}</button>}
        {mayMerge && ready(pr) && (
          <button type="button" className={`btn ${armed ? "danger" : "pri"}`} disabled={!!busy} onClick={merge}>
            {busy === "merge" ? "Merging…" : armed ? "Click again to squash-merge" : "Merge"}
          </button>
        )}
        <button type="button" className="btn" disabled={!!busy} onClick={review}>{busy === "review" ? "Starting…" : `Review with ${who}`}</button>
        <a className="btn" href={pr.url} target="_blank" rel="noreferrer">Open on GitHub</a>
      </div>
      {error && <p className="nt-error" role="alert">{error}</p>}
    </div>
  );
}

// Your open pull requests from GitHub, the ones that need you first. Selecting one shows what Neo can do.
export function Work({ engine, mayMerge }: { engine?: string; mayMerge: boolean }) {
  const poll = usePoll<WorkData>("/api/work", 60000);
  const [open, setOpen] = useState<string>();
  const w = poll.data;
  const who = engine === "codex" ? "Codex" : "Claude";
  if (!w) return <div className="work"><h1>Pull requests</h1><p className="loading">Loading your pull requests…</p></div>;
  const prs = orderPrs(w.mine || []);
  const bits = [
    prs.filter(failing).length && `${prs.filter(failing).length} failing CI`,
    prs.filter(ready).length && `${prs.filter(ready).length} ready to merge`,
  ].filter(Boolean);
  return (
    <div className="work">
      <h1>Pull requests</h1>
      {bits.length > 0 && <p className="sum">{bits.join(", ")}.</p>}
      {w.error && <p className="nt-error">Couldn't refresh from GitHub: {w.error}</p>}
      {!prs.length && <p className="empty">You have no open pull requests.</p>}
      <ul className="prs">
        {prs.map((p) => {
          const key = `${p.repo}#${p.number}`;
          const [ci, tone] = CI[p.ci || ""] || ["", ""];
          return (
            <li key={key} className={open === key ? "open" : ""}>
              <button type="button" className="pr-row" aria-expanded={open === key} onClick={() => setOpen(open === key ? undefined : key)}>
                <span className={`lamp ${tone}`} aria-hidden />
                <span className="t">{p.title}</span>
                <span className="tags">
                  {ci && <span className={`tag ${tone}`}>{ci}</span>}
                  {p.review === "APPROVED" && <span className="tag good">Approved</span>}
                  {p.review === "CHANGES_REQUESTED" && <span className="tag warn">Changes requested</span>}
                  {p.draft && <span className="tag">Draft</span>}
                </span>
                <span className="s m">{p.repo_name} #{p.number}{typeof p.size === "number" ? `, ${p.size} lines` : ""}</span>
                <span className="when m">{ago(p.updated_at)}</span>
              </button>
              {open === key && <Panel pr={p} who={who} mayMerge={mayMerge} refresh={poll.refresh} />}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
