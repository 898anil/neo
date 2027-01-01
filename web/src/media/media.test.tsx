import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { Log } from "../session/Log";
import { MediaContext, mentioned, useRunMedia, type MediaItem } from "./media";
import { Gallery } from "./Tiles";
import { Viewer } from "./Viewer";

const item = (key: string, name: string, over: Partial<MediaItem> = {}): MediaItem => ({ key, name, type: "image", size: 2_500_000, mtime: 1, refs: [`out/${name}`], ...over });
const A = item("k1", "a.png"), B = item("k2", "b.mp4", { type: "video" }), C = item("k3", "c.png");

it("finds the files a message names, and not lookalikes", () => {
  expect(mentioned([A, B, C], "Saved out/a.png and `b.mp4`, not extra-c.png or c.png.txt")).toEqual([A, B]);
  const twin = item("k4", "a.png", { refs: ["old/a.png"] });
  expect(mentioned([A, twin], "see a.png")).toEqual([]); // which one?
  expect(mentioned([A, twin], "see old/a.png")).toEqual([twin]);
});

it("shows them under the message, and hides the note written for the agent", () => {
  const open = vi.fn();
  const shot = item("F1", "shot.png", { refs: ["F1", "shot.png"] });
  const body = "why is this broken\n\n[Files attached to this message; run the command to save each one into your folder, then read it:]\n- shot.png: `neo-slack file F1`";
  render(
    <MediaContext.Provider value={{ runId: "r1", items: [shot, A], open }}>
      <Log events={[{ kind: "prompt", body }, { kind: "text", body: "Fixed, see out/a.png" }]} outbox={[]} onRetry={() => {}} working={false} />
    </MediaContext.Provider>,
  );
  expect(screen.queryByText(/Files attached to this message/)).toBeNull();
  expect(screen.getByAltText("shot.png")).toHaveAttribute("src", "/api/runs/r1/media/F1");
  fireEvent.click(screen.getByRole("button", { name: "Open a.png" }));
  expect(open).toHaveBeenCalledWith("k1");
  fireEvent.error(screen.getByAltText("a.png"));
  expect(screen.getByText("No preview")).toBeInTheDocument();
});

it("keeps the note when its files can't be shown", () => {
  const body = "read it\n\n[Files attached to this message; run it:]\n- notes.pdf: `neo-slack file F2`";
  render(<Log events={[{ kind: "prompt", body }]} outbox={[]} onRetry={() => {}} working={false} />);
  expect(screen.getByText(/notes\.pdf/)).toBeInTheDocument();
});

it("goes through them with the arrow keys and closes with Escape", () => {
  const onMove = vi.fn(), onClose = vi.fn();
  const { rerender } = render(<Viewer items={[A, B, C]} at="k2" runId="r1" onMove={onMove} onClose={onClose} />);
  const box = screen.getByRole("dialog", { name: "b.mp4" });
  expect(box).toHaveTextContent("2 of 3 · 2.4 MB");
  fireEvent.keyDown(box, { key: "ArrowRight" });
  fireEvent.keyDown(box, { key: "ArrowLeft" });
  expect(onMove.mock.calls).toEqual([["k3"], ["k1"]]);
  fireEvent.keyDown(box.querySelector("video")!, { key: "ArrowRight" }); // seeks the video
  expect(onMove).toHaveBeenCalledTimes(2);
  rerender(<Viewer items={[A, B, C]} at="k3" runId="r1" onMove={onMove} onClose={onClose} />);
  expect(screen.getByRole("button", { name: "Next" })).toHaveAttribute("aria-disabled", "true");
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(onClose).toHaveBeenCalledTimes(1);
});

it("the gallery shows the newest first, or nothing", () => {
  const { container, rerender } = render(<MediaContext.Provider value={{ runId: "r", items: [A, C], open: () => {} }}><Gallery /></MediaContext.Provider>);
  expect(screen.getAllByRole("button").map((b) => b.title)).toEqual(["c.png", "a.png"]);
  rerender(<MediaContext.Provider value={{ runId: "r", items: [], open: () => {} }}><Gallery /></MediaContext.Provider>);
  expect(container).toBeEmptyDOMElement();
});

it("copies a reply", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  render(<Log events={[{ kind: "text", body: "**Done**" }]} outbox={[]} onRetry={() => {}} working={false} />);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Copy reply" })); });
  expect(writeText).toHaveBeenCalledWith("**Done**");
  expect(screen.getByRole("button", { name: "Copied" })).toBeInTheDocument();
});

it("keeps the list that arrives after the conversation grew", async () => {
  let answer: (r: Response) => void = () => {};
  vi.spyOn(globalThis, "fetch").mockImplementation(() => new Promise((r) => { answer = r; }));
  const { result, rerender } = renderHook(({ n }) => useRunMedia("r9", n), { initialProps: { n: 1 } });
  await waitFor(() => expect(fetch).toHaveBeenCalled());
  rerender({ n: 2 });
  await act(async () => answer(new Response(JSON.stringify({ media: [A] }))));
  expect(result.current).toEqual([A]);
  vi.restoreAllMocks();
});

it("shows a page in a frame that can't reach the dashboard", () => {
  const page = item("p1", "why-it-failed.neo.html", { type: "page" });
  const open = vi.fn();
  const { unmount } = render(<MediaContext.Provider value={{ runId: "r1", items: [page], open }}><Gallery /></MediaContext.Provider>);
  fireEvent.click(screen.getByRole("button", { name: "Open why-it-failed.neo.html" }));
  expect(open).toHaveBeenCalledWith("p1");
  unmount();
  render(<Viewer items={[page]} at="p1" runId="r1" onMove={() => {}} onClose={() => {}} />);
  const frame = screen.getByTitle("why it failed");
  expect(frame).toHaveAttribute("src", "/api/runs/r1/media/p1");
  expect(frame.getAttribute("sandbox")).toContain("allow-scripts");
  expect(frame.getAttribute("sandbox")).not.toContain("allow-same-origin");
});
