import { render } from "@testing-library/react";
import { useRef } from "react";
import { useScrollMemory } from "./scrollMemory";

function Pane({ id }: { id: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useScrollMemory(id, ref);
  return <div ref={ref} data-testid="pane" />;
}

it("puts a pane back where you left it", () => {
  const first = render(<Pane id="home" />);
  const pane = first.getByTestId("pane");
  pane.scrollTop = 420;
  pane.dispatchEvent(new Event("scroll"));
  first.unmount();
  const again = render(<Pane id="home" />);
  expect(again.getByTestId("pane").scrollTop).toBe(420);
});
