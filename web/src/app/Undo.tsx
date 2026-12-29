import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

export const UNDO_MS = 5000;

type Pending = { id: number; label: string; state: "waiting" | "sending" | "failed"; error?: string };
type Undo = { schedule: (label: string, run: () => Promise<unknown>, undone?: () => void) => void }; // undone: Undo was pressed

const Ctx = createContext<Undo>({ schedule: (_l, run) => void run() });
export const useUndo = () => useContext(Ctx);

// Every action from a number key or a quick fix waits a few seconds with an Undo before it is sent.
// Once it is sent, Undo is gone: the toast never offers to cancel something already on its way.
// Scheduling a second action sends the first one at once, so nothing is dropped silently.
export function UndoProvider({ children, delayMs = UNDO_MS }: { children: ReactNode; delayMs?: number }) {
  const [pending, setPending] = useState<Pending | null>(null);
  const [failures, setFailures] = useState<Pending[]>([]); // beside the pending one: a later action must not hide why an earlier one failed
  const timer = useRef<number>(undefined);
  const seq = useRef(0);
  const waiting = useRef<{ id: number; label: string; run: () => Promise<unknown>; undone?: () => void } | null>(null);

  const send = useCallback((job: { id: number; label: string; run: () => Promise<unknown> }) => {
    if (waiting.current?.id === job.id) waiting.current = null;
    setPending((p) => (p?.id === job.id ? { ...p, state: "sending" } : p));
    job.run().then(
      () => setPending((p) => (p?.id === job.id ? null : p)),
      (e) => {
        setPending((p) => (p?.id === job.id ? null : p));
        setFailures((f) => [...f, { id: job.id, label: job.label, state: "failed" as const, error: e instanceof Error ? e.message : String(e) }].slice(-3));
        window.setTimeout(() => setFailures((f) => f.filter((x) => x.id !== job.id)), 8000);
      },
    );
  }, []);

  const schedule = useCallback((label: string, run: () => Promise<unknown>, undone?: () => void) => {
    window.clearTimeout(timer.current);
    if (waiting.current) send(waiting.current);
    const job = { id: ++seq.current, label, run, undone };
    waiting.current = job;
    setPending({ id: job.id, label, state: "waiting" });
    timer.current = window.setTimeout(() => send(job), delayMs);
  }, [delayMs, send]);

  const cancel = () => {
    window.clearTimeout(timer.current);
    waiting.current?.undone?.();
    waiting.current = null;
    setPending(null);
  };

  useEffect(() => () => window.clearTimeout(timer.current), []);

  return (
    <Ctx.Provider value={{ schedule }}>
      {children}
      {failures.map((f, i) => (
        <div key={f.id} className="toast" role="alert" style={{ marginBottom: (failures.length - 1 - i + (pending ? 1 : 0)) * 56 }}>
          <span><b>{f.label}</b> did not work. {f.error}</span>
        </div>
      ))}
      {pending && (
        <div className="toast" role="status" aria-label="Undo">
          {pending.state === "sending" && <span><b>{pending.label}</b> Sending</span>}
          {pending.state === "waiting" && (
            <>
              <span><b>{pending.label}</b> in a moment</span>
              <button type="button" className="btn" onClick={cancel}>Undo</button>
            </>
          )}
        </div>
      )}
    </Ctx.Provider>
  );
}
