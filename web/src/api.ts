export class ApiError extends Error {
  constructor(
    readonly kind: "network" | "http" | "invalid-response",
    readonly status?: number,
  ) {
    super(kind === "http" ? `Request failed (${status}).` : kind === "network"
      ? "Unable to reach the API."
      : "The API returned an invalid JSON response.");
    this.name = "ApiError";
  }
}

export const sessionLostEvent = "rift:session-lost";

export function reloadDocument() {
  window.location.reload();
}

export async function apiJson<T>(
  path: `/api/${string}`,
  options: Omit<RequestInit, "mode" | "credentials" | "redirect" | "body"> & { json?: unknown } = {},
): Promise<T> {
  const url = new URL(path, window.location.origin);
  if (!path.startsWith("/api/") || url.origin !== window.location.origin ||
    !url.pathname.startsWith("/api/") || url.hash) {
    throw new TypeError("Expected a same-origin /api/ path.");
  }

  const { json, ...init } = options;
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  const body = json === undefined ? undefined : JSON.stringify(json);
  if (body !== undefined) headers.set("Content-Type", "application/json");

  return requestJson<T>(url.pathname + url.search, { ...init, headers, body });
}

export async function hostedSession(signal: AbortSignal): Promise<string | undefined> {
  let result: { hosted?: unknown; csrf?: unknown } | null;
  try {
    result = await apiJson<typeof result>("/api/v1/session", { method: "GET", signal, cache: "no-store" });
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return;
    throw error;
  }
  if (result?.hosted !== true || typeof result.csrf !== "string" || !result.csrf) {
    throw new ApiError("invalid-response");
  }
  return result.csrf;
}

export async function logout(csrf: string, signal: AbortSignal): Promise<void> {
  await requestJson<unknown>("/auth/logout", {
    method: "POST", signal, cache: "no-store",
    headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ csrf }),
  }, 200);
}

async function requestJson<T>(path: string, init: RequestInit, expectedStatus?: number): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init, mode: "same-origin", credentials: "same-origin", redirect: "error",
    });
  } catch {
    init.signal?.throwIfAborted();
    throw new ApiError("network");
  }
  if (response.status === 401) {
    init.signal?.throwIfAborted();
    window.dispatchEvent(new Event(sessionLostEvent));
  }
  if (!response.ok || (expectedStatus !== undefined && response.status !== expectedStatus)) {
    throw new ApiError("http", response.status);
  }

  const mime = response.headers.get("Content-Type")?.split(";", 1)[0].trim().toLowerCase();
  if (mime !== "application/json" && !mime?.endsWith("+json")) {
    throw new ApiError("invalid-response", response.status);
  }
  try {
    return (await response.json()) as T;
  } catch {
    init.signal?.throwIfAborted();
    throw new ApiError("invalid-response", response.status);
  }
}
