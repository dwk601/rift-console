// @vitest-environment node
import { spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, expect, it } from "vitest";

let root: string;
let web: string;
let script: string;
beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "rift-assets-test-"));
  web = join(root, "web");
  script = join(web, "scripts", "fetch-assets.mjs");
  mkdirSync(dirname(script), { recursive: true });
  copyFileSync(new URL("../scripts/fetch-assets.mjs", import.meta.url), script);
});
afterEach(() => rmSync(root, { recursive: true }));

function run(args: string[], mode = "good") {
  const fixture = `
    import assert from "node:assert/strict";
    const mode = ${JSON.stringify(mode)};
    globalThis.fetch = async (url, options) => {
      const { hostname, pathname, protocol } = new URL(url);
      assert.equal(protocol, "https:");
      assert.equal(options.method, "GET");
      assert.equal(options.redirect, "error");
      assert.equal(options.credentials, "omit");
      if (hostname === "ddragon.leagueoflegends.com") {
        assert.match(pathname, /^\\/cdn\\/16\\.23\\.1\\//);
        if (pathname.endsWith("/data/en_US/champion.json")) {
          const id = mode === "bad-catalog" ? "../Azir" : "Azir";
          return Response.json({ type: "champion", version: "16.23.1", data: { [id]: { id, key: "268", image: { full: id + ".png" } } } });
        }
        assert.match(pathname, /\\/img\\/(?:map\\/map11|champion\\/Azir)\\.png$/);
        if (pathname.endsWith("/champion/Azir.png")) {
          if (mode === "unavailable") return new Response(null, { status: 503 });
          if (mode === "bad-image") return new Response("<html>Error</html>", { headers: { "content-type": "image/png" } });
        }
        return new Response(Buffer.from("89504e470d0a1a0a", "hex"), { headers: { "content-type": "image/png" } });
      }
      if (hostname === "static.lolesports.com") {
        assert.match(pathname, /^\\/(?:teams|leagues)\\/[^/]+\\.(?:png|webp)$/);
        const signature = pathname.endsWith(".webp") ? "524946460400000057454250" : "89504e470d0a1a0a";
        return new Response(Buffer.from(signature, "hex"), { headers: { "content-type": "binary/octet-stream" } });
      }
      assert.equal(hostname, "raw.communitydragon.org");
      assert.match(pathname, /^\\/16\\.23\\/plugins\\//);
      if (pathname.endsWith(".svg")) return new Response('<svg xmlns="http://www.w3.org/2000/svg"/>', { headers: { "content-type": "image/svg+xml" } });
      assert.match(pathname, /_splash_uncentered_0\\.jpg$/);
      return new Response(Buffer.from("ffd8ff", "hex"), { headers: { "content-type": "image/jpeg" } });
    };
  `;
  return spawnSync(process.execPath, [`--import=data:text/javascript,${encodeURIComponent(fixture)}`, script, ...args], {
    cwd: root, encoding: "utf8", timeout: 5_000,
  });
}

it.each([["public", []], ["dist", ["--dist"]]] as const)("publishes the catalog and art under web/%s", (output, args) => {
  const result = run([...args]);
  expect(result.stderr).toBe("");
  expect(result.status).toBe(0);
  const dir = join(web, output, "assets");
  const read = (file: string) => readFileSync(join(dir, file));
  expect(JSON.parse(read("champions/champion.json").toString()).data.Azir.key).toBe("268");
  expect(readdirSync(join(dir, "champions/icons"))).toEqual(["Azir.png"]);
  expect(read("champions/splash/XinZhao.jpg").toString("hex")).toBe("ffd8ff");
  expect(read("map/summoners-rift.png").toString("hex")).toBe("89504e470d0a1a0a");
  expect(read("roles/utility.svg").toString()).toContain("<svg");
  expect(read("teams/dns.webp").toString("ascii", 8)).toBe("WEBP");
  expect(readdirSync(join(dir, "brand")).sort()).toEqual(["cloud9.png", "lck-logo.png"]);
  expect(existsSync(join(web, output === "public" ? "dist" : "public"))).toBe(false);
});

it.each([
  ["bad-catalog", /champions\/champion\.json.*invalid Data Dragon/],
  ["unavailable", /champions\/icons\/Azir\.png.*HTTP 503/],
  ["bad-image", /champions\/icons\/Azir\.png.*invalid image\/png payload/],
])("fails on %s without replacing existing assets", (mode, diagnostic) => {
  const assets = join(web, "dist/assets");
  const previous = join(assets, "brand/lck-logo.png");
  mkdirSync(dirname(previous), { recursive: true });
  writeFileSync(previous, "previous build");
  const result = run(["--dist"], mode);
  expect(result.status).toBe(1);
  expect(result.stderr).toMatch(diagnostic);
  expect(readdirSync(assets)).toEqual(["brand"]);
  expect(readFileSync(previous, "utf8")).toBe("previous build");
});

it("refuses a linked output directory and leaves its target untouched", () => {
  const outside = join(root, "elsewhere");
  const dist = join(web, "dist");
  mkdirSync(outside);
  mkdirSync(dist);
  symlinkSync(outside, join(dist, "assets"), "dir");
  const result = run(["--dist"]);
  expect(result.status).toBe(1);
  expect(result.stderr).toMatch(/Expected a real directory: .*dist\/assets/);
  expect(readdirSync(outside)).toEqual([]);
});
