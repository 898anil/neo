import type { Home, HomeRow, TaskPr, TaskRow } from "../api/types";

export type Severity = "err" | "warn";
export type Put = { key: string; at: number };
export type Step = { name: string; state: "ok" | "now" | "you" | "bad" | "todo" };
export type Ask = {
  key: string; puts: Put[]; // what Later puts off: the row and those folded into it
  kind: "pr" | "question" | "failed" | "stopped";
  severity: Severity; headline: string; why: string; href: string;
  primary: { label: string; kind: "do" | "open" | "pr" }; pr?: string; steps?: Step[]; task?: TaskRow; session?: boolean; // session: open the work itself, there is no question to read
  reminded: boolean;
  secondary: { label: string; kind: "close" };
};
export type Glance = { verdict: string; asks: Ask[] };
export type FollowUp = { key: string; title: string; line: string; elapsed: string; href: string };

const DAY = 86400;

// `most`: how long it may be. A row that cuts at its own edge can take a long one.
export function cleanTitle(title: string, most = 60): string {
  if (/^\s*\[Files attached/.test(title || "")) return "Attached files";
  const words = (title || "").replace(/\s*\[Files attached.*$/s, "").replace(/<[^<>|\s]+\|([^<>]+)>/g, "$1") // Slack's <link|words>
    .replace(/<?https?:\/\/[^\s>]+>?/g, " ").replace(/(^|\s):[a-z][a-z0-9_+-]*:(?=\s|$)/g, " ").replace(/\*\*|`/g, "")
    .replace(/\s+/g, " ").trim().replace(/^(\[[^\]]*\]\s*)+/, "").replace(/\s*\(\d+\)\s*$/, "").replace(/^[\s·:,-]+|[\s·,-]+$/g, "");
  const link = /https?:\/\/([^\s/>|]+)/.exec(title || "");
  const t = words || (link ? `Link to ${link[1]}` : title || "");
  if (t.length <= most) return t;
  const cut = t.slice(0, most);
  return `${cut.slice(0, cut.lastIndexOf(" ") > most / 2 ? cut.lastIndexOf(" ") : most)}…`;
}

export function elapsed(seconds: number): string {
  if (seconds < 60) return "now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  if (seconds < DAY) return `${Math.floor(seconds / 3600)}h`;
  return `${Math.floor(seconds / DAY)}d`;
}

const firstLine = (s?: string | null) => (s || "").split("\n").map((l) => l.trim()).find(Boolean) || "";
const isStalled = (r: HomeRow) => r.kind === "loop" && !!r.loop?.stalled;

function toAsk(r: HomeRow): Ask {
  const card = r.card || {};
  const failed = card.result === "failed" || r.attention === "failed" || r.attention === "approve";
  const doIt = (r.do_it || card.do_it || "").trim();
  return {
    key: r.key,
    kind: failed && r.attention !== "approve" ? "failed" : "question",
    severity: failed ? "err" : "warn",
    headline: card.headline?.trim() || cleanTitle(r.title),
    why: firstLine(card.recommend) || firstLine(r.question) || firstLine(card.needs_you) || firstLine(r.line),
    href: r.href,
    primary: doIt ? { label: card.do_label?.trim() || "Do it", kind: "do" } : { label: "Open", kind: "open" },
    secondary: { label: "Close", kind: "close" },
    reminded: !!r.reminded_at,
    puts: [{ key: r.key, at: r.at || 0 }, ...(r.also || []).map((a) => ({ key: a.key, at: a.at || 0 }))],
  };
}

const broken = (p: TaskPr) => p.ci === "FAILURE" || p.ci === "ERROR";

// The pull request a task's card is about: of several open ones, the one that holds it up (as cos/outcomes.py place).
export function mainPr(prs: TaskPr[] = []): TaskPr | undefined {
  const open = prs.filter((p) => p.state === "OPEN");
  return open.find(broken) || open.find((p) => p.review === "CHANGES_REQUESTED") || open.find((p) => !p.draft) || open[0] || prs.find((p) => p.state === "MERGED");
}

// How far it is. Its checks are left out when nothing is known of them, and Live when there is nothing to deploy.
export function prSteps(pr?: TaskPr): Step[] | undefined {
  if (!pr) return undefined;
  const merged = pr.state === "MERGED";
  const running = pr.ci === "PENDING" || pr.ci === "EXPECTED";
  const changes = pr.review === "CHANGES_REQUESTED";
  const held = broken(pr) || running || changes || !!pr.draft;
  const steps: Step[] = [pr.draft && !merged ? { name: "Draft", state: "you" } : { name: "PR", state: "ok" }];
  if (pr.ci) steps.push(merged || pr.ci === "SUCCESS" ? { name: "Checks", state: "ok" } : broken(pr) ? { name: "Checks failed", state: "bad" } : { name: "Checks running", state: "now" });
  if (changes && !merged) steps.push({ name: "Changes asked", state: "you" });
  steps.push({ name: merged ? "Merged" : "Merge", state: merged ? "ok" : held ? "todo" : "you" });
  if (pr.deploy !== "none") steps.push({ name: "Live", state: pr.deploy === "live" ? "ok" : "todo" });
  return steps;
}

// A task Sessions has under "Needs you": its pull request waits for you, or an older question.
function toReview(r: HomeRow): Ask {
  const failed = r.question === "CI failing" || r.question === "Failed";
  const pr = r.pr_href ? mainPr(r.task?.prs) : undefined;
  return { ...toAsk(r), kind: r.pr_href ? "pr" : failed ? "failed" : r.question === "Stopped early" ? "stopped" : "question", severity: failed ? "err" : "warn", why: r.pr_href ? r.question || "" : firstLine(r.line) || r.question || "", task: r.task,
    ...(r.pr_href ? { primary: { label: "Open PR", kind: "pr" as const }, pr: pr?.url || r.pr_href, steps: prSteps(pr) } : {}) };
}

// It stopped before finishing and asked nothing: someone has to go on with it or close it.
function toStopped(r: HomeRow): Ask {
  const failed = r.result === "failed";
  const line = firstLine(r.line) || firstLine(r.last_text);
  return { ...toAsk(r), kind: failed ? "failed" : "stopped", severity: failed ? "err" : "warn", primary: { label: "Open", kind: "open" }, session: true,
    why: `${failed ? "Failed" : "Stopped early"}${line ? `: ${line}` : ""}` };
}

// Home shows what needs you and nothing else: what runs is in Sessions, what neo follows up is in Watches.
export function deriveGlance(home: Home): Glance {
  const asks = [...home.decide.filter((r) => !isStalled(r)).map(toAsk), ...(home.unfinished || []).map(toStopped), ...(home.reviews || []).map(toReview)];
  asks.sort((x, y) => Number(y.reminded) - Number(x.reminded)); // you asked for those now
  const n = asks.length;
  return { verdict: n === 0 ? "All clear" : `${n} ${n === 1 ? "thing needs" : "things need"} you`, asks };
}

// Alerts and fixes neo follows that are stuck, came back or wait on someone else. None of them asks you anything.
export function followUps(home: Home, now: number): FollowUp[] {
  const line = (r: HomeRow, word: string) => ({ key: r.key, title: cleanTitle(r.title, 160), href: r.href, line: word, elapsed: elapsed(Math.max(0, now - (r.at || now))) });
  return [
    ...[...home.regressed].sort((x, y) => y.at - x.at).map((r) => line(r, "Came back")),
    ...home.decide.filter(isStalled).map((r) => line(r, r.question || "Stuck")),
    ...home.others.map((r) => line(r, "Waiting on others")),
  ];
}
