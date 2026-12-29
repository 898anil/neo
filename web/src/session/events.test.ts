import type { BoardEvent } from "../api/types";
import { eventSig, mergeEvents } from "./events";

const ev = (kind: string, body = "", title = ""): BoardEvent => ({ kind, body, title });

it("signs an event the way the server does, counting code points", () => {
  expect(eventSig(ev("text", "héllo 🙂", "Claude"))).toBe("text|Claude|7");
  expect(eventSig({ kind: "tool_call" })).toBe("tool_call||0");
});

it("appends from events_from and keeps untouched events", () => {
  const have = [ev("prompt", "hi"), ev("text", "hello")];
  const next = mergeEvents(have, { events: [ev("tool_call", "ls")], events_from: 2 });
  expect(next).toHaveLength(3);
  expect(next[0]).toBe(have[0]);
  expect(next[1]).toBe(have[1]);
});

it("replaces everything when the server resends from zero", () => {
  const have = [ev("prompt", "hi"), ev("text", "old")];
  const next = mergeEvents(have, { events: [ev("prompt", "hi"), ev("text", "new")], events_from: 0 });
  expect(next.map((e) => e.body)).toEqual(["hi", "new"]);
});

it("keeps identity for resent events that did not change", () => {
  const have = [ev("prompt", "hi"), ev("text", "same")];
  const next = mergeEvents(have, { events: [ev("prompt", "hi"), ev("text", "same"), ev("text", "more")], events_from: 0 });
  expect(next[0]).toBe(have[0]);
  expect(next[1]).toBe(have[1]);
  expect(next).toHaveLength(3);
});

it("returns the same array when nothing is new", () => {
  const have = [ev("prompt", "hi")];
  expect(mergeEvents(have, { events: [], events_from: 1 })).toBe(have);
});
