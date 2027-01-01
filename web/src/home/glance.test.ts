import type { Home, HomeRow, TaskPr } from "../api/types";
import { cleanTitle, deriveGlance, elapsed, followUps, mainPr, prSteps } from "./glance";

const NOW = 1797605933; // 2026-12-18 in seconds, as the server sends it

function row(over: Partial<HomeRow>): HomeRow {
  return { key: "run:x", kind: "run", title: "A task", href: "#/run/x", at: NOW - 60, ...over } as HomeRow;
}
function home(over: Partial<Home>): Home {
  return { now: NOW, since: NOW - 3600, decide: [], in_flight: [], others: [], moved: [], regressed: [], counts: {}, ...over } as Home;
}

describe("verdict", () => {
  it("counts the things that need you", () => {
    expect(deriveGlance(home({ decide: [row({ key: "a" }), row({ key: "b" })], unfinished: [row({ key: "c" })] })).verdict).toBe("3 things need you");
    expect(deriveGlance(home({ decide: [row({})] })).verdict).toBe("1 thing needs you");
  });
  it("is clear when everything else is running, moved, waiting or closable", () => {
    const g = deriveGlance(home({ in_flight: [row({ needs: "working" })], others: [row({})], regressed: [row({})], moved: [row({})], later: 3, closable: 9 }));
    expect(g).toEqual({ verdict: "All clear", asks: [] });
  });
});

describe("asks", () => {
  it("uses the card's headline and recommendation", () => {
    const g = deriveGlance(home({ decide: [row({ title: "long title", question: "Q?", do_it: "move it",
      card: { headline: "Let v2.724.1 ship", recommend: "Move the marker\nmore", do_label: "Move marker" } })] }));
    expect(g.asks[0]).toMatchObject({ headline: "Let v2.724.1 ship", why: "Move the marker",
      primary: { label: "Move marker", kind: "do" }, secondary: { label: "Close", kind: "close" } });
  });
  it("falls back to the cleaned title, the question, Do it and Open", () => {
    const withDo = deriveGlance(home({ decide: [row({ title: "[PROD][FIRING] TemporalWorkflowFailureRatioHigh (1)", question: "Approve it?", do_it: "x" })] }));
    expect(withDo.asks[0]).toMatchObject({ headline: "TemporalWorkflowFailureRatioHigh", why: "Approve it?", primary: { label: "Do it", kind: "do" } });
    const without = deriveGlance(home({ decide: [row({ do_it: "" })] }));
    expect(without.asks[0].primary).toEqual({ label: "Open", kind: "open" });
  });
  it("marks failures red and decisions amber", () => {
    const g = deriveGlance(home({ decide: [row({ key: "a", card: { result: "failed" } }), row({ key: "b", attention: "approve" }), row({ key: "c" })] }));
    expect(g.asks.map((a) => a.severity)).toEqual(["err", "err", "warn"]);
  });
  it("says what stopped before finishing, and opens the work itself", () => {
    const g = deriveGlance(home({ unfinished: [row({ key: "a", line: "half the rows moved", result: "partial", do_it: "x" }), row({ key: "b", result: "failed" })] }));
    expect(g.asks[0]).toMatchObject({ kind: "stopped", severity: "warn", why: "Stopped early: half the rows moved", session: true, primary: { label: "Open", kind: "open" } });
    expect(g.asks[1]).toMatchObject({ kind: "failed", severity: "err", why: "Failed" });
  });
});

describe("how far a pull request is", () => {
  const pr = (over: Partial<TaskPr>): TaskPr => ({ url: "https://x.invalid/1", number: 1, repo: "shop-api", state: "OPEN", ...over });
  const states = (prs: TaskPr[]) => prSteps(mainPr(prs))?.map((s) => `${s.name} ${s.state}`);
  it("waits for you to merge once its checks pass", () => expect(states([pr({ ci: "SUCCESS" })])).toEqual(["PR ok", "Checks ok", "Merge you", "Live todo"]));
  it("does not claim checks it knows nothing of", () => expect(states([pr({})])).toEqual(["PR ok", "Merge you", "Live todo"]));
  it("shows broken and running checks", () => {
    expect(states([pr({ ci: "FAILURE" })])).toEqual(["PR ok", "Checks failed bad", "Merge todo", "Live todo"]);
    expect(states([pr({ ci: "PENDING" })])).toEqual(["PR ok", "Checks running now", "Merge todo", "Live todo"]);
  });
  it("calls it live only with proof, and leaves Live out when nothing deploys", () => {
    expect(states([pr({ state: "MERGED", deploy: "live" })])).toEqual(["PR ok", "Merged ok", "Live ok"]);
    expect(states([pr({ state: "MERGED", deploy: "unknown" })])).toEqual(["PR ok", "Merged ok", "Live todo"]);
    expect(states([pr({ state: "MERGED", deploy: "none" })])).toEqual(["PR ok", "Merged ok"]);
  });
  it("never says merge for a draft or when changes were asked", () => {
    expect(states([pr({ ci: "SUCCESS", draft: true })])).toEqual(["Draft you", "Checks ok", "Merge todo", "Live todo"]);
    expect(states([pr({ ci: "SUCCESS", review: "CHANGES_REQUESTED", deploy: "none" })])).toEqual(["PR ok", "Checks ok", "Changes asked you", "Merge todo"]);
  });
  it("goes by the one that holds the task up, and opens that one", () => {
    const prs = [pr({ ci: "SUCCESS" }), pr({ ci: "FAILURE", url: "https://x.invalid/2" })];
    const g = deriveGlance(home({ reviews: [row({ question: "CI failing", pr_href: "https://x.invalid/1", task: { prs } as HomeRow["task"] })] }));
    expect(g.asks[0]).toMatchObject({ pr: "https://x.invalid/2", why: "CI failing", severity: "err" });
    expect(g.asks[0].steps?.[1]).toEqual({ name: "Checks failed", state: "bad" });
  });
  it("a stopped task you asked to be reminded of still says so", () =>
    expect(deriveGlance(home({ reviews: [row({ question: "Stopped early", reminded_at: NOW })] })).asks[0].kind).toBe("stopped"));
  it("goes by the open one, and draws nothing without one", () => {
    expect(states([pr({ state: "MERGED" }), pr({ ci: "SUCCESS" })])?.[2]).toBe("Merge you");
    expect(states([pr({ state: "CLOSED" })])).toBeUndefined();
    expect(prSteps()).toBeUndefined();
  });
});

it("follow-ups are what came back, is stuck or waits on others, and never an ask", () => {
  const h = home({
    decide: [row({ key: "loop:s", kind: "loop", title: "Stalled alert", question: "Merged 99h ago, not deployed", loop: { stalled: true } }), row({ key: "run:q" })],
    regressed: [row({ key: "loop:b", kind: "loop", title: "Back" })], others: [row({ key: "run:o" })],
  });
  expect(followUps(h, NOW).map((f) => [f.key, f.line])).toEqual([["loop:b", "Came back"], ["loop:s", "Merged 99h ago, not deployed"], ["run:o", "Waiting on others"]]);
  expect(deriveGlance(h).asks.map((a) => a.key)).toEqual(["run:q"]);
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
