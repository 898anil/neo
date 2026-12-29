import type { BoardEvent } from "../api/types";
import { tsMillis } from "./events";

export type OutboxItem = { id: string; text: string; at: number; state: "sending" | "sent" | "unconfirmed" | "failed"; error?: string;
  final?: boolean }; // final: its answer comes elsewhere (a reopened run), so there is nothing to confirm here

export const CONFIRM_MS = 30_000;
const CLOCK_SLACK_MS = 120_000; // the agent's clock and ours may differ a little

// A message you sent shows at once; it leaves the outbox when the agent's own copy of it appears.
export function reconcile(outbox: OutboxItem[], events: BoardEvent[], now: number): OutboxItem[] {
  const prompts = events.filter((e) => e.kind === "prompt");
  return outbox.flatMap((item) => {
    if (item.state === "sending" || item.state === "failed" || item.final) return [item];
    const text = item.text.trim();
    const arrived = prompts.some((p) => {
      if ((p.body || "").trim() !== text) return false;
      const at = tsMillis(p.ts);
      return at === null || at >= item.at - CLOCK_SLACK_MS;
    });
    if (arrived) return [];
    if (item.state === "sent" && now - item.at > CONFIRM_MS) return [{ ...item, state: "unconfirmed" as const }];
    return [item];
  });
}
