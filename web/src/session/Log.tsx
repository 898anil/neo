import { memo, useMemo, useRef, useState } from "react";
import { CopyButton, Linkify, Markdown } from "../app/Markdown";
import { MessageMedia } from "../media/Tiles";
import type { BoardEvent } from "../api/types";
import { useMentioned } from "../media/media";
import { condense, type Block } from "./condense";
import { tsMillis } from "./events";
import type { Older } from "./feeds";
import type { OutboxItem } from "./outbox";

const ANSWER_LINES = 8;
const ANSWER_CHARS = 700;

const hhmm = (ts: BoardEvent["ts"]) => {
  const ms = tsMillis(ts);
  return ms ? new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : "";
};
const firstLine = (s?: string) => (s || "").split("\n").map((l) => l.trim()).find(Boolean) || "";

// The first few lines and at most so many characters, whichever is shorter; null when nothing is cut.
function cut(body: string, maxLines = ANSWER_LINES, maxChars = ANSWER_CHARS): string | null {
  let out = body;
  const lines = out.split("\n");
  if (lines.length > maxLines) out = lines.slice(0, maxLines).join("\n");
  if (out.length > maxChars) out = out.slice(0, maxChars).replace(/\s+\S*$/, "");
  if (out.length >= body.length) return null;
  const inCode = (out.match(/^\s*```/gm) || []).length % 2 === 1; // cut inside a code block: end it, or the rest reads as code
  out = out.trimEnd();
  return `${out}${out.endsWith("```") ? "\n\n…" : "…"}${inCode ? "\n```" : ""}`;
}

const Step = memo(function Step({ e }: { e: BoardEvent }) {
  const [open, setOpen] = useState(false);
  if (e.kind === "text") return <div className="step note"><Markdown text={e.body || ""} /></div>;
  if (e.kind === "tool_result") {
    const line = firstLine(e.body);
    return line ? <div className="step result m ellipsis"><Linkify text={line} /></div> : null;
  }
  return (
    <div className="step">
      <button type="button" className="toolline m" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="tn">{e.title || "Tool"}</span> <span className="ellipsis">{firstLine(e.body)}</span>
      </button>
      {open && <pre className="toolbody m"><Linkify text={e.body || ""} /></pre>}
    </div>
  );
});

const Steps = memo(function Steps({ block, open, onToggle }: { block: Extract<Block, { kind: "steps" }>; open: boolean; onToggle: (key: string) => void }) {
  const setOpen = () => onToggle(block.key);
  const text = useMemo(() => block.events.map((e) => e.body || "").join("\n"), [block.events]);
  const what = block.live || block.what.slice(0, 3).join(", ") + (block.what.length > 3 ? ` and ${block.what.length - 3} more` : "");
  return (
    <div className="ln steps">
      <span className="ts m">{hhmm(block.events[0].ts)}</span>
      <div>
        <button type="button" className={`stepsline${block.live ? " live" : ""}`} aria-expanded={open} onClick={setOpen}>
          {block.live && <span className="dot pulse" aria-hidden />}
          <span className="n">{block.count} {block.count === 1 ? "step" : "steps"}</span>
          <span className="what m ellipsis">{what}</span>
        </button>
        {open && <div className="stepsbody">{block.events.map((e, i) => <Step key={block.ids[i]} e={e} />)}</div>}
        <MessageMedia text={text} small />
      </div>
    </div>
  );
});

// The latest reply is what you came for, and its last line is often the question: it is shown whole.
const Answer = memo(function Answer({ e, latest }: { e: BoardEvent; latest: boolean }) {
  const [full, setFull] = useState(false);
  const body = e.body || "";
  const short = latest ? null : cut(body);
  return (
    <div className="ln agent">
      <span className="ts m">{hhmm(e.ts)}</span>
      <div className="tx" data-testid="answer">
        <Markdown text={full || !short ? body : short} />
        {short && (
          <button type="button" className="more-btn" onClick={() => setFull(!full)}>{full ? "Show less" : "Show more"}</button>
        )}
        <MessageMedia text={body} />
        <CopyButton text={() => body} label="Copy reply" />
      </div>
    </div>
  );
});

// What the agent says as it works: in view, so the work reads without opening anything.
const Note = memo(function Note({ e }: { e: BoardEvent }) {
  const [full, setFull] = useState(false);
  const body = e.body || "";
  const short = cut(body, 4, 420);
  return (
    <div className="ln note">
      <span className="ts m">{hhmm(e.ts)}</span>
      <div className="tx">
        <Markdown text={full || !short ? body : short} />
        {short && <button type="button" className="more-btn" onClick={() => setFull(!full)}>{full ? "Show less" : "Show more"}</button>}
        <MessageMedia text={body} small />
      </div>
    </div>
  );
});

/** A Slack task's prompt opens with the thread it was asked in: [that thread, what was asked]. cos/config.py writes it. */
export function splitThread(body: string): [string, string] {
  const head = "Here is the Slack thread so far (for context):", mark = "Now respond to this new message directed at you:";
  const at = body.lastIndexOf(mark);
  if (!body.startsWith(head) || at < 0) return ["", body];
  return [body.slice(head.length, at).replace(/^\s*\(Speakers are Slack ids\.[^\n]*\n/, "").trim(), body.slice(at + mark.length).trim()];
}

// "[Files attached to this message; run the command ...:]" and its list are for the agent: you see the files themselves.
const filesIn = (body: string) => [...(body.split("[Files attached to this message;")[1] || "").matchAll(/^- ([^\n`]+): /gm)].map((m) => m[1]).join(", ");
export const withoutFileNote = (body: string) => body.replace(/\n*\[Files attached to this message;[^\n]*\]\n(?:- [^\n]*\n?)*/g, "\n").trim();

