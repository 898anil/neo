import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { PastDetail } from "../api/types";
import { cleanTitle } from "../home/glance";
import { Composer } from "../session/Composer";
import { Log } from "../session/Log";
import "../session/session.css";

// A finished conversation from History. Writing in it reopens it as a live agent with your message.
export function PastSession({ path }: { path: string }) {
  const [d, setD] = useState<PastDetail>();
  const [error, setError] = useState<string>();
  const [sendError, setSendError] = useState<string>();
  useEffect(() => {
    api<PastDetail>(`/api/session?path=${encodeURIComponent(path)}`).then(setD, (e) => setError(e instanceof Error ? e.message : String(e)));
  }, [path]);
  if (error) return <div className="ended"><p className="endtitle">Can't open this conversation.</p><p>{error}. <a href="#/history">Back to History</a>.</p></div>;
  if (!d) return <p className="loading">Opening the conversation…</p>;
  const resume = (prompt: string) => {
    setSendError(undefined);
    api<{ session: string; pane_id: string }>("/api/session/resume", { method: "POST", json: { path, prompt } }).then(
      (r) => { location.hash = `#/agent/${encodeURIComponent(r.session)}/${encodeURIComponent(r.pane_id)}`; },
      (e) => setSendError(e instanceof Error ? e.message : String(e)),
    );
  };
  return (
    <div className="session">
      <div className="convo">
        <div className="convo-inner">
          <div className="path m">{d.repo || "(no folder)"} / {d.engine}</div>
          <h1>{cleanTitle(d.title || "Conversation")}</h1>
          <div className="statusline"><span>finished</span></div>
          <Log events={d.events} outbox={[]} onRetry={() => {}} working={false} />
        </div>
      </div>
      <div className="composer-wrap">
        {sendError && <p className="nt-error" role="alert">Couldn't reopen it: {sendError}</p>}
        <Composer target={{ here: true }} onSend={resume} placeholder="Continue this conversation (reopens it as a live agent)" />
      </div>
      <aside className="side">
        <div className="facts">
          <div><span>Engine</span><b>{d.engine}</b></div>
          {d.cwd && <div><span>Folder</span><b>{d.cwd}</b></div>}
          <div><span>Last active</span><b>{new Date(d.mtime * 1000).toLocaleString()}</b></div>
        </div>
      </aside>
    </div>
  );
}
