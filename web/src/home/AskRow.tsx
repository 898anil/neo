import type { Ask } from "./glance";
import { Later } from "./Later";
import type { When } from "./times";

type Props = { ask: Ask; n: number; selected: boolean; onPrimary: () => void; onSecondary: () => void; onOpen: () => void; onSelect: () => void;
  onLater: (w: When) => void; laterOpen: boolean; setLaterOpen: (o: boolean) => void };

const SHAPE: Record<Ask["kind"], [string, string]> = { // what it is, drawn
  pr: ["Pull request", "M6 8.5v7M6 3.5a2.500 2.500 0 1 0 0 5a2.500 2.500 0 1 0 0-5M6 15.500a2.500 2.500 0 1 0 0 5a2.500 2.500 0 1 0 0-5M18 15.500a2.500 2.500 0 1 0 0 5a2.500 2.500 0 1 0 0-5M18 15.500V9a3 3 0 0 0-3-3h-3M14 3.500L11.500 6L14 8.500"],
  question: ["Question", "M4 5h16v11H10l-5 4v-4H4z"],
  failed: ["Failed", "M12 4L2.500 20h19zM12 10v4.500M12 17.200v.1"],
  stopped: ["Stopped early", "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M10 9v6M14 9v6"],
};

// The first few are cards, the rest are lines under them.
export function AskRow({ card, ...p }: Props & { card: boolean }) {
  const { ask, n, selected, onPrimary, onSecondary, onOpen, onSelect, onLater, laterOpen, setLaterOpen } = p;
  const [name, path] = SHAPE[ask.kind];
  return (
    <div className={`ask ${card ? "card" : "line"}${selected ? " sel" : ""}`} role="option" aria-selected={selected} onMouseEnter={onSelect}>
      <svg className={`shape ${ask.severity}`} viewBox="0 0 24 24" role="img" aria-label={name}><path d={path} /></svg>
      <button type="button" className="what-why" onClick={onOpen} title={ask.why}>
        <span className="what">{ask.reminded && <span className="reminded">Reminder</span>}{ask.headline}</span>
        <span className="why">{ask.why}</span>
      </button>
      {card && ask.steps && (
        <ol className="track" aria-label="How far it is">
          {ask.steps.map((s) => <li key={s.name} className={s.state}><i />{s.name}</li>)}
        </ol>
      )}
      <span className="acts">
        <button type="button" className="btn pri" onClick={onPrimary}>
          {ask.primary.label} {n <= 9 && <kbd>{n}</kbd>}
        </button>
        <Later title={ask.headline} onPick={onLater} open={laterOpen} setOpen={setLaterOpen} />
        <button type="button" className="btn" onClick={onSecondary}>{ask.secondary.label}</button>
      </span>
    </div>
  );
}

export function Asleep() {
  return (
    <svg className="asleep" viewBox="0 0 48 48" aria-hidden>
      <path d="M24 11V5M24 2.600a1.400 1.400 0 1 0 0 2.800a1.400 1.400 0 1 0 0-2.800M17 11h14a10 10 0 0 1 10 10v9a10 10 0 0 1-10 10H17A10 10 0 0 1 7 30v-9a10 10 0 0 1 10-10M15 25c1.500 2 4.500 2 6 0M27 25c1.500 2 4.500 2 6 0M21 33h6" />
    </svg>
  );
}
