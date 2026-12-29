import type { Usage } from "../api/types";
import { usePoll } from "../api/usePoll";

const WINDOWS: [string, string][] = [["five_hour", "5-hour limit"], ["seven_day", "7-day limit"]];
const money = (n: number, cents: boolean) =>
  `$${n.toLocaleString("en-US", { minimumFractionDigits: cents ? 2 : 0, maximumFractionDigits: cents ? 2 : 0 })}`;
const resets = (at?: number) =>
  at ? `resets ${new Date(at * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })}` : "";

// What Neo spent and how much of the Claude plan's limits is used.
export function UsageGauge() {
  const u = usePoll<Usage>("/api/usage", 60000).data;
  if (!u) return null;
  const w = u.claude_limits?.windows || {};
  return (
    <div className="usage">
      <div className="r"><span>Spent today</span><b className="num">{money(u.today_usd || 0, true)}</b></div>
      <div className="r"><span>This week</span><b className="num">{money(u.week_usd || 0, false)}</b></div>
      {WINDOWS.filter(([k]) => w[k]).map(([k, label]) => {
        const pct = Math.round((w[k].used || 0) * 100);
        return (
          <div key={k} className={`limit${pct >= 85 ? " hot" : ""}`}>
            <div className="r"><span>{label}</span><b className="num">{pct}%</b></div>
            <div className="bar" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}><i style={{ width: `${pct}%` }} /></div>
            <small>{resets(w[k].resets_at)}</small>
          </div>
        );
      })}
    </div>
  );
}
