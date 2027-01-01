import { parseRoute, routeHref } from "./router";

describe("parseRoute", () => {
  it("opens home for an empty or root hash", () => {
    expect(parseRoute("")).toEqual({ name: "home" });
    expect(parseRoute("#/")).toEqual({ name: "home" });
  });
  it("decodes an agent's session and pane", () => {
    expect(parseRoute("#/agent/neo/w4%3Ap1")).toEqual({ name: "agent", session: "neo", pane: "w4:p1" });
  });
  it("keeps the session id an agent link was made for", () => {
    expect(parseRoute("#/agent/neo/w4%3Ap1/f214ff70")).toEqual({ name: "agent", session: "neo", pane: "w4:p1", sid: "f214ff70" });
  });
  it("decodes an item key", () => {
    expect(parseRoute("#/item/loop%3Aab12")).toEqual({ name: "item", key: "loop:ab12" });
  });
  it("reads a run id", () => {
    expect(parseRoute("#/run/20261218-092306-82914b")).toEqual({ name: "run", id: "20261218-092306-82914b" });
    expect(parseRoute("#20261218-092306-82914b")).toEqual({ name: "run", id: "20261218-092306-82914b" }); // Slack run links
    expect(parseRoute("#20261218-092306")).toEqual({ name: "home" });
  });
  it("opens a page a run made", () => {
    const route = { name: "run", id: "r1", page: "why it.neo.html" } as const;
    expect(routeHref(route)).toBe("#/run/r1/page/why%20it.neo.html");
    expect(parseRoute(routeHref(route))).toEqual(route);
  });
  it("falls back to home for anything else", () => {
    expect(parseRoute("#/nope/x")).toEqual({ name: "home" });
    expect(parseRoute("#/agent/only-session")).toEqual({ name: "home" });
    expect(parseRoute("#/item/%E0%A4%A")).toEqual({ name: "home" });
  });
});

it("parses the sessions list and its filter", () => {
  expect(parseRoute("#/sessions")).toEqual({ name: "sessions", filter: "all" });
  expect(parseRoute("#/sessions/running")).toEqual({ name: "sessions", filter: "progress" });
  expect(parseRoute("#/sessions/close")).toEqual({ name: "sessions", filter: "close" });
  expect(parseRoute("#/sessions/toString")).toEqual({ name: "sessions", filter: "all" });
  expect(parseRoute("#/sessions/nonsense")).toEqual({ name: "sessions", filter: "all" });
  expect(routeHref({ name: "sessions", filter: "close" })).toBe("#/sessions/close");
  expect(routeHref({ name: "sessions", filter: "all" })).toBe("#/sessions");
});

it("parses the settings page", () => {
  expect(parseRoute("#/settings")).toEqual({ name: "settings" });
  expect(routeHref({ name: "settings" })).toBe("#/settings");
});

it("parses the pull requests page", () => {
  expect(parseRoute("#/prs")).toEqual({ name: "prs" });
  expect(routeHref({ name: "prs" })).toBe("#/prs");
});

it("parses watches, a finding, and old finding links", () => {
  expect(parseRoute("#/watches")).toEqual({ name: "watches" });
  expect(parseRoute("#/watches/506dc5c7fa80")).toEqual({ name: "watches", finding: "506dc5c7fa80" });
  expect(parseRoute("#/finding/506dc5c7fa80")).toEqual({ name: "watches", finding: "506dc5c7fa80" });
  expect(routeHref({ name: "watches", finding: "ab" })).toBe("#/watches/ab");
});

it("parses history, a past conversation by its path, and memory", () => {
  expect(parseRoute("#/history")).toEqual({ name: "history" });
  expect(parseRoute("#/memory")).toEqual({ name: "memory" });
  const path = "/home/neo/.claude/projects/x/abc.jsonl";
  expect(routeHref({ name: "past", path })).toBe(`#/past/${encodeURIComponent(path)}`);
  expect(parseRoute(`#/past/${encodeURIComponent(path)}`)).toEqual({ name: "past", path });
  expect(parseRoute(`#/session/${encodeURIComponent(path)}`)).toEqual({ name: "past", path });
});

it("a run's log view does not jump to its live agent", () => {
  expect(parseRoute("#/run/r1/log")).toEqual({ name: "run", id: "r1", log: true });
  expect(routeHref({ name: "run", id: "r1", log: true })).toBe("#/run/r1/log");
  expect(parseRoute("#/run/r1")).toEqual({ name: "run", id: "r1" });
});
