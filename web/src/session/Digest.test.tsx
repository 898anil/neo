import { render, screen } from "@testing-library/react";
import { DigestView } from "./Digest";
import type { DigestData } from "../api/types";

const data: DigestData = {
  kind: "rca", state: "needs_you", state_note: "waiting on your call", intent: "Find why login fails",
  outcome_result: "partial", outcome_headline: "Expired signing key in stage", needs_you: "Approve rotating the key",
  plan: [
    { step: "Read the error logs", status: "done", note: "401s since 09:10" },
    { step: "Rotate the key", status: "todo", note: "" },
  ],
  chain: { title: "", nodes: [] }, options: [], choice_why: "", choice_flip: "",
  numbers: [{ value: "412", label: "failed logins", tone: "broken" }],
  changes: [], checks: [{ label: "CI", status: "pass", url: "https://ci.example/1" }], timeline: [],
  next: "Rotate, then watch logins for 10 minutes", confidence: "high", confidence_why: "", evidence: [{ label: "Log query", url: "https://logs.example/q" }],
};

it("leads with the outcome and what it needs from you", () => {
  render(<DigestView data={data} />);
  expect(screen.getByRole("heading", { name: "Expired signing key in stage" })).toBeInTheDocument();
  expect(screen.getByText("Approve rotating the key")).toBeInTheDocument();
  expect(screen.getByText("Needs you")).toBeInTheDocument();
});

it("shows the plan as a checklist with where each step stands", () => {
  render(<DigestView data={data} />);
  const items = screen.getAllByRole("listitem").filter((li) => li.closest(".plan"));
  expect(items.map((li) => li.getAttribute("data-status"))).toEqual(["done", "todo"]);
  expect(screen.getByText("1 of 2 done")).toBeInTheDocument();
});

it("shows numbers, checks, evidence and what's next", () => {
  render(<DigestView data={data} />);
  expect(screen.getByText("412")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Log query" })).toHaveAttribute("href", "https://logs.example/q");
  expect(screen.getByText("Rotate, then watch logins for 10 minutes")).toBeInTheDocument();
});

it("leaves out sections the digest has nothing for", () => {
  render(<DigestView data={{ ...data, needs_you: "", plan: [], numbers: [], checks: [], evidence: [], next: "" }} />);
  expect(screen.queryByText("Needs you")).toBeNull();
  expect(screen.queryByText(/of \d+ done/)).toBeNull();
});

it("folds a long list of changed files into one line", () => {
  const changes = Array.from({ length: 6 }, (_, i) => ({ path: `src/f${i}.ts`, added: 1, removed: 0, kind: "edited" as const }));
  render(<DigestView data={{ ...data, changes }} />);
  expect(screen.getByText("6 files changed")).toBeInTheDocument();
  expect(screen.queryByText("src/f0.ts")).not.toBeVisible();
});

it("does not raise Needs you when the summary says nothing is needed", () => {
  render(<DigestView data={{ ...data, needs_you: "Nothing now. Prod promote will need your go later." }} />);
  expect(screen.queryByText("Needs you")).toBeNull();
});
