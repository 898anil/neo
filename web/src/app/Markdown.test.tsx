import { render, screen } from "@testing-library/react";
import { Linkify, Markdown } from "./Markdown";

const hrefs = () => screen.queryAllByRole("link").map((a) => a.getAttribute("href"));

it("draws headings, lists, code and tables", () => {
  const { container } = render(<Markdown text={"## Result\n\n- **one**\n- two\n\n```\ncode here\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |"} />);
  expect(screen.getByRole("heading", { name: "Result" })).toBeInTheDocument();
  expect(screen.getAllByRole("listitem")).toHaveLength(2);
  expect(container.querySelector("pre code")).toHaveTextContent("code here");
  expect(screen.getByRole("cell", { name: "2" })).toBeInTheDocument();
});

it("makes links clickable: Markdown, bare and Slack's, in a new tab", () => {
  render(<Markdown text={"[PR](https://a.co/1), https://b.co/2 and <https://c.co/3?x=(1)|the thread>"} />);
  expect(hrefs()).toEqual(["https://a.co/1", "https://b.co/2", "https://c.co/3?x=(1)"]);
  expect(screen.getByRole("link", { name: "the thread" })).toHaveAttribute("target", "_blank");
});

it("keeps single line breaks", () => {
  const { container } = render(<Markdown text={"one\ntwo"} />);
  expect(container.querySelector("br")).not.toBeNull();
});

it("never runs what a message contains", () => {
  const { container } = render(<Markdown text={'<img src=x onerror=alert(1)> [x](javascript:alert(1)) ![pic](https://t.co/p.png) [f](src/app.ts)'} />);
  expect(container.querySelector("img, script")).toBeNull();
  expect(hrefs()).toEqual(["https://t.co/p.png"]);
});

it("links addresses in plain output without the punctuation after them", () => {
  const { container } = render(<pre><Linkify text={"see https://a.co/x, (https://b.co/y) and https://c.co/z_(1)."} /></pre>);
  expect(hrefs()).toEqual(["https://a.co/x", "https://b.co/y", "https://c.co/z_(1)"]);
  expect(container).toHaveTextContent("see https://a.co/x, (https://b.co/y) and https://c.co/z_(1).");
});
