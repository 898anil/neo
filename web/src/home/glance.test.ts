import type { Home, HomeRow } from "../api/types";
import { cleanTitle, deriveGlance, elapsed } from "./glance";

const NOW = 1797605933; // 2026-12-18 in seconds, as the server sends it
const midnight = new Date(NOW * 1000);
midnight.setHours(0, 0, 0, 0);
const TODAY = midnight.getTime() / 1000 + 60;

function row(over: Partial<HomeRow>): HomeRow {
  return { key: "run:x", kind: "run", title: "A task", href: "#/run/x", at: NOW - 60, ...over } as HomeRow;
}
function home(over: Partial<Home>): Home {
  return { now: NOW, since: NOW - 3600, decide: [], in_flight: [], others: [], moved: [], regressed: [], counts: {}, ...over } as Home;
}

describe("verdict", () => {
  it("counts the things that need you", () => {
    const g = deriveGlance(home({ decide: [row({ key: "a" }), row({ key: "b" }), row({ key: "c" })] }), NOW);
    expect(g.verdict).toBe("3 things need you.");
    expect(g.rest).toBe("The rest is handled.");
    expect(deriveGlance(home({ decide: [row({})] }), NOW).verdict).toBe("1 thing needs you.");
  });
  it("names what Neo waits on when nothing needs you", () => {
    const g = deriveGlance(home({ others: [row({ title: "CI on shop-api #16212", line: "waiting on GitHub" })] }), NOW);
    expect(g.verdict).toBe("Nothing needs you.");
    expect(g.rest).toBe("Neo is waiting on CI on shop-api #16212.");
    expect(deriveGlance(home({}), NOW).rest).toBe("Nothing is waiting either.");
  });
  it("says when you last looked", () => {
    const at = new Date((NOW - 3600) * 1000);
    const hhmm = at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    expect(deriveGlance(home({}), NOW).since).toBe(`Since you last looked at ${hhmm}.`);
  });
});

describe("asks", () => {
  it("uses the card's headline and recommendation", () => {
    const g = deriveGlance(home({ decide: [row({ title: "long title", question: "Q?", do_it: "move it",
      card: { headline: "Let v2.724.1 ship", recommend: "Move the marker\nmore", do_label: "Move marker" } })] }), NOW);
    expect(g.asks[0]).toMatchObject({ headline: "Let v2.724.1 ship", why: "Move the marker",
      primary: { label: "Move marker", kind: "do" }, secondary: { label: "Close", kind: "close" } });
  });
  it("falls back to the cleaned title, the question, Do it and Open", () => {
    const withDo = deriveGlance(home({ decide: [row({ title: "[PROD][FIRING] TemporalWorkflowFailureRatioHigh (1)", question: "Approve it?", do_it: "x" })] }), NOW);
    expect(withDo.asks[0]).toMatchObject({ headline: "TemporalWorkflowFailureRatioHigh", why: "Approve it?", primary: { label: "Do it", kind: "do" } });
    const without = deriveGlance(home({ decide: [row({ do_it: "" })] }), NOW);
    expect(without.asks[0].primary).toEqual({ label: "Open", kind: "open" });
  });
  it("marks failures red and decisions amber", () => {
    const g = deriveGlance(home({ decide: [row({ key: "a", card: { result: "failed" } }), row({ key: "b", attention: "approve" }), row({ key: "c" })] }), NOW);
    expect(g.asks.map((a) => a.severity)).toEqual(["err", "err", "warn"]);
  });
  it("keeps stalled loops out of the asks and shows them as waiting", () => {
    const stalled = row({ key: "loop:s", kind: "loop", title: "Stalled alert", loop: { stalled: true, stage: "rca" } });
    const g = deriveGlance(home({ decide: [stalled] }), NOW);
    expect(g.asks).toHaveLength(0);
    expect(g.happening[0]).toMatchObject({ key: "loop:s", glyph: "wait" });
  });
  it("counts asks older than a day", () => {
    const g = deriveGlance(home({ decide: [row({ key: "a", age: 90000 }), row({ key: "b", age: 100 })] }), NOW);
    expect(g.overdue).toBe(1);
  });
});

describe("happening now", () => {
  it("lists running, then regressed, then waiting, at most six", () => {
    const running = Array.from({ length: 5 }, (_, i) => row({ key: `r${i}`, needs: "working", line: `step ${i}\nmore`, opened: NOW - 2460 }));
    const g = deriveGlance(home({ regressed: [row({ key: "loop:back", kind: "loop", line: "Fired again" })], in_flight: running, others: [row({ key: "o1" })] }), NOW);
    expect(g.happening.map((l) => l.glyph)).toEqual(["run", "run", "run", "run", "run", "back"]);
    expect(g.happening[0]).toMatchObject({ live: "step 0", elapsed: "41m" });
    expect(g.moreHappening).toBe(1);
  });
});

describe("handled without you", () => {
  it("counts today's moved items once each", () => {
    const moved = [
      row({ key: "loop:a", kind: "loop", href: "#/run/1", at: TODAY, loop: { stage: "verified", status: "open" } }),
      row({ key: "run:1", kind: "run", href: "#/run/1", at: TODAY }), // the same alert's run
      row({ key: "loop:b", kind: "loop", href: "#/run/2", at: TODAY, loop: { stage: "rca", status: "closed" } }),
      row({ key: "loop:c", kind: "loop", href: "#/run/5", at: TODAY, loop: { stage: "merged", status: "open" } }), // only moved on
      row({ key: "run:3", kind: "run", href: "#/run/3", at: TODAY, source: "slack" }),
      row({ key: "run:old", kind: "run", href: "#/run/4", at: TODAY - 2 * 86400 }),
    ];
    expect(deriveGlance(home({ moved }), NOW).handled).toEqual({ total: 3, alerts: 2, verified: 1, answered: 1 });
  });
});

describe("helpers", () => {
  it("formats elapsed time", () => {
    expect(elapsed(30)).toBe("now");
    expect(elapsed(41 * 60)).toBe("41m");
    expect(elapsed(6 * 3600 + 100)).toBe("6h");
    expect(elapsed(2 * 86400 + 5)).toBe("2d");
  });
  it("cleans alert titles", () => {
    expect(cleanTitle("[PROD][FIRING] UsageGovernorUsageWriteFailing (1)")).toBe("UsageGovernorUsageWriteFailing");
    expect(cleanTitle("Fix the login test")).toBe("Fix the login test");
    expect(cleanTitle("word ".repeat(30)).length).toBeLessThanOrEqual(61);
    expect(cleanTitle("word ".repeat(30), 160)).toBe("word ".repeat(30).trim());
  });
});

it("keeps links and emoji codes out of titles", () => {
  expect(cleanTitle("https://app.example.com/chat/37391b83 Just try to create this")).toBe("Just try to create this");
  expect(cleanTitle(":stethoscope: neo guard · `python` was killed")).toBe("neo guard · python was killed");
  expect(cleanTitle("see <https://x.example.com/t|the thread> at 10:30:00")).toBe("see the thread at 10:30:00");
  expect(cleanTitle("https://pages.example.com/atlas")).toBe("Link to pages.example.com");
  expect(cleanTitle("User-visible error: :red_circle: error · Unknown")).toBe("User-visible error: error · Unknown");
});
