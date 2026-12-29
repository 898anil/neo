import { useState } from "react";

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

// Rename in place: the title becomes a box; Enter saves, Escape keeps the old name.
// `required`: a task needs a name. An agent may be cleared back to its own title.
export function Rename({ title, save, required }: { title: string; save: (name: string) => Promise<unknown>; required?: boolean }) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(title);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  if (!editing) {
    return <button type="button" className="btn" onClick={() => { setName(title); setError(undefined); setEditing(true); }}>Rename</button>;
  }
  const ok = !busy && (!required || !!name.trim());
  const commit = async () => {
    if (!ok) return;
    if (name.trim() === title.trim()) { setEditing(false); return; }
    setBusy(true);
    try {
      await save(name.trim());
      setEditing(false);
    } catch (e) {
      setError(msg(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <span className="rename">
      <input aria-label="Name" autoFocus value={name} onChange={(e) => setName(e.target.value)} spellCheck={false}
        placeholder={required ? "" : "Empty: use its own title"}
        onKeyDown={(e) => {
          if (e.key === "Enter") { e.preventDefault(); void commit(); }
          if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setEditing(false); }
        }} />
      <button type="button" className="btn pri" disabled={!ok} onClick={() => void commit()}>Save</button>
      {error && <span className="nt-error" role="alert">Couldn't rename: {error}</span>}
    </span>
  );
}

// Closing a live session stops the agent and closes its terminal, so it asks first.
export function CloseSession({ working, close }: { working?: boolean; close: () => Promise<unknown> }) {
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string>();
  if (!asking) return <button type="button" className="btn" onClick={() => setAsking(true)}>Close session</button>;
  return (
    <span className="confirm" role="group" aria-label="Close this session?">
      <span>{working ? "It is still working. " : ""}Closing stops the agent and closes its terminal.</span>
      <button type="button" className="btn danger" onClick={() => close().catch((e) => setError(msg(e)))}>Close it</button>
      <button type="button" className="btn" onClick={() => { setAsking(false); setError(undefined); }}>Keep it</button>
      {error && <span className="nt-error" role="alert">Couldn't close: {error}</span>}
    </span>
  );
}
