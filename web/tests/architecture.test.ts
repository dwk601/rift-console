// @vitest-environment node
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

it("resolves UI dependencies without React or shadcn/ui", () => {
  const { packages } = JSON.parse(readFileSync(new URL("../package-lock.json", import.meta.url), "utf8")) as {
    packages: Record<string, { name?: string; dev?: boolean }>;
  };
  expect(packages).toHaveProperty("node_modules/@ui-sdk/solid");
  const forbidden = Object.entries(packages).flatMap(([path, pkg]) => {
    const installName = path.split("node_modules/").at(-1)!;
    return [installName, pkg.name ?? installName].filter((name) => {
      if (name === "react-is" && pkg.dev) return false; // Vitest's pretty-printer, not the UI runtime.
      return /(?:^|[/@-])(?:react|shadcn)(?:$|[/@-])/.test(name);
    });
  });
  expect([...new Set(forbidden)], "Use Solid and @ui-sdk/solid instead").toEqual([]);
});
