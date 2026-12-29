import { fireEvent, render, screen } from "@testing-library/react";
import { Composer } from "./Composer";

it("a quick answer is written, not sent", () => {
  const onSend = vi.fn();
  render(<Composer onSend={onSend} placeholder="Reply" quick />);
  fireEvent.click(screen.getByRole("button", { name: "Yes, go ahead" }));
  expect(onSend).not.toHaveBeenCalled();
  expect(screen.getByRole("textbox")).toHaveValue("Yes, go ahead");
  expect(screen.queryByRole("group", { name: "Quick answers" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Send/ }));
  expect(onSend).toHaveBeenCalledWith("Yes, go ahead");
});
