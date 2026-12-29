import type { BoardEvent } from "../api/types";

export const HIDDEN_KINDS = new Set(["session", "thinking", "debug", "result", "usage"]);

export type Block =
  | { kind: "prompt"; key: string; event: BoardEvent }
  | { kind: "note"; key: string; event: BoardEvent }
  | { kind: "steps"; key: string; events: BoardEvent[]; ids: number[]; count: number; what: string[]; live?: string }
  | { kind: "answer"; key: string; event: BoardEvent };

const firstLine = (s?: string) => (s || "").split("\n").map((l) => l.trim()).find(Boolean) || "";
// The live line is a glance: drop markdown links, emphasis and code ticks.
const plain = (s: string) => s.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replace(/[*_`]{1,3}([^*_`]+)[*_`]{1,3}/g, "$1");
const base = (p: string) => p.split(/[\\/]/).filter(Boolean).pop() || p;
const NOISE = new Set(["ToolSearch"]); // loading a tool says nothing about the work

// One tool call in a few words: the command it ran, the file it touched, or the service and action.
export function describe(e: BoardEvent): string {
  const title = e.title || "Tool";
  const line = firstLine(e.body);
  const mcp = /^mcp__(?:claude_ai_)?([^_].*?)__(.+)$/.exec(title);
  if (mcp) {
    const service = mcp[1].replace(/_/g, " ");
    const prefix = new RegExp(`^${mcp[1].split("_")[0]}_`, "i");
    return `${service}: ${mcp[2].replace(prefix, "").replace(/_/g, " ")}`;
  }
  switch (title) {
    case "Bash": return line.replace(/^(?:cd\s+\S+\s*&&\s*)+/, "") || "Bash";
    case "Read": return line ? `read ${base(line)}` : "read";
    case "Edit": case "MultiEdit": return line ? `edit ${base(line)}` : "edit";
    case "Write": return line ? `write ${base(line)}` : "write";
    case "Grep": case "Glob": return line ? `search ${line}` : "search";
    default: return line && line.length < 60 && !line.startsWith("{") ? `${title} ${line}` : title;
  }
}

// The conversation as a person reads it: your message, the agent's notes as it goes, the tool calls
// between two notes folded into one line that says what they did, and its reply. Keys come from
// events' places in the whole run, so a block keeps its key as the conversation grows.
export function condense(events: BoardEvent[], working: boolean, offset = 0): Block[] {
  const blocks: Block[] = [];
  const turns: { prompt?: [BoardEvent, number]; rest: [BoardEvent, number][] }[] = [{ rest: [] }];
  events.forEach((e, i) => {
    if (HIDDEN_KINDS.has(e.kind)) return;
    if (e.kind === "prompt") turns.push({ prompt: [e, i + offset], rest: [] });
    else turns[turns.length - 1].rest.push([e, i + offset]);
  });
  turns.forEach((turn, n) => {
    if (turn.prompt) blocks.push({ kind: "prompt", key: `p${turn.prompt[1]}`, event: turn.prompt[0] });
    if (!turn.rest.length) return;
    const live = working && n === turns.length - 1;
    const last = turn.rest[turn.rest.length - 1];
    const answer = !live && last[0].kind === "text" ? last : null;
    const work = answer ? turn.rest.slice(0, -1) : turn.rest;
    // A run of tools is keyed by what comes before it (the prompt or a note), which does not move as the
    // run grows. The first run of a turn whose message has not loaded yet is "s-lead".
    let after: string = turn.prompt ? `${turn.prompt[1]}` : "-lead";
    let run: [BoardEvent, number][] = [];
    const flush = (isLast: boolean) => {
      if (!run.length) return;
      const calls = run.filter(([e]) => e.kind === "tool_call").map(([e]) => e);
      const named = calls.filter((e) => !NOISE.has(e.title || "")).map(describe);
      const tail = run[run.length - 1][0];
      blocks.push({
        kind: "steps",
        key: `s${after}`,
        events: run.map(([e]) => e),
        ids: run.map(([, i]) => i), // each step's place in the whole run: stable as earlier ones load
        count: calls.length || run.length,
        what: [...new Set(named.length ? named : calls.map((e) => e.title || "Tool"))],
        live: live && isLast ? plain(tail.kind === "tool_call" ? describe(tail) : firstLine(tail.body)) : undefined,
      });
      run = [];
    };
    work.forEach(([e, i]) => {
      if (e.kind === "text") {
        flush(false);
        blocks.push({ kind: "note", key: `n${i}`, event: e });
        after = `${i}`;
      } else run.push([e, i]);
    });
    flush(true);
    if (answer) blocks.push({ kind: "answer", key: `a${answer[1]}`, event: answer[0] });
  });
  return blocks;
}
