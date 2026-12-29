import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { Overview } from "../api/types";
import { AttachButton, AttachedFiles, DropAnywhere, pasteFiles } from "../attach/Attach";
import { useAttachments, withFiles } from "../attach/uploads";
import { routeHref } from "../app/router";
import { Seg } from "../app/Seg";
import "./newtask.css";

export const OPEN_NEW_TASK = "neo:new-task";
// What to start with, e.g. from a watch's finding: its task, where it happened, and its id so Neo links them.
export type Prefill = { prompt?: string; cwd?: string; where?: "folder" | "branch"; finding?: string };
export const openNewTask = (prefill?: Prefill) =>
  window.dispatchEvent(new CustomEvent(OPEN_NEW_TASK, { detail: prefill }));

type Engine = "claude" | "codex";
type How = "live" | "headless";
type Where = "folder" | "branch";
type Choices = { engine?: Engine; how?: How; where?: Where; cwd?: string };
const SAVED = "neo.v2.newtask";
const RUN_DIR = /\/slack-claude-bot\/runs\//; // Neo's own run folders are not places to start work

export function recentFolders(o?: Overview): string[] {
  const all = [...(o?.agents || []).map((a) => a.cwd), ...(o?.runs || []).map((r) => r.cwd)];
  return [...new Set(all.filter((c): c is string => !!c && !RUN_DIR.test(c)))].slice(0, 6);
}

const load = (): Choices => {
  try { return JSON.parse(localStorage.getItem(SAVED) || "{}"); } catch { return {}; }
};

// The folder once you stop typing it: files follow it to its account, not to every letter.
function useSettled(value: string): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setSettled(value), 600);
    return () => window.clearTimeout(t);
  }, [value]);
  return settled;
}

// Start a task: a live agent in a terminal you can take over, or a run that goes to completion in the
// background. The same calls as the classic dashboard (/api/live, /api/runs). A teammate's tasks always
// run in the background in their own account.
export function NewTask({ overview }: { overview?: Overview }) {
  const [open, setOpen] = useState(false);
  const owner = overview?.viewer?.owner !== false;
  const folders = recentFolders(overview);
  const saved = load();
  const [engine, setEngine] = useState<Engine>(saved.engine || (overview?.default_engine as Engine) || "claude");
  const [how, setHow] = useState<How>(saved.how || "live");
  const [where, setWhere] = useState<Where>(saved.where || "folder");
  const [cwd, setCwd] = useState(saved.cwd || "");
  const [task, setTask] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [finding, setFinding] = useState<string>();
  const box = useRef<HTMLTextAreaElement>(null);
  const settled = useSettled(cwd.trim());
  const files = useAttachments({ cwd: settled });

  useEffect(() => {
    const on = (e: Event) => {
      const s = load();
      const p = (e as CustomEvent<Prefill | undefined>).detail;
      setEngine(s.engine || (overview?.default_engine as Engine) || "claude");
      setHow(s.how || "live");
      setWhere(p?.where || s.where || "folder");
      setCwd(p?.cwd || s.cwd || recentFolders(overview)[0] || "");
      if (p?.prompt) setTask(p.prompt);
      setFinding(p?.finding);
      setError(undefined);
      setOpen(true);
    };
    window.addEventListener(OPEN_NEW_TASK, on);
    return () => window.removeEventListener(OPEN_NEW_TASK, on);
  }, [overview]);
  useEffect(() => { if (open) box.current?.focus(); }, [open]);
  const firstFolder = folders[0];
  useEffect(() => { // opened before your sessions loaded: fill the folder once they do, unless you typed one
    if (open && firstFolder) setCwd((c) => c || firstFolder);
  }, [open, firstFolder]);
  useEffect(() => {
    if (open && !finding) localStorage.setItem(SAVED, JSON.stringify({ engine, how, where, cwd })); // a finding's folder is not your choice
  }, [open, engine, how, where, cwd, finding]);

  if (!open) return null;
  const live = owner && how === "live";
  const ready = (!!task.trim() || files.ready.length > 0) && !files.busy && !files.failed && (!files.items.length || settled === cwd.trim()) && (!owner || !!cwd.trim()) && !busy;
  const close = () => { setOpen(false); setBusy(false); };

  const start = async () => {
    if (!ready) return;
    setBusy(true);
    setError(undefined);
    const payload = { engine, prompt: withFiles(task.trim(), files.ready), mode: "full", ...(finding ? { finding } : {}), ...(owner ? { cwd: cwd.trim(), branch: where === "branch" } : { branch: false }) };
    try {
      if (live) {
        const r = await api<{ session: string; pane_id: string }>("/api/live", { method: "POST", json: payload });
        location.hash = routeHref({ name: "agent", session: r.session, pane: r.pane_id });
      } else {
        const r = await api<{ id: string }>("/api/runs", { method: "POST", json: payload });
        location.hash = routeHref({ name: "run", id: r.id });
      }
      setTask("");
      files.clear();
      close();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  return (
    <>
      <div className="palette-overlay" onClick={close} />
      <div className="newtask" role="dialog" aria-modal="true" aria-label="New task" data-modal-open
        onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } }}>
        <h2>New task</h2>
        <label className="nt-task">
          <span>Task</span>
          <textarea ref={box} value={task} rows={4} placeholder="What should the agent do?" onChange={(e) => setTask(e.target.value)} onPaste={busy ? undefined : pasteFiles(files)}
            onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void start(); } }} />
        </label>
        {!busy && <DropAnywhere files={files} modal />}
        <AttachedFiles files={files} />
        {owner && (
          <label className="nt-folder">
            <span>Folder</span>
            <input value={cwd} onChange={(e) => setCwd(e.target.value)} spellCheck={false} autoCapitalize="off" autoComplete="off" />
            {folders.length > 1 && (
              <div className="chips">
                {folders.map((f) => (
                  <button key={f} type="button" className={f === cwd ? "on" : ""} onClick={() => setCwd(f)}>{f.split("/").filter(Boolean).pop()}</button>
                ))}
              </div>
            )}
          </label>
        )}
        <div className="nt-opts">
          <Seg label="Agent" value={engine} options={[["claude", "Claude"], ["codex", "Codex"]]} onChange={setEngine} />
          {owner && <Seg label="How it runs" value={how} options={[["live", "Live"], ["headless", "In the background"]]} onChange={setHow} />}
          {owner && <Seg label="Where" value={where} options={[["folder", "In the folder"], ["branch", "On a new branch"]]} onChange={setWhere} />}
        </div>
        <p className="nt-hint">
          {live ? "Runs in a terminal you can take over, and asks before risky steps." : "Runs to completion without stopping for approvals."}
          {owner && where === "branch" && " Starts a fresh branch off main in its own worktree."}
        </p>
        {owner && !cwd.trim() && <p className="nt-need">{overview ? "Enter the folder to work in." : "Loading your folders…"}</p>}
        {error && <p className="nt-error" role="alert">Couldn't start: {error}</p>}
        <div className="nt-foot">
          <span className="nt-attach"><AttachButton files={files} disabled={busy} /></span>
          <button type="button" className="btn" onClick={close}>Cancel</button>
          <button type="button" className="btn pri" disabled={!ready} onClick={() => void start()}>
            {busy ? "Starting…" : files.busy ? "Uploading…" : "Start task"}
          </button>
          <kbd className="nt-kbd">⌘↵</kbd>
        </div>
      </div>
    </>
  );
}
