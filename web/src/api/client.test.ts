import { api, ApiError, resetApiCache } from "./client";

function respond(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(status === 304 ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
}

afterEach(() => { vi.restoreAllMocks(); resetApiCache(); });

it("returns the cached body on 304 and sends If-None-Match", async () => {
  const fetch = vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(respond(200, { n: 1 }, { ETag: '"v1"' }))
    .mockResolvedValueOnce(respond(304, null));
  expect(await api("/api/home")).toEqual({ n: 1 });
  expect(await api("/api/home")).toEqual({ n: 1 });
  const second = fetch.mock.calls[1][1] as RequestInit;
  expect(new Headers(second.headers).get("If-None-Match")).toBe('"v1"');
});

it("posts JSON bodies", async () => {
  const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(respond(202, { ok: true }));
  await api("/api/home/do", { method: "POST", json: { key: "run:x" } });
  const init = fetch.mock.calls[0][1] as RequestInit;
  expect(init.method).toBe("POST");
  expect(init.body).toBe('{"key":"run:x"}');
  expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
});

it("throws ApiError with the server's message", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(respond(409, { error: "that agent is gone" }));
  await expect(api("/api/home/do", { method: "POST", json: {} })).rejects.toEqual(new ApiError(409, "that agent is gone"));
});
