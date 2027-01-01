import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { Watch } from "../api/types";
import { Seg } from "../app/Seg";

const EVERY: [string, string][] = [["30", "30 min"], ["60", "1 hour"], ["120", "2 hours"], ["240", "4 hours"], ["360", "6 hours"], ["1440", "Daily"]];
const enc = encodeURIComponent;

// Add or edit a watch: a read-only check an agent runs on a schedule.
export function WatchEditor({ watch, templates, taken, onClose, onSaved }: {
  watch: Watch | null; templates: { name: string; instructions: string }[]; taken: string[];
  onClose: () => void; onSaved: () => void;
}) {
  const isNew = !watch;
  const [name, setName] = useState(watch?.name || "");
  const [what, setWhat] = useState(watch?.instructions || "");
  const [every, setEvery] = useState(String(watch?.every || 360));
  const [hours, setHours] = useState(watch?.hours || "work");
  const [enabled, setEnabled] = useState(watch ? (watch.enabled ? "on" : "off") : "on");
  const [busy, setBusy] = useState(false);
  const [armed, setArmed] = useState(false);
  const [error, setError] = useState<string>();
  useEffect(() => {
    if (!armed) return;
    const t = window.setTimeout(() => setArmed(false), 4000);
    return () => window.clearTimeout(t);
  }, [armed]);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(undefined);
    try { await fn(); onSaved(); onClose(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); setBusy(false); }
  };
  const save = () => run(async () => {
    const saved = await api<{ id: string }>("/api/watches", { method: "POST", json: {
      ...(watch ? { id: watch.id } : {}), name: name.trim(), instructions: what.trim(), every: Number(every), hours, enabled: enabled === "on",
    } });
    if (isNew) await api(`/api/watches/${enc(saved.id)}/run`, { method: "POST", json: {} });
  });
  const fresh = templates.filter((t) => !taken.includes(t.name.toLowerCase()));
  const lr = watch?.last_run;
  return (
    <>
      <div className="palette-overlay" onClick={onClose} />
      <div className="newtask" role="dialog" aria-modal="true" aria-label={isNew ? "Add a watch" : `Watch: ${watch.name}`}
        onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
        <h2>{isNew ? "Add a watch" : watch.name}</h2>
        {isNew && fresh.length > 0 && (
          <div className="chips start-from"><span>Start from</span>
            {fresh.map((t) => <button key={t.name} type="button" onClick={() => { setName(t.name); setWhat(t.instructions); }}>{t.name}</button>)}
          </div>
        )}
        <label><span>Name</span><input autoFocus value={name} maxLength={60} placeholder="Sentry, Stage errors, Slow queries…" onChange={(e) => setName(e.target.value)} /></label>
        <label><span>What to watch</span>
          <textarea rows={5} value={what} placeholder="What should it check, where, and what counts as a problem?" onChange={(e) => setWhat(e.target.value)} />
        </label>
        <p className="nt-hint">A watch only reads: Sentry, gcloud logs, kubectl, gh and git. It never changes anything.</p>
        <div className="nt-opts">
          <Seg label="How often" value={every} options={EVERY} onChange={setEvery} />
          <Seg label="When" value={hours} options={[["work", "Work hours"], ["always", "All day"]]} onChange={setHours} />
          {!isNew && <Seg label="Status" value={enabled} options={[["on", "On"], ["off", "Off"]]} onChange={setEnabled} />}
        </div>
        <p className="nt-hint">Work hours: Monday to Friday, 8:00 to 20:00.</p>
        {lr?.watch_summary && <div className="last-check"><b>Last check</b><p>{lr.watch_summary}</p></div>}
        {error && <p className="nt-error" role="alert">{error}</p>}
        <div className="nt-foot">
          {!isNew && (
            <>
              <button type="button" className={`btn${armed ? " danger" : ""}`} disabled={busy} style={{ marginRight: "auto" }}
                onClick={() => (armed ? run(() => api(`/api/watches/${enc(watch.id)}/delete`, { method: "POST", json: {} })) : setArmed(true))}>
                {armed ? "Click again to delete" : "Delete watch"}
              </button>
              {lr && <a className="btn" href={`#/run/${enc(lr.id)}`} onClick={onClose}>Open the last check</a>}
              <button type="button" className="btn" disabled={busy || watch.running}
                onClick={() => run(() => api(`/api/watches/${enc(watch.id)}/run`, { method: "POST", json: {} }))}>
                {watch.running ? "Checking now…" : "Check now"}
              </button>
            </>
          )}
          <button type="button" className="btn pri" disabled={busy || !name.trim() || !what.trim()} onClick={() => void save()}>
            {isNew ? "Add and check now" : "Save"}
          </button>
        </div>
      </div>
    </>
  );
}
