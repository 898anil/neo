import { api } from "../api/client";
import type { Home, HomeRow } from "../api/types";
import { useKeys } from "../app/keys";
import { rowHref } from "../app/open";
import { useUndo } from "../app/Undo";
import { cleanTitle } from "../home/glance";
import { useEffect } from "react";
import { DigestPanel, useDigest } from "../session/Digest";
import { loopLane } from "./lane";
import { ItemActions } from "./Actions";
import { listRows, ProblemList } from "./ProblemList";
import "./item.css";

const SECTIONS = ["decide", "regressed", "others", "in_flight", "moved", "monitoring", "unfinished"] as const;

export function findRow(home: Home, key: string): HomeRow | undefined {
  for (const s of SECTIONS) {
    const hit = (home[s] || []).find((r) => r.key === key);
    if (hit) return hit;
  }
  return undefined;
}

const when = (at?: number) => (at ? new Date(at * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "");

export function Item({ itemKey, home, refresh }: { itemKey: string; home: Home; refresh: () => Promise<void> }) {
  const { schedule } = useUndo();
  const row = findRow(home, itemKey);
  const digest = useDigest(row && /^(run|agent):/.test(row.key) ? row.key : undefined, 500);
  const card = row?.card || {};
  const doIt = (row?.do_it || card.do_it || "").trim();
  const label = card.do_label?.trim() || "Do it";
  const fix = () => {
    if (!row || !doIt) return;
    schedule(`${label}: ${card.headline?.trim() || cleanTitle(row.title)}`, async () => {
      await api("/api/home/do", { method: "POST", json: { key: row.key } });
      void refresh();
    });
  };

  // Cmd+. is the quick fix, as in an editor. useKeys skips modified keys, so listen directly.
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === ".") {
        e.preventDefault();
        fix();
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });

  const rows = listRows(home).map((r) => r.row);
  const at = rows.findIndex((r) => r.key === itemKey);
  const step = (d: number) => {
    const next = rows[at + d];
    if (next) location.hash = `#/item/${encodeURIComponent(next.key)}`;
  };
  useKeys({ j: () => step(1), k: () => step(-1), Escape: () => { location.hash = "#/"; } });

  if (!row) {
    return (
      <div className="reader">
        <ProblemList home={home} current={itemKey} />
        <div className="ended"><p className="endtitle">This item is no longer on your list.</p><p>It was closed or finished. <a href="#/">Go back home</a>.</p></div>
      </div>
    );
  }

  const lane = row.loop ? loopLane(row.loop) : [];
  const runHref = /^#\/(run|agent)\//.test(row.href) ? row.href : null;
  const lede = card.did || row.line || row.last_text || "";
  return (
    <div className="reader">
      <ProblemList home={home} current={itemKey} />
      <div className="item-main">
      <nav className="item-nav" aria-label="Items">
        <a className="btn" href="#/">‹ Home</a>
        {at >= 0 && <span className="num">{at + 1} of {rows.length}</span>}
        <button type="button" className="btn" disabled={at <= 0} onClick={() => step(-1)}>Previous</button>
        <button type="button" className="btn" disabled={at < 0 || at >= rows.length - 1} onClick={() => step(1)}>Next</button>
      </nav>
      <article className="doc">
        <div className="path m">{[row.repo, row.kind === "loop" ? "alert" : row.kind, row.stage_label].filter(Boolean).join(" / ")}</div>
        <h1>{card.headline?.trim() || cleanTitle(row.title)}</h1>
        {lede && <p className="lede">{lede}</p>}
        {(card.recommend || row.question || doIt) && (
          <div className="fix">
            <span className="bulb m" aria-hidden>◆</span>
            <div className="act">
              <b>{card.recommend || row.question}</b>
              {card.next && <div>If you do nothing: {card.next}</div>}
            </div>
            {doIt && <button type="button" className="btn pri" onClick={fix}>{label} <kbd>⌘.</kbd></button>}
          </div>
        )}
        <ItemActions key={row.key} row={row} refresh={refresh} />
        {card.risk && <p className="risk"><span>Not verified:</span> {card.risk}</p>}
        <div className="links">
          {runHref && <a href={rowHref(row.key, runHref)}>{row.kind === "agent" ? "Open the session" : "Open the run"}</a>}
          {row.pr_href && <a href={row.pr_href} target="_blank" rel="noreferrer">Pull request</a>}
          {row.slack_href && <a href={row.slack_href} target="_blank" rel="noreferrer">Slack thread</a>}
        </div>
      </article>
      <aside className="item-side" aria-label="Status">
        <DigestPanel {...digest} />
        {lane.length > 0 && (
          <>
            <h3>History</h3>
            <ol className="lane">
              {lane.map((s) => (
                <li key={s.stage} className={`st ${s.state}`}>
                  <span className="sl">{s.label}</span>
                  {s.at && <small className="m">{when(s.at)}</small>}
                  {s.note && <small>{s.note}</small>}
                </li>
              ))}
            </ol>
          </>
        )}
      </aside>
      </div>
    </div>
  );
}
