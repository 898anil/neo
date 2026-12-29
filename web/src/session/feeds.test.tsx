import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import { prefetchHref, resetFeedCache, useAgentFeed, useRunFeed } from "./feeds";

type Listener = (m: MessageEvent) => void;
class FakeSource {
  static last: FakeSource;
  static urls: string[] = [];
  listeners: Record<string, Listener[]> = {};
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public url: string) { FakeSource.last = this; FakeSource.urls.push(url); }
  addEventListener(kind: string, fn: Listener) { (this.listeners[kind] ||= []).push(fn); }
  emit(kind: string, data: unknown) { for (const fn of this.listeners[kind] || []) fn({ data: JSON.stringify(data) } as MessageEvent); }
  close() {}
}

beforeEach(() => {
  FakeSource.urls = [];
  vi.stubGlobal("EventSource", FakeSource);
  vi.spyOn(globalThis, "fetch").mockImplementation(() => Promise.resolve(new Response('{"id":"r1","status":"done"}')));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); resetApiCache(); resetFeedCache(); });

it("draws a burst of streamed events in one go", async () => {
  let renders = 0;
  const { result } = renderHook(() => { renders++; return useRunFeed("r1"); });
  await waitFor(() => expect(FakeSource.urls).toHaveLength(1));
  const before = renders;
  act(() => { for (let i = 0; i < 300; i++) FakeSource.last.emit("timeline", { kind: "text", body: `l${i}` }); });
  await waitFor(() => expect(result.current.events).toHaveLength(300));
  expect(renders - before).toBeLessThan(10);
});

it("reopens a run from memory and resumes where it left off", async () => {
  const first = renderHook(() => useRunFeed("r1"));
  await waitFor(() => expect(FakeSource.urls).toHaveLength(1));
  act(() => { for (let i = 0; i < 5; i++) FakeSource.last.emit("timeline", { kind: "text", body: `l${i}` }); });
  await waitFor(() => expect(first.result.current.events).toHaveLength(5));
  first.unmount();
  const again = renderHook(() => useRunFeed("r1"));
  expect(again.result.current.events).toHaveLength(5);
  await waitFor(() => expect(FakeSource.urls.at(-1)).toBe("/api/runs/r1/stream?from=5&lean=1"));
});

it("reopens an agent from memory and asks only for what is new", async () => {
  const detail = { session: "neo", pane_id: "p", status: "idle", events: [{ kind: "text", title: "Claude", body: "hi" }], events_from: 0 };
  vi.mocked(fetch).mockImplementation(() => Promise.resolve(new Response(JSON.stringify(detail))));
  const first = renderHook(() => useAgentFeed("neo", "p", false));
  await waitFor(() => expect(first.result.current.events).toHaveLength(1));
  first.unmount();
  vi.mocked(fetch).mockClear();
  const again = renderHook(() => useAgentFeed("neo", "p", false));
  expect(again.result.current.events).toHaveLength(1);
  expect(again.result.current.meta?.status).toBe("idle");
  await waitFor(() => expect(fetch).toHaveBeenCalled());
  expect(String(vi.mocked(fetch).mock.calls[0][0])).toContain("?n=1&sig=");
});

it("keeps events that arrived just before leaving", async () => {
  const first = renderHook(() => useRunFeed("r1"));
  await waitFor(() => expect(FakeSource.urls).toHaveLength(1));
  FakeSource.last.emit("timeline", { kind: "text", body: "late" });
  first.unmount();
  const again = renderHook(() => useRunFeed("r1"));
  expect(again.result.current.events.map((e) => e.body)).toEqual(["late"]);
});

it("a session warmed on hover opens with its conversation already there", async () => {
  const detail = { session: "neo", pane_id: "p2", status: "working", events: [{ kind: "text", body: "warm" }], events_from: 0 };
  vi.mocked(fetch).mockImplementation(() => Promise.resolve(new Response(JSON.stringify(detail))));
  await prefetchHref("#/agent/neo/p2/sid");
  const { result } = renderHook(() => useAgentFeed("neo", "p2", false));
  expect(result.current.events.map((e) => e.body)).toEqual(["warm"]);
});

it("opens a long run on its last events and loads earlier ones on request", async () => {
  const { result } = renderHook(() => useRunFeed("r1"));
  await waitFor(() => expect(FakeSource.urls).toHaveLength(1));
  expect(FakeSource.urls[0]).toBe("/api/runs/r1/stream?tail=150&lean=1");
  act(() => {
    FakeSource.last.emit("window", { from: 600 });
    FakeSource.last.emit("timeline", { kind: "text", body: "recent" });
  });
  await waitFor(() => expect(result.current.events.map((e) => e.body)).toEqual(["recent"]));
  expect(result.current.older?.has).toBe(true);

  vi.mocked(fetch).mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ from: 0, events: [{ kind: "prompt", body: "first" }, { kind: "text", body: "early" }] }))));
  await act(() => result.current.older!.load());
  expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).toBe("/api/runs/r1/events?before=600&n=150");
  expect(result.current.events.map((e) => e.body)).toEqual(["first", "early", "recent"]);
  expect(result.current.older?.has).toBe(false);
  expect(result.current.prepended).toBe(2);
});

it("a dropped stream before it knew its window asks for the tail again", async () => {
  renderHook(() => useRunFeed("r1"));
  await waitFor(() => expect(FakeSource.urls).toHaveLength(1));
  vi.useFakeTimers();
  act(() => FakeSource.last.onerror?.());
  act(() => { vi.advanceTimersByTime(11000); });
  vi.useRealTimers();
  expect(FakeSource.urls.at(-1)).toBe("/api/runs/r1/stream?tail=150&lean=1");
});

it("earlier events stay when new ones stream in afterwards", async () => {
  const { result } = renderHook(() => useRunFeed("r1"));
  await waitFor(() => expect(FakeSource.urls).toHaveLength(1));
  act(() => { FakeSource.last.emit("window", { from: 10 }); FakeSource.last.emit("timeline", { kind: "text", body: "recent" }); });
  await waitFor(() => expect(result.current.events).toHaveLength(1));
  vi.mocked(fetch).mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ from: 0, events: [{ kind: "text", body: "early" }] }))));
  await act(() => result.current.older!.load());
  act(() => { FakeSource.last.emit("timeline", { kind: "text", body: "newest" }); });
  await waitFor(() => expect(result.current.events.map((e) => e.body)).toEqual(["early", "recent", "newest"]));
});

it("a status update after loading earlier events keeps them too", async () => {
  const { result } = renderHook(() => useRunFeed("r1"));
  await waitFor(() => expect(FakeSource.urls).toHaveLength(1));
  act(() => { FakeSource.last.emit("window", { from: 10 }); FakeSource.last.emit("timeline", { kind: "text", body: "recent" }); });
  await waitFor(() => expect(result.current.events).toHaveLength(1));
  vi.mocked(fetch).mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ from: 0, events: [{ kind: "text", body: "early" }] }))));
  await act(() => result.current.older!.load());
  act(() => { FakeSource.last.emit("meta", { id: "r1", status: "running" }); FakeSource.last.emit("timeline", { kind: "text", body: "newest" }); });
  await waitFor(() => expect(result.current.events.map((e) => e.body)).toEqual(["early", "recent", "newest"]));
});