const Prompt = memo(function Prompt({ e }: { e: BoardEvent }) {
  const [full, setFull] = useState(false);
  const [thread, body] = splitThread(e.body || "");
  const files = useMentioned(body).length > 0;
  const said = files ? withoutFileNote(body) : body;
  const short = cut(said, 4, 300); // you wrote it: a reminder is enough
  return (
    <div className="ln you">
      <span className="ts m">{hhmm(e.ts)}</span>
      <div className="tx">
        <span className="who">You</span><Markdown text={full || !short ? said : short} />
        {short && <button type="button" className="more-btn" onClick={() => setFull(!full)}>{full ? "Show less" : "Show more"}</button>}
        <MessageMedia text={body} />
        {thread && <details className="before"><summary>Thread before this</summary><Markdown text={thread} /><MessageMedia text={thread} small /></details>}
      </div>
    </div>
  );
});

export function Log({ events, outbox, onRetry, working, older, prepended = 0 }: {
  events: BoardEvent[]; outbox: OutboxItem[]; onRetry: (id: string) => void; working: boolean; older?: Older; prepended?: number;
}) {
  const blocks = useMemo(() => condense(events, working, -prepended), [events, working, prepended]);
  // Which steps blocks are open lives here, so it survives a block being rebuilt as earlier events load.
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const toggle = useMemo(() => (key: string) => setOpen((o) => {
    const n = new Set(o);
    if (n.has(key)) n.delete(key); else n.add(key);
    return n;
  }), []);
  // The leading turn ("s-lead") gets its real key once its message loads: carry an open state across.
  const lead = blocks.find((b): b is Extract<Block, { kind: "steps" }> => b.key === "s-lead");
  const prevLead = useRef<BoardEvent | undefined>(undefined); // an event the leading turn held
  if (prevLead.current && !lead && open.has("s-lead")) {
    const held = prevLead.current;
    const home = blocks.find((b) => b.kind === "steps" && b.events.includes(held));
    const n = new Set(open);
    n.delete("s-lead");
    if (home) n.add(home.key);
    setOpen(n);
  }
  prevLead.current = lead?.events.at(-1);
  const last = blocks.findLast((b) => b.kind === "answer");
  const steps = blocks.filter((b) => b.kind === "steps").map((b) => b.key);
  const allOpen = steps.length > 0 && steps.every((k) => open.has(k));
  return (
    <div className="log" aria-live="polite">
      {steps.length > 1 && (
        <div className="log-tools"><button type="button" className="link" onClick={() => setOpen(new Set(allOpen ? [] : steps))}>{allOpen ? "Hide all steps" : "Show all steps"}</button></div>
      )}
      {older?.has && (
        <div className="earlier">
          {older.loading ? <span>Loading earlier messages…</span> : (
            <button type="button" className="link" onClick={() => void older.load()}>Load earlier messages</button>
          )}
        </div>
      )}
      {blocks.map((b) =>
        b.kind === "prompt" ? <Prompt key={b.key} e={b.event} /> : b.kind === "answer" ? <Answer key={b.key} e={b.event} latest={b === last} /> : b.kind === "note" ? <Note key={b.key} e={b.event} /> : <Steps key={b.key} block={b} open={open.has(b.key)} onToggle={toggle} />,
      )}
      {outbox.map((o) => (
        <div key={o.id} className={`ln you pending ${o.state}`}>
          <span className="ts m">{new Date(o.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" })}</span>
          <div className="tx">
            <span className="who">You</span><Markdown text={withoutFileNote(o.text)} />
            {filesIn(o.text) && <div className="state m">Attached: {filesIn(o.text)}</div>}
            <div className="state m">
              {o.state === "sending" && "Sending"}
              {o.state === "sent" && (o.final ? "Sent to the Slack thread" : "Sent")}
              {o.state === "unconfirmed" && <>Not confirmed by the agent yet. <button type="button" className="link" onClick={() => onRetry(o.id)}>Retry</button></>}
              {o.state === "failed" && <>Not sent: {o.error}. <button type="button" className="link" onClick={() => onRetry(o.id)}>Retry</button></>}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
