// @vitest-environment node
import { createServer as createHTTPServer, request } from "node:http";
import type { AddressInfo } from "node:net";
import { createServer } from "vite";
import { expect, it, vi } from "vitest";

it("proxies only local browser requests to the selected API port", async () => {
  const requests: object[] = [];
  const backend = createHTTPServer((req, res) => {
    requests.push({ method: req.method, path: req.url, host: req.headers.host, origin: req.headers.origin });
    req.pipe(res);
  });
  await new Promise<void>((resolve, reject) => backend.once("error", reject).listen(0, "127.0.0.1", resolve));
  const address = backend.address() as AddressInfo;
  vi.stubEnv("API_PORT", String(address.port));
  try {
    const vite = await createServer({ mode: "development", optimizeDeps: { noDiscovery: true, include: [] } });
    try {
      await vite.listen();
      const frontend = vite.httpServer!.address() as AddressInfo;
      expect(frontend.address).toBe("127.0.0.1");
      expect(frontend.port).not.toBe(address.port);
      const origin = `http://${frontend.address}:${frontend.port}`;
      const path = "/api/v1/draft/series?synthetic=1";
      const body = '{"practice":true}';
      const response = await fetch(origin + path, { method: "POST", headers: { Origin: origin }, body });
      expect(response.status).toBe(200);
      expect(await response.text()).toBe(body);
      expect(requests).toEqual([{ method: "POST", path, host: `127.0.0.1:${address.port}`, origin: `http://127.0.0.1:${address.port}` }]);

      const foreign = await fetch(origin + path, { method: "POST", headers: { Origin: `http://127.0.0.1:${address.port}` }, body });
      expect(foreign.status).toBe(403);
      await foreign.text();
      const foreignHost = await new Promise<number | undefined>((resolve, reject) => {
        request(origin + path, { headers: { Host: "foreign.invalid" } }, (res) => {
          res.resume();
          res.on("end", () => resolve(res.statusCode));
          res.on("error", reject);
        }).on("error", reject).end();
      });
      expect(foreignHost).toBe(403);
      expect(requests).toHaveLength(1);
    } finally {
      await vite.close();
    }
  } finally {
    vi.unstubAllEnvs();
    await new Promise<void>((resolve, reject) => backend.close((error) => error ? reject(error) : resolve()));
  }
});
