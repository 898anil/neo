import { useState } from "react";
import { api } from "../api/client";
import type { MemoryData, Proposal, Review } from "../api/types";
import { usePoll } from "../api/usePoll";
import "./memory.css";

const LABEL: Record<string, string> = { "me.md": "What you told me", personal: "Your personal memory", "team.md": "Shared team rules", "lessons.md": "Shared lessons from mistakes" };
const label = (name: string) =>
  LABEL[name] || (name.startsWith("repos/") ? `Shared notes: ${name.replace(/^repos\//, "").replace(/\.md$/, "")}` : `In ${name.replace(/\.md$/, "")}`);
const KIND: Record<string, string> = { rule: "Rule", lesson: "Lesson", owner_action: "Needs you", merge: "Tidy memory" };
const SHOW = 30;

function ReviewSection({ rv, applied }: { rv: Review; applied: (r: Review) => void }) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; bad?: boolean }>();
  const open = rv.proposals.filter((p) => !p.applied && p.kind !== "owner_action");
  const apply = async (which: number[]) => {
    setBusy(true);
    setNote(undefined);
    try {
      const r = await api<{ results: { n: number; message: string }[]; review: Review }>("/api/memory/apply", { method: "POST", json: { review: rv.id, which } });
      const done = r.results.filter((x) => !/^(already|no such|only you)/.test(x.message)).length;
      setNote({ text: r.results.length === 1 ? r.results[0].message : `Applied ${done} of ${r.results.length}.` });
      applied(r.review);
    } catch (e) {
      setNote({ text: e instanceof Error ? e.message : String(e), bad: true });
    } finally {
      setBusy(false);
    }
  };
  const counts = Object.entries(rv.buckets || {}).map(([k, v]) => `${v} ${k}`).join(", ");
  const title = `Autonomy review, ${rv.date}`;
  const card = (p: Proposal) => (
    <div key={p.n} className="proposal">
      <div className="kind m">{p.n}. {KIND[p.kind] || p.kind}{p.repo ? ` · ${p.repo}` : ""}</div>
      <div>{p.kind === "merge" ? `Drop ${p.text.replace(/^drop /, "")}` : p.text}</div>
      {p.why && <p className="why">{p.why}</p>}
      {p.kind === "merge" && p.merges && (
        <details><summary>What it deletes</summary>
          {p.merges.map((m, i) => <div key={i}><div className="kept">{m.file}: keeps “{m.text}”</div><ul>{m.drop.map((x, j) => <li key={j}>{x}</li>)}</ul></div>)}
        </details>
      )}
      <div className="act">
        {p.applied ? <span className="done">Applied</span>
          : p.kind === "owner_action" ? <span className="you">Only you can do this one</span>
          : <button type="button" className="btn pri" disabled={busy} onClick={() => void apply([p.n])}>Apply</button>}
      </div>
    </div>
  );
  return (
    <section role="region" aria-label={title} className="review">
      <h2>{title}</h2>
      <p className="sub">You stepped in {rv.stepped} time{rv.stepped === 1 ? "" : "s"} across {rv.runs} run{rv.runs === 1 ? "" : "s"}.
        {counts && ` ${counts}.`}{rv.failed ? ` ${rv.failed} failed.` : ""}{rv.posted ? " Also in Slack." : ""}</p>
      {rv.proposals.length ? rv.proposals.map(card) : <p className="empty">No proposals in this review.</p>}
      {open.length > 1 && <button type="button" className="btn" disabled={busy} onClick={() => void apply(open.map((p) => p.n))}>Apply all {open.length}</button>}
      {note && <p className={note.bad ? "nt-error" : "ok"} role={note.bad ? "alert" : "status"}>{note.text}</p>}
    </section>
  );
}

// What Neo learned from mistakes and from what you told it, and the nightly review's proposals.
export function Memory() {
  const poll = usePoll<MemoryData>("/api/memory", 60000);
  const [review, setReview] = useState<Review>();
  const [q, setQ] = useState("");
  const [more, setMore] = useState<Record<string, boolean>>({});
  const m = poll.data;
  if (!m) return <div className="memory"><h1>Memory</h1><p className="loading">{poll.error ? `Couldn't load memory: ${poll.error.message}` : "Loading…"}</p></div>;
  const needle = q.trim().toLowerCase();
  const files = m.files
    .map((f) => ({ ...f, entries: f.entries.slice().reverse().filter((e) => !needle || e.text.toLowerCase().includes(needle)) }))
    .filter((f) => f.entries.length);
  const total = m.files.reduce((n, f) => n + f.entries.length, 0);
  const rv = review || m.review;
  return (
    <div className="memory">
      <h1>Memory</h1>
      <p className="sub">{total ? `${total.toLocaleString("en-US")} things Neo remembers, newest first.` : "Nothing yet. Neo learns from mistakes in your sessions and from what you tell it (@neo remember …)."}</p>
      {rv && <ReviewSection rv={rv} applied={setReview} />}
      {total > 0 && <input className="search" type="search" aria-label="Filter memory" placeholder="Filter" value={q} onChange={(e) => setQ(e.target.value)} />}
      {needle && !files.length && <p className="empty">Nothing matches.</p>}
      {files.map((f) => {
        const all = more[f.name] || !!needle;
        return (
          <section key={f.name} role="region" aria-label={label(f.name)}>
            <h2>{label(f.name)} <span className="count">{f.entries.length}</span></h2>
            <ul>{(all ? f.entries : f.entries.slice(0, SHOW)).map((e, i) => <li key={i}>{e.text}</li>)}</ul>
            {!all && f.entries.length > SHOW && (
              <button type="button" className="btn" onClick={() => setMore((s) => ({ ...s, [f.name]: true }))}>Show all {f.entries.length}</button>
            )}
          </section>
        );
      })}
      {m.dir && <p className="note">Stored as Markdown in {m.dir}</p>}
    </div>
  );
}
