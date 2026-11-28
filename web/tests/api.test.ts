import { afterEach, expect, test, vi } from "vitest";
import { apiJson, sessionLostEvent } from "../src/api";

afterEach(() => vi.unstubAllGlobals());

test("sends and reads JSON with a same-origin, abortable request", async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json({ saved: true }));
  vi.stubGlobal("fetch", fetch);
  const signal = new AbortController().signal;
  await expect(apiJson("/api/example?limit=1", { method: "POST", json: { enabled: true }, signal }))
    .resolves.toEqual({ saved: true });
  expect(fetch).toHaveBeenCalledOnce();
  const [path, request] = fetch.mock.calls[0];
  expect(path).toBe("/api/example?limit=1");
  expect(request).toMatchObject({
    method: "POST", mode: "same-origin", credentials: "same-origin", redirect: "error", signal,
  });
  expect(JSON.parse(request.body)).toEqual({ enabled: true });
  expect(request.headers.get("Accept")).toBe("application/json");
  expect(request.headers.get("Content-Type")).toBe("application/json");
});

test("rejects paths that resolve outside the API without making a request", async () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  await expect(apiJson("/api/%2e%2e/example")).rejects.toThrow(TypeError);
  expect(fetch).not.toHaveBeenCalled();
});

test.each([
  [Response.json({ detail: "internal details" }, { status: 503 }), "http", 503],
  [new Response("<html></html>", { headers: { "Content-Type": "text/html" } }), "invalid-response", 200],
  [new Response("{", { headers: { "Content-Type": "application/json" } }), "invalid-response", 200],
])("classifies a failed or malformed response without exposing its body", async (response, kind, status) => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
  await expect(apiJson("/api/example")).rejects.toMatchObject({
    name: "ApiError", kind, status, message: expect.not.stringContaining("internal details"),
  });
});

test("only a current 401 signals session loss, without retrying the API request", async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(new Response(null, { status: 401 }))
    .mockResolvedValueOnce(new Response(null, { status: 403 }))
    .mockResolvedValueOnce(new Response(null, { status: 401 }));
  vi.stubGlobal("fetch", fetch);
  const lost = vi.fn();
  window.addEventListener(sessionLostEvent, lost);
  try {
    const signal = AbortSignal.abort();
    await expect(apiJson("/api/example", { signal })).rejects.toBe(signal.reason);
    await expect(apiJson("/api/example")).rejects.toMatchObject({ status: 403 });
    expect(lost).not.toHaveBeenCalled();
    await expect(apiJson("/api/example", { method: "PUT", json: {} })).rejects.toMatchObject({ status: 401 });
    expect(lost).toHaveBeenCalledOnce();
    expect(fetch).toHaveBeenCalledTimes(3);
  } finally {
    window.removeEventListener(sessionLostEvent, lost);
  }
});

test("distinguishes a network failure from cancellation", async () => {
  const fetch = vi.fn().mockRejectedValue(new TypeError("network failed"));
  vi.stubGlobal("fetch", fetch);
  await expect(apiJson("/api/example")).rejects.toMatchObject({ kind: "network" });
  const signal = AbortSignal.abort();
  await expect(apiJson("/api/example", { signal })).rejects.toBe(signal.reason);
});
