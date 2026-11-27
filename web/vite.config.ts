import solid from "@solidjs/vite-plugin";
import { loadEnv, type Plugin, type ServerOptions } from "vite";
import { defineConfig } from "vitest/config";

const loopback = "127.0.0.1";
const apiPath = /^\/api(?:\/|\?|$)/;
const demoFeatureFlag = "VITE_DEMO_FEATURES";

function checkDemoFeatureFlag(mode: string): void {
  const value = loadEnv(mode, process.cwd(), demoFeatureFlag)[demoFeatureFlag];
  if (value !== undefined && value !== "true" && value !== "false") {
    throw new Error(`${demoFeatureFlag} must be "true" or "false" when set.`);
  }
}

function devAPI(): { boundary: Plugin; proxy: ServerOptions["proxy"] } {
  const port = process.env.API_PORT ?? "";
  if (!/^[1-9]\d{0,4}$/.test(port) || Number(port) > 65535) {
    throw new Error("Start make dev-api first, then run make dev-ui API_PORT=<printed port>.");
  }
  const target = `http://${loopback}:${port}`;
  return {
    boundary: {
      name: "rift-local-api",
      configureServer(server) {
        server.middlewares.use((req, res, next) => {
          if (!apiPath.test(req.url ?? "")) return next();
          const addr = server.httpServer?.address();
          const host = addr && typeof addr === "object" && `${loopback}:${addr.port}`;
          if (!host || req.headers.host !== host ||
              (req.headers.origin !== undefined && req.headers.origin !== `http://${host}`)) {
            res.statusCode = 403;
            return res.end("Only same-origin API requests are allowed.\n");
          }
          if (`http://${host}` === target) {
            res.statusCode = 502;
            return res.end("API_PORT must point to the separate Go listener.\n");
          }
          next();
        });
      },
    },
    proxy: {
      [apiPath.source]: {
        target,
        changeOrigin: true,
        configure(proxy) {
          proxy.on("proxyReq", (outgoing, request) => {
            // The incoming origin was checked against Vite, not the Go port.
            if (request.headers.origin !== undefined) outgoing.setHeader("Origin", target);
          });
        },
      },
    },
  };
}

export default defineConfig(({ command, mode, isPreview }) => {
  checkDemoFeatureFlag(mode);
  const dev = command === "serve" && mode !== "test" && !isPreview ? devAPI() : undefined;
  return {
    envPrefix: demoFeatureFlag,
    plugins: [solid(), ...(dev ? [dev.boundary] : [])],
    server: { host: loopback, port: 0, strictPort: true, proxy: dev?.proxy },
    build: { copyPublicDir: false },
    optimizeDeps: { exclude: ["@ui-sdk/core"] },
    test: {
      environment: "jsdom",
      environmentOptions: { jsdom: { url: "https://rift-console.invalid/" } },
      setupFiles: ["./tests/setup.ts"],
    },
  };
});
