import { act, renderHook, waitFor } from "@testing-library/react";
import { resetApiCache } from "./client";
import { usePoll } from "./usePoll";

afterEach(() => { vi.restoreAllMocks(); resetApiCache(); });

it("keeps its data when only the interval changes", async () => {
  vi.spyOn(globalThis, "fetch").mockImplementation(() => Promise.resolve(new Response('{"n":1}')));
  const { result, rerender } = renderHook(({ every }) => usePoll<{ n: number }>("/api/home", every), { initialProps: { every: 5000 } });
  await waitFor(() => expect(result.current.data).toEqual({ n: 1 }));
  vi.spyOn(globalThis, "fetch").mockImplementation(() => new Promise(() => {}));
  rerender({ every: 30000 });
  expect(result.current.data).toEqual({ n: 1 });
});

it("does not stack requests when refreshed while one is in flight", async () => {
  let resolve: (r: Response) => void = () => {};
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(() => new Promise((r) => { resolve = r; }));
  const { result } = renderHook(() => usePoll("/api/home", 60000));
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  act(() => { void result.current.refresh(); void result.current.refresh(); document.dispatchEvent(new Event("visibilitychange")); });
  expect(fetch).toHaveBeenCalledTimes(1);
  await act(async () => { resolve(new Response("{}")); });
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  await act(() => new Promise((r) => setTimeout(r, 50)));
  expect(fetch).toHaveBeenCalledTimes(2);
});
