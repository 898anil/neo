// A live run (runtime herdr) is a terminal agent: Neo takes messages for it only through its pane, so it
// opens as that agent. Pinned to its conversation id, so a pane reused by another session shows as ended.
export type LiveFields = { id: string; runtime?: string; status?: string; herdr_session?: string; herdr_pane?: string; session_id?: string | null };

export const isLive = (m: LiveFields) => !!m.runtime && m.runtime !== "headless";

export function liveTarget(m: LiveFields): string | null {
  if (!isLive(m) || !m.herdr_session || !m.herdr_pane || m.status === "closed") return null;
  const e = encodeURIComponent;
  return `#/agent/${e(m.herdr_session)}/${e(m.herdr_pane)}${m.session_id ? `/${e(m.session_id)}` : ""}`;
}

// Which run sent you to an agent page. If that pane has moved on to another conversation, the ended page
// links back to this run (its log), not to whatever the pane runs now.
const cameFrom = new Map<string, string>();
export const rememberLive = (target: string, runId: string) => { cameFrom.set(target, runId); };
export const liveRunFor = (target: string) => cameFrom.get(target);
