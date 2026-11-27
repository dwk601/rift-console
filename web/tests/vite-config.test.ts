import { afterEach, expect, test, vi } from "vitest";
import config from "../vite.config";

const build = { command: "build", mode: "production", isPreview: false } as const;

afterEach(() => {
  vi.unstubAllEnvs();
});

test("the Feature Map flag is accepted only as an explicit true or false", () => {
  for (const value of ["true", "false"]) {
    vi.stubEnv("VITE_DEMO_FEATURES", value);
    expect(() => config(build)).not.toThrow();
  }
  vi.stubEnv("VITE_DEMO_FEATURES", "yes");
  expect(() => config(build)).toThrow('VITE_DEMO_FEATURES must be "true" or "false" when set.');
});
