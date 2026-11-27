import { render, type JSX } from "@solidjs/web";
import { createAgent } from "@ui-sdk/solid/agent";
import { screen, waitFor, within } from "@testing-library/dom";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { League, Scouting } from "../src/features/reports";
import type { Catalog, LeagueReport, MacroReport, RosterReport } from "../src/features/reports/contracts";

const catalog: Catalog = {
  teams: [{ key: "orchard", name: "Orchard", hasLck: true }, { key: "harbor", name: "Harbor", hasLck: true }],
  stages: [
    { key: "New Stage", name: "Current stage", domestic: true, season: 2026, lastGameAt: "2026-08-01T00:00:00Z" },
    { key: "Old/Stage", name: "Archive stage", domestic: true, season: 2025, lastGameAt: "2025-07-01T00:00:00Z" },
    { key: "Cup", name: "Exhibition cup", domestic: false, season: 2026, lastGameAt: "2026-07-01T00:00:00Z" },
  ],
  latestDomesticStage: "New Stage", patches: ["16.10", "16.9"], champions: [{ id: 991, name: "Test champion" }],
};
const cohort = { filters: { competition: "domestic" as const }, resolvedStage: "New Stage", games: 3 };
const uncovered: MacroReport = {
  cohort: { ...cohort, filters: { competition: "domestic", teamKey: "orchard", last10: true } },
  gridCoverage: { measuredGames: 0, cohortGames: 3 }, oeCoverage: { measuredGames: 2, cohortGames: 3 },
  snapshots: [{ minute: 10, goldDiff: { value: -210, n: 2 }, xpDiff: { value: null, n: 0 }, csDiff: { value: 0, n: 1 } }],
  kills: [], objectives: [],
  structures: { coverage: { measuredGames: 0, cohortGames: 3 }, events: [], control: [] },
};
const measured: MacroReport = {
  ...uncovered, cohort: { ...uncovered.cohort, resolvedStage: "Old/Stage" }, gridCoverage: { measuredGames: 1, cohortGames: 3 },
  kills: [{ gameId: "synthetic-game", clockSeconds: 368.5, killerTeamKey: "orchard", victimTeamKey: "harbor", killer: null, victim: { x: 2000, y: 4000 } }],
  objectives: [
    { gameId: "synthetic-game", teamKey: "harbor", type: "slayVoidGrub", category: "slay", clockSeconds: null, position: null },
    { gameId: "synthetic-game", teamKey: "orchard", type: "destroyTurretPlateBot", category: "plate", clockSeconds: 603, position: { x: 9000, y: 2000 } },
  ],
};
const structures: MacroReport = {
  ...uncovered, cohort: measured.cohort, gridCoverage: { measuredGames: 2, cohortGames: 3 },
  structures: {
    coverage: { measuredGames: 2, cohortGames: 3 },
    control: [
      { type: "tower", credit: { n: 1, N: 2 }, uncredited: 0 },
      { type: "fortifier", credit: { n: 0, N: 1 }, uncredited: 0 },
      { type: "base", credit: { n: 0, N: 0 }, uncredited: 1 },
    ],
    events: [
      { gameId: "synthetic-game", clockSeconds: 480, type: "tower", structureSide: "red", creditedTeamKey: "orchard" },
      { gameId: "synthetic-game", clockSeconds: 812, type: "tower", structureSide: "blue", creditedTeamKey: "harbor" },
      { gameId: "synthetic-game-b", clockSeconds: 1060, type: "fortifier", structureSide: null, creditedTeamKey: "harbor" },
      { gameId: "synthetic-game-b", clockSeconds: null, type: "base", structureSide: "red", creditedTeamKey: null },
    ],
  },
};
const league: LeagueReport = {
  cohort,
  draft: { rolePicks: [{ championId: 991, role: "top", picks: { n: 2, N: 4 }, wins: { n: 1, N: 2 } }], bans: [] },
  series: [
    { matchId: "synthetic-series", teamKey: "orchard", opponentKey: "harbor", bestOf: 5, gamesWon: 3, gamesLost: 0 },
    { matchId: "synthetic-series", teamKey: "harbor", opponentKey: "orchard", bestOf: 5, gamesWon: 0, gamesLost: 3 },
  ],
  seriesRecords: [{ teamKey: "orchard", wins: 1, losses: 0 }, { teamKey: "harbor", wins: 0, losses: 1 }],
};
const roster: RosterReport = {
  cohort: uncovered.cohort,
  roles: [{ teamKey: "orchard", role: "mid", handle: "ExampleHandle", games: 3 }],
  players: [
    { teamKey: "orchard", handle: "ExampleHandle", games: 3, measuredGames: 2,
      kda: { kills: 0, deaths: 2, assists: 5, ratio: 2.5 }, champions: [{ championId: 991, wins: { n: 1, N: 2 } }] },
    { teamKey: "orchard", handle: "ZeroDeaths", games: 1, measuredGames: 1,
      kda: { kills: 0, deaths: 0, assists: 0, ratio: null }, champions: [{ championId: 992, wins: { n: 0, N: 1 } }] },
    { teamKey: "orchard", handle: "Unmeasured", games: 1, measuredGames: 0, kda: null, champions: [] },
  ],
};
const agent = createAgent();
let cleanup: (() => void) | undefined;

