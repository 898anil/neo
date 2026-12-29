import type { Home, HomeRow } from "../api/types";

export type Severity = "err" | "warn";
export type Ask = {
  key: string; severity: Severity; headline: string; why: string; href: string;
  primary: { label: string; kind: "do" | "open" };
  secondary: { label: string; kind: "close" };
};
export type Line = { key: string; glyph: "back" | "run" | "wait"; title: string; live: string; elapsed: string; href: string };
export type Stopped = { key: string; title: string; line: string; href: string; failed: boolean; elapsed: string };
export type Glance = {
  verdict: string; rest: string; since: string; asks: Ask[]; happening: Line[]; moreHappening: number; stopped: Stopped[];
  handled: { total: number; alerts: number; verified: number; answered: number }; overdue: number;
};

const HAPPENING_SHOWN = 6;
const DAY = 86400;

// `most`: how long it may be. A row that cuts at its own edge can take a long one.
export function cleanTitle(title: string, most = 60): string {
  if (/^\s*\[Files attached/.test(title || "")) return "Attached files";
  const t = (title || "").replace(/\s*\[Files attached.*$/s, "").replace(/^(\[[^\]]*\]\s*)+/, "").replace(/\s*\(\d+\)\s*$/, "").trim() || title || "";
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
    severity: failed ? "err" : "warn",
    headline: card.headline?.trim() || cleanTitle(r.title),
    why: firstLine(card.recommend) || firstLine(r.question) || firstLine(card.needs_you) || firstLine(r.line),
    href: r.href,
    primary: doIt ? { label: card.do_label?.trim() || "Do it", kind: "do" } : { label: "Open", kind: "open" },
    secondary: { label: "Close", kind: "close" },
  };
}

function toLine(r: HomeRow, glyph: Line["glyph"], now: number): Line {
  return {
    key: r.key, glyph, title: cleanTitle(r.title), href: r.href,
    live: firstLine(r.line) || firstLine(r.last_text),
    elapsed: elapsed(Math.max(0, now - (r.opened || r.at || now))),
  };
}

function ageOf(r: HomeRow, now: number): number {
  return typeof r.age === "number" ? r.age : now - (r.at || now);
}

export function deriveGlance(home: Home, now: number): Glance {
  const asks = home.decide.filter((r) => !isStalled(r)).map(toAsk);
  const n = asks.length;
  const waitingOn = home.others[0];
  const stopped = (home.unfinished || []).map((r) => ({
    key: r.key, title: r.card?.headline?.trim() || cleanTitle(r.title), line: firstLine(r.line) || firstLine(r.last_text), href: r.href,
    failed: r.result === "failed", elapsed: elapsed(Math.max(0, now - (r.at || now))),
  }));

  const lines = [
    ...home.in_flight.filter((r) => r.needs === "working" || r.attention === "working").map((r) => toLine(r, "run", now)),
    ...[...home.regressed].sort((x, y) => y.at - x.at).map((r) => toLine(r, "back", now)),
    ...home.decide.filter(isStalled).map((r) => toLine(r, "wait", now)),
    ...home.others.map((r) => toLine(r, "wait", now)),
  ];

  const midnight = new Date(now * 1000);
  midnight.setHours(0, 0, 0, 0);
  const today = home.moved.filter((r) => r.at >= midnight.getTime() / 1000);
  // An alert counts once it is closed or verified (not when it merely moved a stage); its run is the same item.
  const doneLoop = (r: HomeRow) => r.kind === "loop" && (r.loop?.status === "closed" || r.loop?.stage === "verified");
  const loopHrefs = new Set(today.filter((r) => r.kind === "loop").map((r) => r.href));
  const counted = today.filter((r) => (r.kind === "loop" ? doneLoop(r) : !loopHrefs.has(r.href)));

  const sinceAt = home.since ? new Date(home.since * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";

  return {
    verdict: n === 0 ? "Nothing needs you." : `${n} ${n === 1 ? "thing needs" : "things need"} you.`,
    rest: stopped.length ? `${stopped.length} stopped before finishing.` : n > 0 ? "The rest is handled." : waitingOn ? `Neo is waiting on ${cleanTitle(waitingOn.title)}.` : "Nothing is waiting either.",
    since: sinceAt ? `Since you last looked at ${sinceAt}.` : "",
    asks,
    stopped,
    happening: lines.slice(0, HAPPENING_SHOWN),
    moreHappening: Math.max(0, lines.length - HAPPENING_SHOWN),
    handled: {
      total: counted.length,
      alerts: counted.filter((r) => r.kind === "loop").length,
      verified: counted.filter((r) => r.kind === "loop" && r.loop?.stage === "verified").length,
      answered: counted.filter((r) => r.kind !== "loop" && r.source === "slack").length,
    },
    overdue: home.decide.filter((r) => !isStalled(r) && ageOf(r, now) > DAY).length,
  };
}
