import { useState } from "react";
import { api } from "../api/client";
import type { HomeRow } from "../api/types";
import { useUndo } from "../app/Undo";
import { cleanTitle } from "../home/glance";

const enc = encodeURIComponent;
const post = (path: string, json: unknown = {}) => api<{ id?: string }>(path, { method: "POST", json });

// What you can do to an item besides its quick fix: close or mute an alert (every firing a merged row
// carries), or answer a Slack mention. Each waits a few seconds with an Undo, except handing a mention
// to Neo, which opens the run it starts.
export function ItemActions({ row, refresh }: { row: HomeRow; refresh: () => Promise<void> }) {
  const { schedule } = useUndo();
  const m = row.mention;
  const [draft, setDraft] = useState(m?.sent_text || m?.draft_reply || "");
  const [error, setError] = useState<string>();
  const name = cleanTitle(row.title);

  if (row.kind === "loop") {
    const ids = row.loop_ids?.length ? row.loop_ids : row.loop?.id ? [row.loop.id] : [];
    const each = (action: "close" | "mute", label: string) => () =>
      schedule(`${label}: ${name}`, async () => {
        for (const id of ids) await post(`/api/loops/${enc(id)}/${action}`);
        void refresh();
      });
    if (!ids.length) return null;
    return (
      <div className="item-acts">
        <button type="button" className="btn" onClick={each("close", "Close")} title="Nothing more needed here. It reopens if it fires again.">Close</button>
        <button type="button" className="btn" onClick={each("mute", "Mute")} title="Stop telling me about this one">Mute</button>
      </div>
    );
  }
  if (row.kind === "mention" && m) {
    const hasDraft = !!(m.draft_reply || m.sent_text);
    const neo = async () => {
      setError(undefined);
      try {
        const r = await post(`/api/mentions/${enc(m.id)}/neo`);
        if (r.id) location.hash = `#/run/${enc(r.id)}`;
        else void refresh();
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      }
    };
    return (
      <div className="item-acts mention">
        {hasDraft && <textarea aria-label="Reply as you" rows={3} value={draft} onChange={(e) => setDraft(e.target.value)} />}
        {m.neo_task && <p className="neo-can"><b>Neo can:</b> {m.neo_task}</p>}
        <div className="row">
          {hasDraft && (
            <button type="button" className="btn pri" disabled={!draft.trim()}
              onClick={() => schedule(`Send as you: ${name}`, async () => { await post(`/api/mentions/${enc(m.id)}/send`, { text: draft }); void refresh(); })}>
              Send as you
            </button>
          )}
          {m.neo_task && <button type="button" className={`btn${hasDraft ? "" : " pri"}`} onClick={() => void neo()}>Let Neo do it</button>}
          <button type="button" className="btn"
            onClick={() => schedule(`Dismiss: ${name}`, async () => { await post(`/api/mentions/${enc(m.id)}/dismiss`); void refresh(); })}>
            Dismiss
          </button>
        </div>
        {error && <p className="nt-error" role="alert">Couldn't hand it to Neo: {error}</p>}
      </div>
    );
  }
  return null;
}
