import type { Glance } from "./glance";
import { UsageGauge } from "../settings/Usage";

export function Rail({ g }: { g: Glance }) {
  const h = g.handled;
  return (
    <aside className="rail">
      <div>
        <div className="big num">{h.total}</div>
        <div className="cap">handled without you since you last looked</div>
      </div>
      <div className="closed">
        <div><b className="num">{h.alerts}</b> alerts checked and closed</div>
        <div><b className="num">{h.verified}</b> fixes verified in prod</div>
        <div><b className="num">{h.answered}</b> questions answered for the team</div>
      </div>
      <div>
        <div className={`big small num${g.overdue ? " late" : ""}`}>{g.overdue}</div>
        <div className="cap">waiting on you over a day</div>
      </div>
      <UsageGauge />
    </aside>
  );
}
