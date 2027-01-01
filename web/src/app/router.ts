import { useEffect, useState } from "react";

export type Route =
  | { name: "home" }
  | { name: "item"; key: string }
  | { name: "agent"; session: string; pane: string; sid?: string }
  | { name: "run"; id: string; log?: boolean; page?: string }
  | { name: "sessions"; filter: SessionFilter }
  | { name: "settings" }
  | { name: "prs" }
  | { name: "watches"; finding?: string }
  | { name: "history" }
  | { name: "memory" }
  | { name: "past"; path: string };

export const SESSION_FILTERS = ["all", "you", "progress", "close", "closed"] as const;
export type SessionFilter = (typeof SESSION_FILTERS)[number];
const OLD_FILTERS: Record<string, SessionFilter> = { running: "progress", waiting: "progress", needs: "you", stopped: "you", failed: "you", done: "close" }; // saved links

const HOME: Route = { name: "home" };
const RUN_ID = /^\d{8}-\d{6}-[0-9a-f]{6}$/;

export function parseRoute(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  let decoded: string[];
  try {
    decoded = parts.map(decodeURIComponent);
  } catch {
    return HOME;
  }
  const [name, a, b, c] = decoded;
  if (RUN_ID.test(name ?? "") && decoded.length === 1) return { name: "run", id: name }; // #<run id>: Slack run links
  if (name === "item" && a && decoded.length === 2) return { name, key: a };
  if (name === "agent" && a && b && decoded.length === 3) return { name, session: a, pane: b };
  if (name === "agent" && a && b && c && decoded.length === 4) return { name, session: a, pane: b, sid: c };
  if (name === "run" && a && decoded.length === 2) return { name, id: a };
  if (name === "run" && a && b === "log" && decoded.length === 3) return { name, id: a, log: true };
  if (name === "run" && a && b === "page" && c && decoded.length === 4) return { name, id: a, page: c }; // a page in a Slack answer
  if ((name === "settings" || name === "prs") && decoded.length === 1) return { name };
  if ((name === "watches" || name === "history" || name === "memory") && decoded.length === 1) return { name };
  if ((name === "past" || name === "session") && a && decoded.length === 2) return { name: "past", path: a }; // #/session/<path>: old links
  if ((name === "watches" || name === "finding") && a && decoded.length === 2) return { name: "watches", finding: a }; // #/finding/<id>: old Slack links
  if (name === "sessions" && decoded.length <= 2) {
    return { name, filter: (SESSION_FILTERS as readonly string[]).includes(a) ? (a as SessionFilter) : (Object.hasOwn(OLD_FILTERS, a ?? "") && OLD_FILTERS[a]) || "all" };
  }
  return HOME;
}

export function routeHref(route: Route): string {
  const e = encodeURIComponent;
  switch (route.name) {
    case "item":
      return `#/item/${e(route.key)}`;
    case "agent":
      return `#/agent/${e(route.session)}/${e(route.pane)}${route.sid ? `/${e(route.sid)}` : ""}`;
    case "run":
      return `#/run/${e(route.id)}${route.page ? `/page/${e(route.page)}` : route.log ? "/log" : ""}`;
    case "sessions":
      return route.filter === "all" ? "#/sessions" : `#/sessions/${route.filter}`;
    case "settings":
      return "#/settings";
    case "prs":
      return "#/prs";
    case "history":
      return "#/history";
    case "memory":
      return "#/memory";
    case "past":
      return `#/past/${e(route.path)}`;
    case "watches":
      return route.finding ? `#/watches/${e(route.finding)}` : "#/watches";
    default:
      return "#/";
  }
}

export function go(route: Route): void {
  location.hash = routeHref(route);
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseRoute(location.hash));
  useEffect(() => {
    const on = () => setRoute(parseRoute(location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}