function mount(component: () => JSX.Element) {
  const root = document.createElement("div");
  document.body.append(root);
  const unmount = render(component, root);
  cleanup = () => { unmount(); root.remove(); };
}

function respond(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}

function fetchReports(reports: (url: URL, init: RequestInit) => Response | Promise<Response>) {
  const fetch = vi.fn(async (input: string, init: RequestInit) => {
    const url = new URL(input, "https://rift-console.invalid");
    if (url.pathname === "/api/v1/catalog") return respond(catalog);
    if (url.pathname === "/api/v1/rosters") {
      return respond(url.searchParams.get("stage") === "Old/Stage" ? { ...roster, roles: [], players: [] } : roster);
    }
    return reports(url, init);
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function requests(fetch: ReturnType<typeof fetchReports>, endpoint: string) {
  return fetch.mock.calls.map(([path]) => new URL(path, location.origin))
    .filter((url) => url.pathname === `/api/v1/${endpoint}`).map((url) => Object.fromEntries(url.searchParams));
}

async function select(label: string, option: string) {
  const query = await agent.query({ within: label, text: option });
  if (!Array.isArray(query)) throw new Error(query.error);
  const item = query.flatMap((entry) => entry.items ?? []).find((entry) => entry.label === option);
  const result = await agent.act({ steps: [{ ref: label, action: "setValue", args: [item?.value ?? option] }] });
  expect(result.ok, result.error?.message).toBe(true);
}

function expectNamedControls(names: string[]) {
  const controls = agent.snapshot().filter((entry) => !entry.offPage && entry.component !== "more");
  expect(controls.every((entry) => Boolean(entry.label))).toBe(true);
  expect(controls.map((entry) => entry.label)).toEqual(expect.arrayContaining(names));
}

afterEach(() => { cleanup?.(); vi.unstubAllGlobals(); });

test("scouting keeps partial snapshots, hides an unmeasured map, then plots only available positions", async () => {
  const fetch = fetchReports((url) => respond(url.searchParams.get("stage") === "Old/Stage" ? measured : uncovered));
  mount(() => <Scouting />);
  expect(await screen.findByText("Event-level data is unavailable", { exact: false })).toBeDefined();
  expect(requests(fetch, "macro")).toEqual([{ competition: "domestic", teamKey: "orchard", last10: "true" }]);
  expect(requests(fetch, "rosters")).toEqual(requests(fetch, "macro"));
  expect(screen.getByText("Current stage", { exact: true })).toBeDefined();
  expect(screen.queryByRole("img", { name: /Measured game coordinates/ })).toBeNull();
  const snapshots = within(screen.getByRole("table", { name: "Mean game snapshots" }));
  expect(snapshots.getByText("-210")).toBeDefined();
  expect(snapshots.getByText("Not measured").closest("td")?.textContent).toContain("n = 0");
  expect(snapshots.getByText("0")).toBeDefined();
  expect(snapshots.getByText("n = 1")).toBeDefined();
  expect(within(await screen.findByRole("table", { name: "Orchard" })).getByRole("rowheader", { name: "ExampleHandle" })).toBeDefined();
  expect(screen.getByText(/Results use complete Oracle’s Elixir games/)).toBeDefined();
  const players = within(screen.getByRole("table", { name: "Player results for Orchard" }));
  const observed = within(players.getByRole("row", { name: /^ExampleHandle / }));
  expect(observed.getByText("2 of 3 observed")).toBeDefined();
  expect(observed.getByText("0 / 2 / 5")).toBeDefined();
  expect(observed.getByText("Ratio: 2.5")).toBeDefined();
  expect(observed.getByRole("listitem").textContent).toBe("Test champion — 2 games, 50% win rate (1 of 2)");
  const zero = within(players.getByRole("row", { name: /^ZeroDeaths / }));
  expect(zero.getByText("0 / 0 / 0")).toBeDefined();
  expect(zero.getByText("No ratio (0 deaths)")).toBeDefined();
  expect(zero.getByRole("listitem").textContent).toBe("Champion 992 — 1 game, 0% win rate (0 of 1)");
  const missing = within(players.getByRole("row", { name: /^Unmeasured / }));
  expect(missing.getByText("0 of 1 observed")).toBeDefined();
  expect(missing.getByText("Not measured")).toBeDefined();
  expect(missing.getByText("No measured games")).toBeDefined();
  expectNamedControls(["Competition", "Season", "Stage", "Cohort patch", "Team", "Opponent", "Side", "Last 10 games"]);

  await select("Season", "2025");
  await select("Stage", "Archive stage");
  const plot = await screen.findByRole("img", { name: /Measured game coordinates/ });
  expect(requests(fetch, "macro").at(-1)).toMatchObject({ season: "2025", stage: "Old/Stage" });
  expect(requests(fetch, "rosters").at(-1)).toEqual(requests(fetch, "macro").at(-1));
  expect(await screen.findByText("No player appearances recorded for this cohort.")).toBeDefined();
  expect(screen.queryByRole("table", { name: "Player results for Orchard" })).toBeNull();
  expect(plot.querySelectorAll("circle")).toHaveLength(1);
  expect(screen.getByText("6:08")).toBeDefined();
  expect(screen.getByText("Orchard → Harbor")).toBeDefined();
  expect(screen.getByText("Victim: (2000, 4000)")).toBeDefined();
  expect(screen.getByText("Void Grub")).toBeDefined();
  expect(screen.getByText("Position not measured")).toBeDefined();
  expect(screen.getByText("Turret plate · bot")).toBeDefined();
  expectNamedControls(["Game sample", "Map events"]);
  await select("Map events", "Objective slays");
  expect(await screen.findByText("No coordinates measured for these events.")).toBeDefined();

  const last10 = screen.getByRole("switch", { name: "Last 10 games", checked: true });
  last10.focus();
  await userEvent.keyboard(" ");
  await waitFor(() => expect(requests(fetch, "macro").at(-1)).not.toHaveProperty("last10"));
});

test("scouting distinguishes unmeasured structure control from zero credit and opens the selected game timeline", async () => {
  fetchReports((url) => respond(url.searchParams.get("stage") === "Old/Stage" ? structures : uncovered));
  mount(() => <Scouting />);
  expect(await screen.findByText(/Structure-event coverage is unavailable/)).toBeDefined();
  expect(screen.queryByRole("table", { name: "Structure control rates" })).toBeNull();

  await select("Season", "2025");
  await select("Stage", "Archive stage");
  const rates = within(await screen.findByRole("table", { name: "Structure control rates" }));
  expect(screen.getByText("2 / 3 games with recorded structure events.")).toBeDefined();
  expect(screen.getByText(/events credited to Orchard \/ all events of that type credited to either team/)).toBeDefined();
  expect(rates.getByRole("row", { name: "Tower 50% 1 / 2 0" })).toBeDefined();
  expect(rates.getByRole("row", { name: "Fortifier 0% 0 / 1 0" })).toBeDefined();
  expect(rates.getByRole("row", { name: "Base Not measured 0 / 0 1" })).toBeDefined();

  const timeline = within(screen.getByRole("table", { name: "Structure timeline" }));
  expect(timeline.getAllByRole("row")).toEqual([
    timeline.getByRole("row", { name: "Clock Structure Destroyed side Credited team" }),
    timeline.getByRole("row", { name: "8:00 Tower Red Orchard" }),
    timeline.getByRole("row", { name: "13:32 Tower Blue Harbor" }),
  ]);
  expectNamedControls(["Structure game"]);
  await select("Structure game", "synthetic-game-b");
  expect(timeline.queryByRole("row", { name: "8:00 Tower Red Orchard" })).toBeNull();
  expect(timeline.getByRole("row", { name: "17:40 Fortifier Unknown side Harbor" })).toBeDefined();
  expect(timeline.getByRole("row", { name: "Not measured Base Red Uncredited" })).toBeDefined();
});

test("league displays only complete series and keeps patch denominators and missing rates distinct", async () => {
  const fetch = fetchReports((url) => {
    const patch = url.searchParams.get("patch") ?? undefined;
    if (!url.searchParams.has("comparePatch")) return respond(league);
    return respond({ ...league, cohort: { ...cohort, filters: { ...cohort.filters, patch } }, comparison: {
      previous: { games: 2, filters: { ...cohort.filters, patch: "16.9" } },
      rolePicks: [{ role: "top", championId: 991, picks: { current: { n: 2, N: 4 }, previous: { n: 0, N: 3 }, change: 0.5 },
        wins: { current: { n: 1, N: 2 }, previous: { n: 0, N: 0 }, change: null } }],
      bans: [{ championId: 991, bans: { current: { n: 1, N: 2 }, previous: { n: 1, N: 1 }, change: -0.5 } }],
    } } satisfies LeagueReport);
  });
  mount(() => <League />);
  const records = within(await screen.findByRole("table", { name: "Records from complete series" }));
  expect(within(records.getByRole("row", { name: "Orchard 1 0" })).getByRole("rowheader").textContent).toBe("Orchard");
  expect(within(screen.getByRole("region", { name: "Complete series results" })).getAllByRole("listitem")).toHaveLength(1);
  expect(requests(fetch, "league")).toEqual([{ competition: "domestic" }]);
  const roster = within(await screen.findByRole("table", { name: "Orchard" }));
  expect(roster.getByRole("row", { name: "Mid ExampleHandle 3" })).toBeDefined();
  expect(screen.queryByRole("table", { name: /Player results for/ })).toBeNull();
  expectNamedControls(["Draft view", "Draft role", "Competition", "Season", "Stage", "Team", "Opponent", "Cohort patch", "Side", "Last 10 games"]);
  await select("Competition", "International");
  await select("Team", "Orchard");
  await select("Opponent", "Harbor");
  await select("Side", "Red");
  await select("Cohort patch", "16.10");
  await select("Compare with patch", "16.9");
  const top = within(await screen.findByRole("table", { name: "Top champion picks" }));
  expect(await top.findByText("+50 pp")).toBeDefined();
  expect(top.getByText("2 / 4")).toBeDefined();
  expect(top.getByText("0 / 3")).toBeDefined();
  expect(top.getByText("No comparable rate")).toBeDefined();
  const latest = { competition: "international", teamKey: "orchard", opponentKey: "harbor", side: "red", patch: "16.10" };
  expect(requests(fetch, "league").at(-1)).toEqual({ ...latest, comparePatch: "16.9" });
  expect(requests(fetch, "rosters").at(-1)).toEqual(latest);
  expectNamedControls(["Compare with patch"]);
  await select("Draft view", "Bans");
  expect(await within(screen.getByRole("table", { name: "Champion bans" })).findByText("-50 pp")).toBeDefined();
  await select("Cohort patch", "16.9");
  await waitFor(() => expect(requests(fetch, "league").at(-1)).toEqual({ ...latest, patch: "16.9" }));
});

test("changing cohort aborts superseded responses and retries an error without losing the filter", async () => {
  let finish!: (value: Response) => void;
  let originalSignal: AbortSignal | null | undefined;
  let updated = 0;
  const fetch = fetchReports((url, init) => {
    if (!url.searchParams.has("side")) {
      originalSignal = init.signal;
      return new Promise((resolve) => { finish = resolve; });
    }
    if (updated++ === 0) return respond({}, 503);
    return respond({ ...uncovered, cohort: { ...uncovered.cohort, games: 0 } });
  });
  mount(() => <Scouting />);
  expect(await screen.findByText("Loading scouting report…")).toBeDefined();
  await select("Side", "Blue");
  expect((await screen.findByRole("alert")).textContent).toContain("Unable to load scouting report");
  expect(originalSignal?.aborted).toBe(true);
  finish(respond(uncovered));
  const retry = screen.getByRole("button", { name: "Retry" });
  retry.focus();
  await userEvent.keyboard("{Enter}");
  expect(await screen.findByText("No games match these filters.", { exact: false })).toBeDefined();
  expect(requests(fetch, "macro").map((query) => query.side)).toEqual([undefined, "blue", "blue"]);
  expect(screen.queryByRole("heading", { name: "Macro map" })).toBeNull();
});
