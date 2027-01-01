// Only the fields v2 reads, as cos/server.py sends them. Times are epoch seconds.
export type Card = {
  headline?: string; do_label?: string; recommend?: string; needs_you?: string; did?: string;
  result?: string; risk?: string; next?: string; do_it?: string; title?: string; topic?: string;
};
export type LoopEvent = { stage: string; at: number; note?: string; evidence?: string; regressed?: boolean };
export type Loop = {
  id?: string; stage?: string; stalled?: boolean; regressed?: boolean; status?: string; title?: string;
  history?: LoopEvent[]; links?: Record<string, string> | string[]; created_at?: number; stage_at?: number;
};
export type HomeRow = {
  key: string; kind: "agent" | "run" | "loop" | "mention"; title: string; href: string; at: number;
  age?: number | null; opened?: number | null; line?: string | null; last_text?: string | null;
  needs?: string; attention?: string | null; status?: string | null; question?: string; recommend?: string;
  do_it?: string; card?: Card | null; loop?: Loop | null; source?: string | null; repo?: string | null;
  run_id?: string | null; session?: string; pane_id?: string; slack_href?: string | null; pr_href?: string | null;
  stage_label?: string; result?: string | null; urgent?: boolean; loop_ids?: string[]; task?: TaskRow; reminded_at?: number; also?: { key: string; at?: number }[]; mention?: Mention | null;
};
export type Mention = { id: string; draft_reply?: string; sent_text?: string; neo_task?: string; evidence?: string };
export type Home = {
  now: number; since: number | null; counts: Record<string, number>;
  decide: HomeRow[]; in_flight: HomeRow[]; others: HomeRow[]; moved: HomeRow[]; regressed: HomeRow[];
  monitoring?: HomeRow[]; unfinished?: HomeRow[];
  reviews?: HomeRow[]; later?: number; closable?: number; // finished tasks whose PR waits for you; how many items you put off; tasks with nothing left to do
};
export type AgentRow = {
  session: string; pane_id: string; session_id?: string; title?: string; name?: string; status: string;
  last_text?: string; repo?: string; cwd?: string; engine?: string; last_active?: number; run_id?: string | null; attention?: string;
};
export type RunRow = {
  id: string; title?: string; prompt?: string; status?: string; created_at?: number | string; updated_at?: number | string; cost_usd?: number;
  source?: string; kind?: string | null; cwd?: string;
};
// GET /api/tasks (cos/tasks.py): a task you started, where it stands and where it lives.
export type TaskRow = {
  id: string | null; title: string; bucket: "running" | "needs" | "waiting" | "done" | "stopped" | "failed"; word: string; line: string;
  source?: string | null; kind?: string | null; repo?: string; cost?: number | null; slack?: string | null; at: number; live: boolean;
  doing?: { line: string; said: string; step: string; step_at?: string | null } | null; // cos/progress.py, while it runs
  group?: "you" | "progress" | "close"; // what it asks of you now (cos/outcomes.py): something, nothing yet, or nothing any more
  headline?: string; prs?: TaskPr[]; later?: number; reminded_at?: number; // later: you put it off until then
  session?: string; pane?: string; sid?: string | null; closed?: boolean; by_neo?: boolean; // closed: you took it off your list; by_neo: no id, but Neo started it
};
// A pull request the task opened. deploy: live, none (nothing to deploy), waiting (merged, prod is older), unknown (no proof).
export type TaskPr = { url: string; number: number; repo: string; state: "OPEN" | "MERGED" | "CLOSED"; ci?: string | null; deploy?: "live" | "none" | "waiting" | "unknown" | null; draft?: boolean; review?: string };
export type TaskList = { rows: TaskRow[]; total: number };
type Tone = "ok" | "new" | "changed" | "broken" | "unsure" | "neutral";
// cos/digest.py SCHEMA: the summary beside a session, filled by a model and drawn here.
export type DigestData = {
  kind: string; state: "working" | "needs_you" | "blocked" | "done" | "failed" | "stopped"; state_note: string; intent: string;
  outcome_result: "worked" | "partial" | "failed" | "unclear" | "pending"; outcome_headline: string; needs_you: string;
  plan: { step: string; status: "done" | "doing" | "todo" | "failed" | "skipped"; note: string }[];
  chain: { title: string; nodes: { label: string; detail: string; tone: Tone; via: string }[] };
  options: { name: string; picked: boolean; pros: string; cons: string }[]; choice_why: string; choice_flip: string;
  numbers: { value: string; label: string; tone: Tone }[];
  changes: { path: string; added: number | null; removed: number | null; kind: "new" | "edited" | "deleted" }[];
  checks: { label: string; status: "pass" | "fail" | "pending" | "none"; url: string }[];
  timeline: { when: string; event: string; tone: Tone }[];
  next: string; confidence: "high" | "medium" | "low"; confidence_why: string; evidence: { label: string; url: string }[];
};
export type DigestStatus = {
  status: "ready" | "writing" | "none"; data?: DigestData | null; made_at?: number; stale?: boolean; writing?: boolean;
  failed?: boolean; skipped?: boolean;
};
export type Overview = {
  agents: AgentRow[]; runs: RunRow[]; tasks?: RunRow[]; viewer?: { owner?: boolean; name?: string; role?: string }; default_engine?: string;
};
export type BoardEvent = { kind: string; title?: string; body?: string; ts?: number | string; data?: unknown };
export type AgentDetail = AgentRow & {
  events: BoardEvent[]; events_from?: number; card?: Card | null; card_key?: string; slack_url?: string | null;
};
export type Notifications = { paused: boolean; until?: number | "forever" | null; text: string };
export type SettingsData = { default_engine: string; notifications?: Notifications };
export type Usage = {
  today_usd?: number; week_usd?: number; runs_today?: number;
  claude_limits?: { windows?: Record<string, { used?: number; resets_at?: number }> };
};
export type PullRequest = {
  number: number; repo: string; repo_name: string; title: string; url: string; ci?: string | null; review?: string | null;
  draft?: boolean; size?: number; updated_at?: string; branch?: string; author?: string;
};
export type WorkData = { mine: PullRequest[]; error?: string | null; fetched_at?: number };
export type Finding = {
  id: string; watch_id: string; watch: string; key?: string; title: string; what?: string; evidence?: string; link?: string;
  repo?: string; next_step?: string; severity: "high" | "medium" | "low" | string; status: "new" | "working" | "dismissed" | string;
  first_seen?: string; last_seen?: string; status_at?: string; times_seen?: number; run_id?: string | null;
  work?: { run_id?: string | null; session?: string | null; pane_id?: string | null } | null; task?: string; cwd?: string; in_repo?: boolean;
  closed_why?: string; recheck?: string; later?: number;
};
export type Watch = {
  id: string; name: string; every: number; hours: "work" | "always" | string; enabled: boolean; instructions: string;
  running?: boolean; open?: number; blind?: string;
  last_run?: { id: string; status: string; created_at: string; watch_summary?: string; cost_usd?: number } | null;
};
export type SystemWatch = {
  id: string; name: string; kind?: string; loaded?: boolean | null; running?: boolean; last_exit?: number | null; last_run?: string | null;
  schedule: string; blind?: string; summary?: string; about?: string; open?: number; breaches?: { key: string; since?: string; detail?: string }[];
};
export type WatchData = { watches: Watch[]; findings: Finding[]; templates: { name: string; instructions: string }[]; system?: SystemWatch[];
  closed?: Finding[]; closed_total?: number; later?: Finding[] };
export type PastRow = { path: string; engine: string; mtime: number; title: string; cwd?: string; repo?: string; session_id?: string;
  hits?: { who: string; text: string; ts?: number }[] };
export type PastSearch = { results: PastRow[]; searched: number; total: number; next_before?: number | null };
export type PastDetail = PastRow & { events: BoardEvent[] };
export type Proposal = { n: number; kind: string; text: string; why?: string; repo?: string; applied?: boolean;
  merges?: { file: string; text: string; drop: string[] }[] };
export type Review = { id: string; date: string; stepped: number; runs: number; buckets: Record<string, number>; failed?: number; blocks?: number;
  posted?: boolean; proposals: Proposal[] };
export type MemoryData = { dir?: string; files: { name: string; entries: { text: string; meta?: unknown }[] }[]; review?: Review | null };
