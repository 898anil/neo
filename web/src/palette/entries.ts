import type { Home, Overview, TaskList } from "../api/types";
import { taskHref } from "../sessions/list";
import { setTheme } from "../app/theme";
import { openNewTask } from "../task/NewTask";
import { cleanTitle } from "../home/glance";

export type Entry = { id: string; group: "Needs you" | "Sessions" | "Commands"; title: string; hint?: string; keys?: string; matches?: string; run: () => void };

const goto = (hash: string) => () => { location.hash = hash; };
const RUNS_SHOWN = 20;

// Tasks the server found for what was typed. It also searches the request and the outcome, so `matches` carries the
// typed words: the palette would hide a task whose title does not hold them.
export function taskEntries(found: TaskList | undefined, query: string): Entry[] {
  return (found?.rows || []).slice(0, RUNS_SHOWN).map((r) => ({
    id: r.live ? `agent:${r.sid || `${r.session}/${r.pane}`}` : `run:${r.id}`, group: "Sessions" as const, title: cleanTitle(r.title), hint: r.word,
    matches: query, run: goto(taskHref(r)),
  }));
}

export function paletteEntries(home?: Home, overview?: Overview): Entry[] {
  const out: Entry[] = [];
  const needSids = new Set<string>();
  for (const r of home?.decide || []) {
    if (r.kind === "agent") needSids.add(r.key.slice(6));
    out.push({ id: `need:${r.key}`, group: "Needs you", title: r.card?.headline?.trim() || cleanTitle(r.title), hint: r.repo || r.kind, run: goto(`#/item/${encodeURIComponent(r.key)}`) });
  }
  const seen = new Set<string>();
  for (const a of overview?.agents || []) {
    const id = a.session_id || `${a.session}/${a.pane_id}`;
    if (seen.has(id) || needSids.has(id)) continue;
    seen.add(id);
    const sid = a.session_id ? `/${encodeURIComponent(a.session_id)}` : "";
    out.push({ id: `agent:${id}`, group: "Sessions", title: cleanTitle(a.title || a.name || a.pane_id), hint: a.status,
      run: goto(`#/agent/${encodeURIComponent(a.session)}/${encodeURIComponent(a.pane_id)}${sid}`) });
  }
  for (const r of (overview?.runs || []).slice(0, RUNS_SHOWN)) {
    out.push({ id: `run:${r.id}`, group: "Sessions", title: cleanTitle(r.title || r.prompt || r.id), hint: r.status, run: goto(`#/run/${encodeURIComponent(r.id)}`) });
  }
  out.push(
    { id: "cmd:new", group: "Commands", title: "New task", keys: "N", run: () => openNewTask() },
    { id: "cmd:watches", group: "Commands", title: "Watches: what they found, and the watches themselves", run: goto("#/watches") },
    { id: "cmd:prs", group: "Commands", title: "Pull requests: yours, failing CI first", run: goto("#/prs") },
    { id: "cmd:history", group: "Commands", title: "History: search every past conversation", run: goto("#/history") },
    { id: "cmd:memory", group: "Commands", title: "Memory: what Neo remembers, and its proposals", run: goto("#/memory") },
    { id: "cmd:settings", group: "Commands", title: "Settings: default agent, Slack notifications, usage", run: goto("#/settings") },
    { id: "cmd:home", group: "Commands", title: "Go home", keys: "Esc", run: goto("#/") },
    { id: "cmd:sessions", group: "Commands", title: "All sessions", run: goto("#/sessions") },
    { id: "cmd:running", group: "Commands", title: "Running sessions", run: goto("#/sessions/running") },
    { id: "cmd:needs", group: "Commands", title: "Sessions waiting on you", run: goto("#/sessions/needs") },
    { id: "cmd:stopped", group: "Commands", title: "Stopped sessions", run: goto("#/sessions/stopped") },
    { id: "cmd:failed", group: "Commands", title: "Failed sessions", run: goto("#/sessions/failed") },
    { id: "cmd:done", group: "Commands", title: "Finished sessions", run: goto("#/sessions/done") },
    { id: "cmd:light", group: "Commands", title: "Theme: light", run: () => setTheme("light") },
    { id: "cmd:dark", group: "Commands", title: "Theme: dark", run: () => setTheme("dark") },
    { id: "cmd:system", group: "Commands", title: "Theme: system", run: () => setTheme("system") },
    { id: "cmd:classic", group: "Commands", title: "Open the classic dashboard", hint: "Watches, PRs, memory, settings", run: () => { location.href = "/v1"; } },
  );
  return out;
}
