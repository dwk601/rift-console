import { render } from "@solidjs/web";
import { createAgent } from "@ui-sdk/solid/agent";
import { screen, within } from "@testing-library/dom";
import { afterEach, expect, test, vi } from "vitest";
import { League } from "../src/features/reports/League";
import type { Catalog, Filters, LeagueReport, RosterReport } from "../src/features/reports/contracts";

const catalog: Catalog = {
  stages: [
    { key: "cup", name: "Exhibition Cup", domestic: false, season: 2026, lastGameAt: "2026-09-01T00:00:00Z" },
    { key: "recent", name: "Summer Stage", domestic: true, season: 2026, lastGameAt: "2026-08-01T00:00:00Z" },
    { key: "archive", name: "Archived Stage", domestic: true, season: 2025, lastGameAt: "2025-08-01T00:00:00Z" },
  ],
  latestDomesticStage: "recent",
  patches: ["16.10", "16.9"],
  champions: [{ id: 900, name: "Example Champion" }],
  teams: [{ key: "lake", name: "Lake", hasLck: true }, { key: "pine", name: "Pine", hasLck: true }],
};

const draft: LeagueReport["draft"] = {
  rolePicks: [
    { role: "top", championId: 900, picks: { n: 1, N: 6 }, wins: { n: 0, N: 1 } },
    { role: "mid", championId: 900, picks: { n: 3, N: 7 }, wins: { n: 2, N: 3 } },
  ],
  bans: [{ championId: 900, bans: { n: 2, N: 4 } }],
};

const agent = createAgent();
let unmount: (() => void) | undefined;

afterEach(() => {
  unmount?.();
  vi.unstubAllGlobals();
});

function mountLeague(resolve: (query: URLSearchParams) => LeagueReport, search?: string) {
  const fetch = vi.fn(async (input: string) => {
    const url = new URL(input, location.origin);
    if (url.pathname === "/api/v1/catalog") return Response.json(catalog);
    if (url.pathname === "/api/v1/league") return Response.json(resolve(url.searchParams));
    if (url.pathname === "/api/v1/rosters") return Response.json({
      cohort: { filters: {}, games: 0 }, roles: [], players: [],
    } satisfies RosterReport);
    throw new Error("Unexpected report request");
  });
  vi.stubGlobal("fetch", fetch);
  const root = document.body.appendChild(document.createElement("div"));
  const dispose = render(() => <League search={search} />, root);
  unmount = () => { dispose(); root.remove(); };
  return (endpoint: string) => fetch.mock.calls.map(([path]) => new URL(path, location.origin))
    .filter((url) => url.pathname === `/api/v1/${endpoint}`).map((url) => Object.fromEntries(url.searchParams));
}

async function choose(label: string, option: string) {
  const select = agent.snapshot().find((entry) => entry.label === label && !entry.offPage);
  const value = select?.items?.find((item) => item.label === option)?.value;
  expect(value, `${label}: ${option}`).toBeDefined();
  const result = await agent.act({ steps: [{ ref: label, action: "setValue", args: [value] }] });
  expect(result.ok, result.error?.message).toBe(true);
}

function report(filters: Filters = {}, games = 5): LeagueReport {
  return { cohort: { filters: { competition: "domestic", ...filters }, resolvedStage: filters.stage ?? (filters.patch ? undefined : "recent"), games },
    draft, series: null, seriesRecords: [] };
}

test("shows the latest domestic scope and counts each decided series once, with the winner first", async () => {
  const requests = mountLeague(() => ({ ...report(),
    series: [
      { matchId: "test-match", teamKey: "lake", opponentKey: "pine", bestOf: 3, gamesWon: 1, gamesLost: 2 },
      { matchId: "test-match", teamKey: "pine", opponentKey: "lake", bestOf: 3, gamesWon: 2, gamesLost: 1 },
    ],
    seriesRecords: [{ teamKey: "lake", wins: 0, losses: 1 }, { teamKey: "pine", wins: 1, losses: 0 }],
  }));
  const results = within(await screen.findByRole("region", { name: "Complete series results" }));
  expect(results.getAllByRole("listitem")).toHaveLength(1);
  expect(results.getByText("Pine").parentElement?.textContent).toBe("Pine defeated Lake");
  expect(results.getByText("2–1")).toBeDefined();
  expect(results.getByText("Best of 3")).toBeDefined();
  const coverage = screen.getByText("cohort games in complete series").closest("section")!;
  expect(within(coverage).getByText("3 / 5")).toBeDefined();
  expect(within(coverage).getByText("Source: Leaguepedia match records")).toBeDefined();
  const records = within(screen.getByRole("table", { name: "Records from complete series" }));
  expect(records.getAllByRole("row")[1]).toBe(records.getByRole("row", { name: "Pine 1 0" }));
  const scope = within(screen.getByRole("status"));
  expect(scope.getByText("Summer Stage")).toBeDefined();
  expect(scope.getByText("Latest domestic stage")).toBeDefined();
  expect(scope.getByText("2026")).toBeDefined();
  expect(requests("league")).toEqual([{ competition: "domestic" }]);
  expect(requests("rosters")).toEqual(requests("league"));
});

