import type { BoardEvent } from "../api/types";
import { condense } from "./condense";

const p = (body: string): BoardEvent => ({ kind: "prompt", title: "You", body });
const t = (body: string): BoardEvent => ({ kind: "text", title: "Claude", body });
const call = (title: string, body = "x"): BoardEvent => ({ kind: "tool_call", title, body });
const res = (body = "ok"): BoardEvent => ({ kind: "tool_result", body });
const noise = (kind: string): BoardEvent => ({ kind, body: "" });

it("keeps the agent's notes in view and folds only the tool calls between them", () => {
  const blocks = condense([p("fix it"), noise("session"), t("Looking."), call("Bash"), res(), call("Read"), res(), t("Found it."), call("Bash"), res(), t("Fixed the test.")], false);
  expect(blocks.map((b) => b.kind)).toEqual(["prompt", "note", "steps", "note", "steps", "answer"]);
  const first = blocks[2];
  expect(first.kind === "steps" && first.count).toBe(2);
  expect(first.kind === "steps" && first.events).toHaveLength(4);
  expect(blocks[3].kind === "note" && blocks[3].event.body).toBe("Found it.");
  expect(blocks[5].kind === "answer" && blocks[5].event.body).toBe("Fixed the test.");
});

it("says what the tools did, not only their names", () => {
  const blocks = condense([p("go"),
    call("Bash", "cd ~/code/shop-api && timeout 1200 poetry run pytest tests/unit -q\nmore"), res(),
    call("Read", "/home/x/code/shop-api/services/chat/test_action.py"), res(),
    call("ToolSearch", "select:Foo"), res(),
    call("mcp__claude_ai_Slack__slack_send_message", "{}"), res(),
    call("mcp__claude_ai_Google_Drive__share_file", "{}"), res(),
    t("Done.")], false);
  const steps = blocks[1];
  expect(steps.kind === "steps" && steps.what).toEqual(["timeout 1200 poetry run pytest tests/unit -q", "read test_action.py", "Slack: send message", "Google Drive: share file"]);
  expect(steps.kind === "steps" && steps.count).toBe(5);
});

it("names repeated tools once", () => {
  const blocks = condense([p("go"), call("Read", "a/b.ts"), res(), call("Read", "a/b.ts"), res(), t("Done.")], false);
  expect(blocks[1].kind === "steps" && blocks[1].what).toEqual(["read b.ts"]);
});

it("a turn with only a reply has no steps block", () => {
  expect(condense([p("hi"), t("Hello.")], false).map((b) => b.kind)).toEqual(["prompt", "answer"]);
});

it("while the agent works, the last turn has no reply yet and shows its live step", () => {
  const blocks = condense([p("go"), t("Starting."), call("Bash", "npm test\nmore")], true);
  expect(blocks.map((b) => b.kind)).toEqual(["prompt", "note", "steps"]);
  const steps = blocks[2];
  expect(steps.kind === "steps" && steps.live).toBe("npm test");
});

it("a finished turn that ended on a tool still shows its steps, without a reply", () => {
  expect(condense([p("go"), call("Bash"), res()], false).map((b) => b.kind)).toEqual(["prompt", "steps"]);
});

it("keeps each turn separate and gives blocks stable keys", () => {
  const blocks = condense([p("a"), call("Bash"), t("A done."), p("b"), t("B done.")], false);
  expect(blocks.map((b) => b.kind)).toEqual(["prompt", "steps", "answer", "prompt", "answer"]);
  expect(new Set(blocks.map((b) => b.key)).size).toBe(5);
  expect(condense([p("a"), call("Bash"), t("A done."), p("b")], false).map((b) => b.key)).toEqual(blocks.slice(0, 4).map((b) => b.key));
});

it("work before any prompt is still shown", () => {
  expect(condense([call("Bash"), t("Started from Slack.")], false).map((b) => b.kind)).toEqual(["steps", "answer"]);
});

it("shows a live step as plain text, without link syntax", () => {
  const blocks = condense([p("go"), call("Bash", "gh pr view [shop-api#16212](https://github.com/x/pull/16212) **now**")], true);
  expect(blocks[1].kind === "steps" && blocks[1].live).toBe("gh pr view shop-api#16212 now");
});

it("while working, the latest note is a note, not the reply", () => {
  expect(condense([p("go"), call("Bash"), res(), t("Tests pass, now the docs.")], true).map((b) => b.kind)).toEqual(["prompt", "steps", "note"]);
});

it("keys stay the same when earlier events are added in front", () => {
  const later = [p("b"), t("B done.")];
  const before = condense(later, false, 0).map((b) => b.key);
  const after = condense([p("a"), t("A done."), ...later], false, -2).map((b) => b.key);
  expect(after.slice(2)).toEqual(before);
});
