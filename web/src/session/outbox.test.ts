import type { BoardEvent } from "../api/types";
import { CONFIRM_MS, reconcile, type OutboxItem } from "./outbox";

const T0 = 1_000_000;
const item = (over: Partial<OutboxItem> = {}): OutboxItem => ({ id: "1", text: "run the tests", at: T0, state: "sent", ...over });
const prompt = (body: string, ts?: number | string): BoardEvent => ({ kind: "prompt", body, ts });

it("drops an entry once its prompt arrives", () => {
  expect(reconcile([item()], [prompt(" run the tests \n", T0 / 1000 + 2)], T0 + 3000)).toEqual([]);
});

it("keeps an unmatched entry while it is fresh", () => {
  expect(reconcile([item()], [prompt("something else", T0 / 1000 + 1)], T0 + 5000)).toEqual([item()]);
});

it("marks it not confirmed after 30 seconds", () => {
  expect(reconcile([item()], [], T0 + 31_000)[0].state).toBe("unconfirmed");
});

it("ignores a matching prompt from before it was sent", () => {
  expect(reconcile([item()], [prompt("run the tests", T0 / 1000 - 600)], T0 + 1000)).toHaveLength(1);
  expect(reconcile([item()], [prompt("run the tests", new Date(T0 - 600_000).toISOString())], T0 + 1000)).toHaveLength(1);
});

it("accepts a matching prompt without a time", () => {
  expect(reconcile([item()], [prompt("run the tests")], T0 + 1000)).toEqual([]);
});

it("leaves sending and failed entries alone", () => {
  const items = [item({ id: "a", state: "sending" }), item({ id: "b", state: "failed" })];
  expect(reconcile(items, [], T0 + 60_000)).toEqual(items);
});

it("a reply that is answered elsewhere never asks to be sent again", () => {
  const sent: OutboxItem = { id: "1", text: "go on", at: 0, state: "sent", final: true };
  expect(reconcile([sent], [], CONFIRM_MS * 10)).toEqual([sent]);
});