test("preserves an explicit stage and keeps the selected side and empty result states honest", async () => {
  const requests = mountLeague((query) => {
    const side = query.get("side");
    return report({ stage: "archive", season: 2025, side: side === "blue" || side === "red" ? side : undefined }, side === "red" ? 0 : 5);
  }, "?stage=archive");
  expect(await screen.findByText("No complete series match these filters.")).toBeDefined();
  expect(within(screen.getByRole("status")).getByText("Archived Stage")).toBeDefined();
  expect(screen.queryByText("Latest domestic stage")).toBeNull();
  expect(screen.getByText("0 / 5")).toBeDefined();
  await choose("Side", "Blue");
  expect((await screen.findByText("Blue side")).getAttribute("data-side")).toBe("blue");
  await choose("Side", "Red");
  expect((await screen.findByText("Red side")).getAttribute("data-side")).toBe("red");
  expect(screen.getByRole("heading", { name: "No games match these filters." })).toBeDefined();
  expect(screen.queryByRole("heading", { name: "Series records" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "Meta board" })).toBeNull();
  expect(requests("league").at(-1)).toEqual({ competition: "domestic", stage: "archive", season: "2025", side: "red" });
});

test("a comparison change that rounds to zero points is neutral", async () => {
  mountLeague((query) => query.has("comparePatch") ? {
    ...report({ patch: "16.10" }),
    comparison: {
      previous: { filters: { patch: "16.9" }, games: 4 }, rolePicks: [],
      bans: [{ championId: 900, bans: { current: { n: 2, N: 4 }, previous: { n: 2, N: 4 }, change: -0.0004 } }],
    },
  } : report({ patch: "16.10" }), "?patch=16.10");
  await screen.findByRole("table", { name: "Top champion picks" });
  await choose("Draft view", "Bans");
  await choose("Compare with patch", "16.9");
  const bans = within(await screen.findByRole("table", { name: "Champion bans", description: /games with recorded ban actions/ }));
  expect(bans.getByText("0 pp").getAttribute("data-sign")).toBe("0");
});

test("shows source and exact counts per draft metric, including a comparison with an empty current cohort", async () => {
  mountLeague((query) => query.has("comparePatch") ? {
    ...report({ patch: "16.10" }, 0),
    draft: { rolePicks: [], bans: [] },
    comparison: {
      previous: { filters: { patch: "16.9" }, games: 4 }, rolePicks: [],
      bans: [{ championId: 900, bans: { current: { n: 0, N: 0 }, previous: { n: 2, N: 4 }, change: null } }],
    },
  } : report({ patch: "16.10" }), "?patch=16.10");
  const top = await screen.findByRole("table", { name: "Top champion picks", description: /Source: Leaguepedia draft actions/ });
  const cells = within(within(top).getByRole("row", { name: /Example Champion/ })).getAllByRole("cell");
  expect(within(cells[0]).getByText("1 / 6")).toBeDefined();
  expect(within(cells[1]).getByText("0 / 1")).toBeDefined();
  expect(within(cells[1]).getByText("0%")).toBeDefined();
  await choose("Draft role", "Mid");
  expect(within(screen.getByRole("table", { name: "Mid champion picks" })).getByText("2 / 3")).toBeDefined();
  await choose("Draft view", "Bans");
  expect(within(screen.getByRole("table", { name: "Champion bans" })).getByText("2 / 4")).toBeDefined();
  await choose("Compare with patch", "16.9");
  const bans = within(await screen.findByRole("table", { name: "Champion bans", description: /games with recorded ban actions/ }));
  expect(bans.getByText("Not measured")).toBeDefined();
  expect(bans.getByText("0 / 0")).toBeDefined();
  expect(bans.getByText("2 / 4")).toBeDefined();
  expect(bans.getByText("No comparable rate")).toBeDefined();
  expect(screen.getByRole("heading", { name: "No games match these filters." })).toBeDefined();
});
