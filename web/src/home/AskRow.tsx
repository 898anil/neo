import type { Ask } from "./glance";

type Props = { ask: Ask; n: number; selected: boolean; onPrimary: () => void; onSecondary: () => void; onOpen: () => void; onSelect: () => void };

export function AskRow({ ask, n, selected, onPrimary, onSecondary, onOpen, onSelect }: Props) {
  return (
    <div className={`ask${selected ? " sel" : ""}`} role="option" aria-selected={selected} onMouseEnter={onSelect}>
      <span className={`sev ${ask.severity}`} aria-label={ask.severity === "err" ? "Blocked or failed" : "Needs a decision"} />
      <button type="button" className="what-why" onClick={onOpen}>
        <span className="what ellipsis">{ask.headline}</span>
        <span className="why ellipsis">{ask.why}</span>
      </button>
      <span className="acts">
        <button type="button" className="btn pri" onClick={onPrimary}>
          {ask.primary.label} {n <= 9 && <kbd>{n}</kbd>}
        </button>
        <button type="button" className="btn" onClick={onSecondary}>{ask.secondary.label}</button>
      </span>
    </div>
  );
}
