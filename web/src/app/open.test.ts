import { rowHref } from "./open";

it("adds the session id to agent links so a reused pane is caught", () => {
  expect(rowHref("agent:f214ff70-c9", "#/agent/neo/w4%3Ap1")).toBe("#/agent/neo/w4%3Ap1/f214ff70-c9");
});
it("keeps run links and sends other rows to the item reader", () => {
  expect(rowHref("run:1", "#/run/1")).toBe("#/run/1");
  expect(rowHref("loop:ab", "https://github.com/x/y/pull/1")).toBe("#/item/loop%3Aab");
});
