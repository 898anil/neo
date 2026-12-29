import type { Home, HomeRow, Overview } from "../api/types";
import { paletteEntries } from "./entries";

const NOW = 1797605933;
const row = (over: Partial<HomeRow>) => ({ key: "run:x", kind: "run", title: "t", href: "#/run/x", at: NOW, ...over }) as HomeRow;
const home = { now: NOW, since: null, counts: {}, in_flight: [], others: [], moved: [], regressed: [],
  decide: [row({ key: "agent:sid-1", kind: "agent", title: "Nightly agents dashboard", href: "#/agent/neo/w4%3Ap1" })] } as Home;
const overview: Overview = {
  agents: [
    { session: "neo", pane_id: "w4:p1", session_id: "sid-1", title: "Nightly agents dashboard", status: "working" },
    { session: "neo", pane_id: "w5:p1", session_id: "sid-2", title: "ATC doc", status: "idle" },
    { session: "neo", pane_id: "w5:p1", session_id: "sid-2", title: "ATC doc", status: "idle" },
  ],
  runs: Array.from({ length: 30 }, (_, i) => ({ id: `r${i}`, title: `Run ${i}` })),
};

it("puts what needs you first, then sessions, then commands", () => {
  const groups = [...new Set(paletteEntries(home, overview).map((e) => e.group))];
  expect(groups).toEqual(["Needs you", "Sessions", "Commands"]);
});

it("lists each agent once, and not again when it already needs you", () => {
  const titles = paletteEntries(home, overview).filter((e) => e.group === "Sessions").map((e) => e.title);
  expect(titles.filter((t) => t === "ATC doc")).toHaveLength(1);
  expect(titles).not.toContain("Nightly agents dashboard");
});

it("keeps the 20 newest runs", () => {
  expect(paletteEntries(home, overview).filter((e) => e.id.startsWith("run:"))).toHaveLength(20);
});

it("offers the three themes and the classic dashboard", () => {
  const cmds = paletteEntries(home, overview).filter((e) => e.group === "Commands").map((e) => e.title);
  expect(cmds).toEqual(expect.arrayContaining(["Theme: light", "Theme: dark", "Theme: system", "Open the classic dashboard"]));
});

it("has unique ids", () => {
  const ids = paletteEntries(home, overview).map((e) => e.id);
  expect(new Set(ids).size).toBe(ids.length);
});

it("works before any data has loaded", () => {
  expect(paletteEntries(undefined, undefined).every((e) => e.group === "Commands")).toBe(true);
});
