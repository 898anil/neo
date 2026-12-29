import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { CloseSession, Rename } from "./SessionTools";

afterEach(cleanup);

it("renames on Enter", async () => {
  const save = vi.fn(() => Promise.resolve());
  render(<Rename title="Fix the login" save={save} />);
  fireEvent.click(screen.getByRole("button", { name: "Rename" }));
  const box = screen.getByLabelText("Name");
  fireEvent.change(box, { target: { value: "Login test fix" } });
  fireEvent.keyDown(box, { key: "Enter" });
  await waitFor(() => expect(save).toHaveBeenCalledWith("Login test fix"));
  await waitFor(() => expect(screen.queryByLabelText("Name")).toBeNull());
});

it("Escape keeps the old name", () => {
  const save = vi.fn(() => Promise.resolve());
  render(<Rename title="Fix the login" save={save} />);
  fireEvent.click(screen.getByRole("button", { name: "Rename" }));
  fireEvent.keyDown(screen.getByLabelText("Name"), { key: "Escape" });
  expect(save).not.toHaveBeenCalled();
  expect(screen.queryByLabelText("Name")).toBeNull();
});

it("a task needs a name, an agent may go back to its own", () => {
  const { rerender } = render(<Rename title="x" save={() => Promise.resolve()} required />);
  fireEvent.click(screen.getByRole("button", { name: "Rename" }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "  " } });
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  rerender(<Rename title="x" save={() => Promise.resolve()} />);
  expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
});

it("shows why a rename failed and keeps the box open", async () => {
  render(<Rename title="x" save={() => Promise.reject(new Error("no such run"))} />);
  fireEvent.click(screen.getByRole("button", { name: "Rename" }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "y" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("no such run");
  expect(screen.getByLabelText("Name")).toBeInTheDocument();
});

it("an idle session closes at once", () => {
  const close = vi.fn();
  render(<CloseSession close={close} />);
  fireEvent.click(screen.getByRole("button", { name: "Close session" }));
  expect(close).toHaveBeenCalledOnce();
});

it("asks before closing a session that is still working", async () => {
  const close = vi.fn();
  render(<CloseSession working close={close} />);
  fireEvent.click(screen.getByRole("button", { name: "Close session" }));
  expect(screen.getByText(/still working/)).toBeInTheDocument();
  expect(close).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Keep it" }));
  expect(screen.queryByText(/still working/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Close session" }));
  fireEvent.click(screen.getByRole("button", { name: "Close it" }));
  await waitFor(() => expect(close).toHaveBeenCalled());
});
