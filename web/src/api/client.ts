// Same-origin JSON calls to Neo's server. GETs keep the last ETag per path, so an unchanged
// answer comes back as an empty 304 and the cached body is reused.
export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

type Init = Omit<RequestInit, "body"> & { json?: unknown };
const cache = new Map<string, { etag: string; body: unknown }>();

export function resetApiCache(): void {
  cache.clear();
}

// The last answer to a GET, to draw at once while a fresh one is on its way.
export function peek<T>(path: string | null): T | undefined {
  return path === null ? undefined : (cache.get(path)?.body as T | undefined);
}

export async function api<T>(path: string, init: Init = {}): Promise<T> {
  const { json, ...rest } = init;
  const method = (rest.method || "GET").toUpperCase();
  const headers = new Headers(rest.headers);
  const cached = method === "GET" ? cache.get(path) : undefined;
  if (cached) headers.set("If-None-Match", cached.etag);
  if (json !== undefined) headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(path, { ...rest, method, headers, credentials: "include", body: json === undefined ? undefined : JSON.stringify(json) });
  } catch {
    throw new ApiError(0, "Neo is not reachable");
  }
  if (res.status === 304 && cached) return cached.body as T;
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, (body && typeof body.error === "string" && body.error) || res.statusText || "request failed");
  const etag = res.headers.get("ETag");
  if (method === "GET" && etag) cache.set(path, { etag, body });
  return body as T;
}
