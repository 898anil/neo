import type { TaskRow } from "../api/types";
import { Markdown } from "../app/Markdown";
import { elapsed } from "../home/glance";
import { DigestPanel, useDigest } from "../session/Digest";
import { prWord, taskHref, taskPlace, toEpoch } from "./list";

const digestKey = (r: TaskRow) => (r.live && r.sid ? `agent:${r.sid}` : r.id ? `run:${r.id}` : undefined);

// A task's latest status, opened under its row: what it is on now, its last words, then the summary.
export function Latest({ row, id, now }: { row: TaskRow; id: string; now: number }) {
  const digest = useDigest(digestKey(row));
  const doing = row.doing;
  const since = toEpoch(doing?.step_at);
  return (
    <div className="latest-status" id={id} role="region" aria-label="Latest status">
      {doing?.step && (
        <p className="on-now"><b>Now</b> <span>{doing.step}</span>{since > 0 && now - since >= 60 && <em className="num">for {elapsed(now - since)}</em>}</p>
      )}
      {doing?.said ? <div className="said"><Markdown text={doing.said} /></div> : row.line && row.line !== doing?.step && <p className="said">{row.line}</p>}
      {!!row.prs?.length && (
        <ul className="task-prs" aria-label="Pull requests">
          {row.prs.map((p) => <li key={p.url}><a href={p.url} target="_blank" rel="noreferrer">{p.repo} #{p.number}</a> {prWord(p)}</li>)}
        </ul>
      )}
      <DigestPanel {...digest} />
      <p className="facts">{[taskPlace(row), typeof row.cost === "number" && row.cost > 0 ? `$${row.cost.toFixed(2)}` : ""].filter(Boolean).join(" · ")}</p>
      <p className="latest-links">
        <a href={taskHref(row)}>Open the task</a>
        {row.slack && <a href={row.slack} target="_blank" rel="noreferrer">Slack thread</a>}
      </p>
    </div>
  );
}
