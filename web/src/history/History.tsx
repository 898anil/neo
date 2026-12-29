import { useState } from "react";
import { api } from "../api/client";
import type { PastRow, PastSearch } from "../api/types";
import { usePoll } from "../api/usePoll";
import "./history.css";

const NEO_OWN = /^\/tmp\/neo-|\/slack-claude-bot\/runs\//; // Neo's digests and its own runs, not your conversations
function ago(t: number) {
  const s = Math.max(0, Date.now() / 1000 - t);
  return s < 3600 ? `${Math.max(1, Math.round(s / 60))}m` : s < 86400 ? `${Math.round(s / 3600)}h` : `${Math.round(s / 86400)}d`;
}

// Every Claude and Codex conversation on this machine, newest first, with search. Opening one shows it;
// writing in it reopens it as a live agent.
export function History({ owner = true }: { owner?: boolean }) {
  const recent = usePoll<PastSearch>("/api/sessions", 60000);
  const [q, setQ] = useState("");
  const [searched, setSearched] = useState<{ q: string; data?: PastSearch; error?: string }>();
  const [own, setOwn] = useState(false);
  // "Show older" pages back from the polled first page with /api/sessions?before=<next_before>.
  const [older, setOlder] = useState<{ rows: PastRow[]; next?: number | null; busy?: boolean; error?: string }>({ rows: [] });
  const cursor = older.next === undefined ? recent.data?.next_before : older.next;
  const showOlder = async () => {
    if (older.busy || cursor == null) return;
    setOlder((o) => ({ ...o, busy: true, error: undefined }));
    try {
      const page = await api<PastSearch>(`/api/sessions?before=${encodeURIComponent(String(cursor))}`);
      setOlder((o) => ({ rows: [...o.rows, ...page.results], next: page.next_before ?? null }));
    } catch (e) {
      setOlder((o) => ({ ...o, busy: false, error: e instanceof Error ? e.message : String(e) }));
    }
  };
  const run = async () => {
    const term = q.trim();
    if (!term) { setSearched(undefined); return; }
    setSearched({ q: term });
    try {
      setSearched({ q: term, data: await api<PastSearch>(`/api/sessions?q=${encodeURIComponent(term)}`) });
    } catch (e) {
      setSearched({ q: term, error: e instanceof Error ? e.message : String(e) });
    }
  };
  const data = searched ? searched.data : recent.data;
  const listed = searched ? data?.results || [] : [...(data?.results || []), ...older.rows];
  const paths = new Set<string>();
  const rows = listed.filter((r: PastRow) => (own || !NEO_OWN.test(r.cwd || "")) && !paths.has(r.path) && !!paths.add(r.path));
  return (
    <div className="history">
      <h1>History</h1>
      {owner && (
        <input className="search" type="search" aria-label="Search every agent conversation" placeholder="Search every agent conversation, then Enter"
          value={q} onChange={(e) => { setQ(e.target.value); if (!e.target.value) setSearched(undefined); }}
          onKeyDown={(e) => { if (e.key === "Enter") void run(); }} />
      )}
      <div className="bar">
        <h2>{searched ? (searched.data ? (rows.length ? `Conversations mentioning “${searched.q}”` : `Nothing found for “${searched.q}”`) : searched.error ? "" : `Searching for “${searched.q}”…`) : "Recent conversations"}</h2>
        <label className="own"><input type="checkbox" checked={own} onChange={(e) => setOwn(e.target.checked)} /> Include Neo's own sessions</label>
      </div>
      {searched?.error && <p className="nt-error" role="alert">Couldn't search: {searched.error}</p>}
      {!data && !searched && <p className="loading">Loading…</p>}
      <ul className="past" aria-label="Conversations">
        {rows.map((r) => {
          const hit = r.hits?.[0];
          return (
            <li key={r.path}>
              <a href={`#/past/${encodeURIComponent(r.path)}`}>
                <span className={`eng ${r.engine}`} aria-label={r.engine} />
                <span className="t">{r.title || "(untitled)"}</span>
                <span className="when m">{ago(r.mtime)}</span>
                <span className="s">{r.repo || "(no folder)"}, {r.engine}</span>
                {hit && <span className="hit">{hit.who === "you" ? "You: " : ""}{hit.text}</span>}
              </a>
            </li>
          );
        })}
      </ul>
      {!searched && recent.data && (cursor != null
        ? <button type="button" className="btn more" disabled={older.busy} onClick={() => void showOlder()}>{older.busy ? "Loading…" : "Show older"}</button>
        : older.next === null && <p className="note">That's everything.</p>)}
      {older.error && <p className="nt-error" role="alert">Couldn't load older conversations: {older.error}</p>}
      {searched?.data && searched.data.searched < searched.data.total && (
        <p className="note">Searched the {searched.data.searched.toLocaleString("en-US")} most recent of {searched.data.total.toLocaleString("en-US")} sessions.</p>
      )}
    </div>
  );
}
