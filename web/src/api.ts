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

  let response: Response;
  try {
    response = await fetch(url.pathname + url.search, {
      ...init, headers, body, mode: "same-origin", credentials: "same-origin", redirect: "error",
    });
  } catch {
    init.signal?.throwIfAborted();
    throw new ApiError("network");
  }
  if (!response.ok) throw new ApiError("http", response.status);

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
