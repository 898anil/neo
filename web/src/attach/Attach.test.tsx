import { act, fireEvent, render, screen } from "@testing-library/react";
import { Composer } from "../session/Composer";
import { cleanTitle } from "../home/glance";
import { withoutFileNote } from "../session/Log";
import { named, withFiles } from "./uploads";

class FakeXhr {
  static all: FakeXhr[] = [];
  upload: { onprogress?: (e: object) => void } = {};
  onload = () => {}; onerror = () => {}; onloadend = () => {}; status = 0; responseText = ""; url = ""; aborted = false; sent?: File;
  open(_m: string, url: string) { this.url = url; }
  setRequestHeader() {}
  send(f: File) { this.sent = f; FakeXhr.all.push(this); }
  abort() { this.aborted = true; this.onloadend(); }
  answer(status: number, body: object) { this.status = status; this.responseText = JSON.stringify(body); this.onload(); this.onloadend(); }
}
beforeEach(() => {
  FakeXhr.all = [];
  vi.stubGlobal("XMLHttpRequest", FakeXhr);
  URL.createObjectURL = () => "blob:x";
  URL.revokeObjectURL = () => {};
});
afterEach(() => vi.unstubAllGlobals());
const png = (name = "a.png") => new File(["x".repeat(2048)], name, { type: "image/png" });
const send = () => screen.getByRole("button", { name: /Send|Uploading/ });

it("a pasted picture is uploaded for this run and sent with the words", async () => {
  const onSend = vi.fn();
  render(<Composer onSend={onSend} placeholder="Reply" target={{ run: "r1" }} />);
  fireEvent.paste(screen.getByRole("textbox"), { clipboardData: { files: [png("shot 1.png")], getData: () => "" } });
  expect(FakeXhr.all[0].url).toBe("/api/uploads?name=shot%201.png&run=r1");
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "fix this" } });
  expect(send()).toBeDisabled(); // not without the file
  act(() => FakeXhr.all[0].upload.onprogress!({ lengthComputable: true, loaded: 1, total: 2 }));
  expect(screen.getByText("Uploading 50%")).toBeInTheDocument();
  await act(async () => FakeXhr.all[0].answer(201, { path: "/h/neo-files/1/shot-1.png" }));
  fireEvent.click(send());
  expect(onSend).toHaveBeenCalledWith(withFiles("fix this", [{ path: "/h/neo-files/1/shot-1.png" }]));
  expect(screen.queryByRole("list", { name: "Attached files" })).toBeNull();
});

it("pasted words stay words, even when they carry a picture of themselves", () => {
  render(<Composer onSend={() => {}} placeholder="Reply" />);
  fireEvent.paste(screen.getByRole("textbox"), { clipboardData: { files: [png()], getData: () => "a\tb" } });
  expect(FakeXhr.all).toHaveLength(0);
});

it("files dropped anywhere are attached; a file alone can be sent", async () => {
  const onSend = vi.fn();
  render(<Composer onSend={onSend} placeholder="Reply" />);
  const dataTransfer = { types: ["Files"], files: [png(), new File(["y"], "b.pdf")] };
  fireEvent.dragEnter(document.body, { dataTransfer });
  expect(screen.getByText("Drop to attach")).toBeInTheDocument();
  fireEvent.drop(document.body, { dataTransfer });
  expect(screen.queryByText("Drop to attach")).toBeNull();
  await act(async () => FakeXhr.all.forEach((x, i) => x.answer(201, { path: `/f/${i}.png` })));
  fireEvent.click(send());
  expect(onSend.mock.calls[0][0]).toMatch(/^Look at the attached files\./);
});

it("a file that fails says why and holds the message until it is removed or retried", async () => {
  render(<Composer onSend={() => {}} placeholder="Reply" />);
  fireEvent.change(screen.getByTestId("attach-input"), { target: { files: [png()] } });
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "hi" } });
  await act(async () => FakeXhr.all[0].answer(500, { error: "disk full" }));
  expect(screen.getByText(/disk full/)).toBeInTheDocument();
  expect(send()).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(FakeXhr.all).toHaveLength(2);
  fireEvent.click(screen.getByRole("button", { name: "Remove a.png" }));
  expect(FakeXhr.all[1].aborted).toBe(true);
  expect(send()).toBeEnabled();
});

it("files follow a new task to another folder's account", async () => {
  const { rerender } = render(<Composer onSend={() => {}} placeholder="x" target={{ cwd: "/a" }} />);
  fireEvent.change(screen.getByTestId("attach-input"), { target: { files: [png()] } });
  await act(async () => FakeXhr.all[0].answer(201, { path: "/a/a.png" }));
  rerender(<Composer onSend={() => {}} placeholder="x" target={{ cwd: "/b" }} />);
  expect(FakeXhr.all[1].url).toContain("cwd=%2Fb");
});

it("sends two files at a time", async () => {
  render(<Composer onSend={() => {}} placeholder="Reply" />);
  fireEvent.change(screen.getByTestId("attach-input"), { target: { files: [1, 2, 3, 4].map((n) => png(`${n}.png`)) } });
  expect(FakeXhr.all).toHaveLength(2);
  fireEvent.click(screen.getByRole("button", { name: "Remove 3.png" })); // while it waits
  await act(async () => FakeXhr.all[0].answer(201, { path: "/1.png" }));
  expect(FakeXhr.all.map((x) => x.sent!.name)).toEqual(["1.png", "2.png", "4.png"]);
});

it("names and the note", () => {
  expect(cleanTitle("Fix it [Files attached to this me")).toBe("Fix it");
  expect(cleanTitle("[Files attached to this message; run")).toBe("Attached files");
  expect(named(png("image.png"), [], new Date(2026, 0, 1, 9, 5, 7))).toBe("pasted-090507.png");
  expect(named(png("cat.png"), ["cat.png", "cat-2.png"])).toBe("cat-3.png");
  expect(named(png("cat.png"))).toBe("cat.png");
  expect(withoutFileNote(withFiles("hi", [{ path: "/f/a.png" }]))).toBe("hi");
  expect(withFiles("hi", [])).toBe("hi");
});
