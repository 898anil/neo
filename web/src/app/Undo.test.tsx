import { act, fireEvent, render, screen } from "@testing-library/react";
import { UndoProvider, useUndo } from "./Undo";

function Buttons({ runs }: { runs: Record<string, () => Promise<unknown>> }) {
  const { schedule } = useUndo();
  return <>{Object.entries(runs).map(([k, run]) => <button key={k} onClick={() => schedule(k, run)}>{`do ${k}`}</button>)}</>;
}
const wait = (ms: number) => act(() => new Promise((r) => setTimeout(r, ms)));

it("removes Undo once the action is on its way", async () => {
  const run = vi.fn(() => new Promise(() => {}));
  render(<UndoProvider delayMs={20}><Buttons runs={{ a: run }} /></UndoProvider>);
  fireEvent.click(screen.getByText("do a"));
  await wait(60);
  expect(run).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  expect(screen.getByRole("status", { name: "Undo" })).toHaveTextContent("Sending");
});

it("sends the pending action at once when a second one is scheduled", async () => {
  const a = vi.fn(() => Promise.resolve());
  const b = vi.fn(() => Promise.resolve());
  render(<UndoProvider delayMs={200}><Buttons runs={{ a, b }} /></UndoProvider>);
  fireEvent.click(screen.getByText("do a"));
  fireEvent.click(screen.getByText("do b"));
  expect(a).toHaveBeenCalledTimes(1);
  expect(b).not.toHaveBeenCalled();
  expect(screen.getByRole("status", { name: "Undo" })).toHaveTextContent("b");
});
