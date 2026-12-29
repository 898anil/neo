import { fireEvent, render, screen } from "@testing-library/react";
import type { BoardEvent } from "../api/types";
import { Log } from "./Log";

const events: BoardEvent[] = [
  { kind: "prompt", title: "You", body: "fix the login test" },
  { kind: "text", title: "Claude", body: "Looking at the failing test." },
  { kind: "tool_call", title: "Bash", body: "npm test -- login" },
  { kind: "tool_result", body: "1 failed" },
  { kind: "tool_call", title: "Edit", body: "src/login.ts" },
  { kind: "text", title: "Claude", body: Array.from({ length: 30 }, (_, i) => `Line ${i + 1} of the reply.`).join("\n") },
];

it("shows your message, the agent's notes, one line for the tools, and the reply", () => {
  render(<Log events={events} outbox={[]} onRetry={() => {}} working={false} />);
  expect(screen.getByText("fix the login test")).toBeInTheDocument();
  expect(screen.getByText("Looking at the failing test.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /2 steps/ })).toHaveTextContent("npm test -- login, edit login.ts");
  expect(screen.queryByRole("button", { name: "Bash npm test -- login" })).toBeNull();
});

it("opens the steps on click", () => {
  render(<Log events={events} outbox={[]} onRetry={() => {}} working={false} />);
  fireEvent.click(screen.getByRole("button", { name: /2 steps/ }));
  expect(screen.getByRole("button", { name: "Bash npm test -- login" })).toBeInTheDocument();
  expect(screen.getByText("1 failed")).toBeInTheDocument();
});

it("cuts a long note and shows the rest on request", () => {
  const long = Array.from({ length: 10 }, (_, i) => `Note line ${i + 1}`).join("\n");
  render(<Log events={[{ kind: "prompt", title: "You", body: "go" }, { kind: "text", title: "Claude", body: long }, { kind: "tool_call", title: "Bash", body: "ls" }]} outbox={[]} onRetry={() => {}} working={false} />);
  expect(screen.getByText(/Note line 1\b/)).toBeInTheDocument();
  expect(screen.queryByText(/Note line 10/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show more" }));
  expect(screen.getByText(/Note line 10/)).toBeInTheDocument();
});

const LATER: BoardEvent[] = [{ kind: "prompt", title: "You", body: "thanks" }, { kind: "text", title: "Claude", body: "Welcome." }];

it("shows the latest reply whole", () => {
  render(<Log events={events} outbox={[]} onRetry={() => {}} working={false} />);
  expect(screen.getByTestId("answer")).toHaveTextContent("Line 30 of the reply.");
});

it("cuts an earlier long reply and shows the rest on request", () => {
  render(<Log events={[...events, ...LATER]} outbox={[]} onRetry={() => {}} working={false} />);
  const reply = screen.getAllByTestId("answer")[0];
  expect(reply).toHaveTextContent("Line 1 of the reply.");
  expect(reply).not.toHaveTextContent("Line 30 of the reply.");
  fireEvent.click(screen.getByRole("button", { name: "Show more" }));
  expect(screen.getAllByTestId("answer")[0]).toHaveTextContent("Line 30 of the reply.");
});

it("shows what the agent is doing right now while it works", () => {
  render(<Log events={events.slice(0, 5)} outbox={[]} onRetry={() => {}} working />);
  expect(screen.getByRole("button", { name: /2 steps/ })).toHaveTextContent("edit login.ts");
});

it("cuts a long message of yours too", () => {
  const long = Array.from({ length: 40 }, (_, i) => `Context line ${i + 1}`).join("\n");
  render(<Log events={[{ kind: "prompt", title: "You", body: long }]} outbox={[]} onRetry={() => {}} working={false} />);
  expect(screen.getByText(/Context line 1\b/)).toBeInTheDocument();
  expect(screen.queryByText(/Context line 40/)).toBeNull();
  expect(screen.getByRole("button", { name: "Show more" })).toBeInTheDocument();
});

it("cuts by length as well as by lines", () => {
  const para = Array.from({ length: 6 }, () => "word ".repeat(120)).join("\n");
  render(<Log events={[{ kind: "prompt", title: "You", body: para }, { kind: "text", title: "Claude", body: para }, ...LATER]} outbox={[]} onRetry={() => {}} working={false} />);
  const texts = screen.getAllByText(/word word/);
  expect(texts[0].textContent!.length).toBeLessThan(400);
  expect(screen.getAllByTestId("answer")[0].textContent!.length).toBeLessThan(800);
});

it("offers earlier messages when the run has more before what is shown", () => {
  const load = vi.fn(() => Promise.resolve());
  render(<Log events={events.slice(0, 2)} outbox={[]} onRetry={() => {}} working={false} older={{ has: true, loading: false, load }} />);
  fireEvent.click(screen.getByRole("button", { name: "Load earlier messages" }));
  expect(load).toHaveBeenCalled();
});

it("an open steps block stays open when earlier steps of the same turn load", () => {
  const recent: BoardEvent[] = [{ kind: "tool_call", title: "Bash", body: "late step" }, { kind: "text", title: "Claude", body: "Done." }];
  const earlier: BoardEvent[] = [{ kind: "tool_call", title: "Read", body: "early step" }];
  const prompt: BoardEvent[] = [{ kind: "prompt", title: "You", body: "do it" }];
  const { rerender } = render(<Log events={recent} outbox={[]} onRetry={() => {}} working={false} prepended={0} />);
  fireEvent.click(screen.getByRole("button", { name: /1 step/ }));
  expect(screen.getByRole("button", { name: "Bash late step" })).toBeInTheDocument();
  rerender(<Log events={[...earlier, ...recent]} outbox={[]} onRetry={() => {}} working={false} prepended={1} />);
  expect(screen.getByRole("button", { name: "Read early step" })).toBeInTheDocument();
  rerender(<Log events={[...prompt, ...earlier, ...recent]} outbox={[]} onRetry={() => {}} working={false} prepended={2} />);
  expect(screen.getByRole("button", { name: "Bash late step" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Read early step" })).toBeInTheDocument();
});

it("the open state follows its own turn when an older turn loads in the same page", () => {
  const recent: BoardEvent[] = [{ kind: "tool_call", title: "Bash", body: "late step" }, { kind: "text", title: "Claude", body: "Done." }];
  const page: BoardEvent[] = [
    { kind: "prompt", title: "You", body: "older ask" }, { kind: "tool_call", title: "Grep", body: "older step" }, { kind: "text", title: "Claude", body: "Old answer." },
    { kind: "prompt", title: "You", body: "do it" },
  ];
  const { rerender } = render(<Log events={recent} outbox={[]} onRetry={() => {}} working={false} prepended={0} />);
  fireEvent.click(screen.getByRole("button", { name: /1 step/ }));
  rerender(<Log events={[...page, ...recent]} outbox={[]} onRetry={() => {}} working={false} prepended={4} />);
  expect(screen.getByRole("button", { name: "Bash late step" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Grep older step" })).toBeNull();
});

it("an expanded step stays expanded on the same step when earlier steps load", () => {
  const recent: BoardEvent[] = [{ kind: "tool_call", title: "Bash", body: "npm test" }, { kind: "text", title: "Claude", body: "Done." }];
  const earlier: BoardEvent[] = [{ kind: "tool_call", title: "Read", body: "README.md" }];
  const { rerender } = render(<Log events={recent} outbox={[]} onRetry={() => {}} working={false} prepended={0} />);
  fireEvent.click(screen.getByRole("button", { name: /1 step/ }));
  fireEvent.click(screen.getByRole("button", { name: "Bash npm test" }));
  rerender(<Log events={[...earlier, ...recent]} outbox={[]} onRetry={() => {}} working={false} prepended={1} />);
  expect(screen.getByRole("button", { name: "Bash npm test" })).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByRole("button", { name: "Read README.md" })).toHaveAttribute("aria-expanded", "false");
});

it("draws a reply as Markdown with working links, and links in a command's output", () => {
  render(<Log events={[{ kind: "prompt", title: "You", body: "go" }, { kind: "tool_call", title: "Bash", body: "gh pr create" }, { kind: "tool_result", body: "https://github.com/o/r/pull/7" },
    { kind: "text", title: "Claude", body: "**Done.** See [the PR](https://github.com/o/r/pull/7)" }]} outbox={[]} onRetry={() => {}} working={false} />);
  expect(screen.getByRole("link", { name: "the PR" })).toHaveAttribute("href", "https://github.com/o/r/pull/7");
  expect(screen.getByText("Done.").tagName).toBe("STRONG");
  fireEvent.click(screen.getByRole("button", { name: /1 step/ }));
  expect(screen.getByRole("link", { name: "https://github.com/o/r/pull/7" })).toBeInTheDocument();
});

it("cutting inside a code block does not turn the rest into code", () => {
  const body = "```\n" + Array.from({ length: 20 }, (_, i) => `line ${i}`).join("\n") + "\n```\nafter";
  render(<Log events={[{ kind: "prompt", title: "You", body: "go" }, { kind: "text", title: "Claude", body }, ...LATER]} outbox={[]} onRetry={() => {}} working={false} />);
  expect(screen.getByRole("button", { name: "Show more" }).closest("pre")).toBeNull();
  expect(screen.getAllByTestId("answer")[0].querySelector("pre")).not.toBeNull();
});

it("shows what was asked, with the Slack thread before it folded away", () => {
  const body = "Here is the Slack thread so far (for context):\n(Speakers are Slack ids. Only the new message counts.)\nKim: old words\n\nNow respond to this new message directed at you:\nfix the export";
  render(<Log events={[{ kind: "prompt", title: "You", body }]} outbox={[]} onRetry={() => {}} working={false} />);
  expect(screen.getByText("fix the export")).toBeInTheDocument();
  expect(screen.queryByText(/Here is the Slack thread|Speakers are/)).toBeNull();
  expect(screen.getByText("Kim: old words").closest("details")).not.toHaveAttribute("open");
});
