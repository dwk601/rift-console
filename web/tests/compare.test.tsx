import { screen, waitFor, within } from "@testing-library/dom";
import userEvent from "@testing-library/user-event";
import { render } from "@solidjs/web";
import { createAgent } from "@ui-sdk/solid/agent";
import { createSignal } from "solid-js";
import { afterEach, expect, test, vi } from "vitest";
import Compare from "../src/features/compare/Compare";
import type { H2HReport, H2HTeam } from "../src/features/compare/contracts";
import type { Catalog, LeagueReport, Snapshot } from "../src/features/reports/contracts";

const catalog: Catalog = {
  teams: [
    { key: "spruce", name: "Spruce", hasLck: true }, { key: "flint", name: "Flint", hasLck: true },
    { key: "delta", name: "Delta", hasLck: true }, { key: "ridge", name: "Ridge", hasLck: false },
  ],
  patches: [], stages: [], champions: [{ id: 901, name: "Amber" }, { id: 902, name: "Quartz" }, { id: 903, name: "Zinc" }],
};
const snapshot = (minute: number, value: number | null, n: number): Snapshot => ({
  minute, goldDiff: { value, n }, xpDiff: { value: null, n: 0 }, csDiff: { value: null, n: 0 },
});
const noRate = { n: 0, N: 0 };
const seasonFilters = { competition: "domestic", season: 2025 } as const;
const recentFilters = { competition: "domestic", season: 2026, last10: true } as const;
const teamScope = { ...seasonFilters, teamKey: "flint" };
const otherScope = { ...seasonFilters, teamKey: "spruce" };
const blank = (teamKey: string, games: number, recent = false): H2HTeam => ({
  cohort: { filters: { ...(recent ? recentFilters : seasonFilters), teamKey }, games },
  rolePicks: [],
  bansByTeam: { coverage: { measuredGames: 0, cohortGames: games }, bans: [] },
  bansAgainstTeam: { coverage: { measuredGames: 0, cohortGames: games }, bans: [] },
  scouting: { coverage: { measuredGames: 0, cohortGames: games }, snapshots: [],
    firsts: { blood: noRate, tower: noRate, dragon: noRate, herald: noRate, baron: noRate } },
  events: { status: games === 0 ? "no_games" : recent ? "outside_grid_coverage" : "no_clean_grid_games",
    coverage: { measuredGames: 0, cohortGames: games } },
});
const flint = blank("flint", 24), spruce = blank("spruce", 34);
const archive: H2HReport = {
  team: { ...flint,
    rolePicks: [{ role: "mid", championId: 901, picks: { n: 6, N: 19 }, wins: { n: 3, N: 6 } }],
    bansByTeam: { coverage: { measuredGames: 9, cohortGames: 24 }, bans: [{ championId: 903, bans: { n: 6, N: 9 } }] },
    bansAgainstTeam: { coverage: { measuredGames: 12, cohortGames: 24 }, bans: [{ championId: 902, bans: { n: 7, N: 12 } }] },
    scouting: { ...flint.scouting, coverage: { measuredGames: 22, cohortGames: 24 },
      snapshots: [snapshot(10, -200, 7), snapshot(15, -0.049, 6), snapshot(20, null, 0), snapshot(25, 30, 4)],
      firsts: { ...flint.scouting.firsts, blood: { n: 0, N: 16 } } },
    events: { status: "available", coverage: { measuredGames: 4, cohortGames: 24 } },
  },
  opponent: { ...spruce,
    rolePicks: [{ role: "mid", championId: 901, picks: { n: 3, N: 29 }, wins: { n: 2, N: 3 } }],
    scouting: { ...spruce.scouting, coverage: { measuredGames: 28, cohortGames: 34 }, snapshots: [snapshot(10, 400, 20), snapshot(15, 0.049, 9), snapshot(20, -0.05, 9)] },
  },
  sources: { picks: "Leaguepedia", bans: "Leaguepedia", scouting: "Oracle's Elixir", events: "Clean GRID" },
  sharedComfort: [{ role: "mid", championId: 901, teamPicks: { n: 6, N: 19 }, opponentPicks: { n: 3, N: 29 } }],
};
const recent: H2HReport = {
  ...archive, team: { ...blank("flint", 8, true), scouting: { ...blank("flint", 8, true).scouting,
    coverage: { measuredGames: 5, cohortGames: 8 }, snapshots: [snapshot(10, 71, 5)] } },
  opponent: blank("spruce", 0, true), sharedComfort: [],
};

const agent = createAgent();
let cleanup: (() => void) | undefined;
function mount(search = () => "") {
  const root = document.createElement("div");
  document.body.append(root);
  const dispose = render(() => <Compare search={search()} />, root);
  cleanup = () => { dispose(); root.remove(); };
}
afterEach(() => { cleanup?.(); vi.unstubAllGlobals(); });

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}

function mockFetch(h2h: (url: URL, init: RequestInit) => Response | Promise<Response>) {
  const fetch = vi.fn((path: string, init: RequestInit) => {
    const url = new URL(path, location.origin);
    switch (url.pathname) {
      case "/api/v1/catalog": return Promise.resolve(json(catalog));
      case "/api/v1/h2h": return Promise.resolve(h2h(url, init));
      case "/api/v1/league": {
        const isRecent = url.searchParams.has("last10");
        const isFlint = url.searchParams.get("teamKey") === "flint";
        const league: LeagueReport = {
          cohort: isRecent ? recent.team.cohort : isFlint ? flint.cohort : spruce.cohort,
          draft: { rolePicks: [], bans: [] }, series: [],
          seriesRecords: isRecent ? [] : isFlint ? [{ teamKey: "flint", wins: 6, losses: 4 }] : [{ teamKey: "spruce", wins: 8, losses: 6 }],
        };
        return Promise.resolve(json(league));
      }
      case "/assets/champions/champion.json": return Promise.resolve(json({ data: { Amber: { key: "901", image: { full: "Amber.png" } } } }));
      default: throw new Error(`Unexpected request: ${url.pathname}`);
    }
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function requests(fetch: ReturnType<typeof mockFetch>, endpoint: "h2h" | "league") {
  return fetch.mock.calls.map(([path, init]) => [new URL(path, location.origin), init] as const)
    .filter(([url]) => url.pathname === `/api/v1/${endpoint}`);
}

function params(fetch: ReturnType<typeof mockFetch>, endpoint: "h2h" | "league") {
  return requests(fetch, endpoint).map(([url]) => Object.fromEntries(url.searchParams));
}

async function choose(label: string, option: string) {
  const choices = await agent.query({ text: option, within: label });
  if (!Array.isArray(choices)) throw new Error(choices.error);
  const item = choices.flatMap((choice) => choice.items ?? []).find((entry) => entry.label === option);
  expect(item).toBeDefined();
  const outcome = await agent.act({ steps: [{ ref: label, action: "setValue", args: [item!.value] }] });
  expect(outcome.ok, outcome.error?.message).toBe(true);
}

const pairing = { teamKey: "flint", opponentKey: "spruce" };
const archiveRequest = { competition: "domestic", season: "2025", ...pairing };
const recentRequest = { ...archiveRequest, season: "2026", last10: "true" };

test("two catalog selections drive one shared window and keep signed gold independent of team color", async () => {
  const fetch = mockFetch((url) => json(url.searchParams.has("last10") ? recent : archive));
  mount();
  expect(await screen.findByRole("heading", { name: "Choose two teams" })).toBeDefined();
  expect(params(fetch, "h2h")).toEqual([]);
  const components = agent.snapshot().filter((entry) => !entry.offPage && entry.component !== "more");
  expect(components.every((entry) => Boolean(entry.label))).toBe(true);
  expect(components.map((entry) => entry.label)).toEqual(expect.arrayContaining(["Blue team", "Red team", "Shared window"]));
  const window = within(screen.getByRole("radiogroup", { name: "Shared window" }));
  const defaultWindow = window.getByRole("radio", { name: "LCK 2025", checked: true });
  const user = userEvent.setup();
  const blueTeam = screen.getByRole("combobox", { name: "Blue team" });
  blueTeam.focus();
  await user.keyboard("{ArrowDown}");
  expect(await screen.findByRole("option", { name: "Delta" })).toBeDefined();
  expect(screen.queryByRole("option", { name: "Ridge" })).toBeNull();
  await user.keyboard("{Escape}");
  expect(document.activeElement).toBe(blueTeam);
  await choose("Blue team", "Flint");
  expect(params(fetch, "h2h")).toEqual([]);
  const redTeam = screen.getByRole("combobox", { name: "Red team" });
  redTeam.focus();
  await user.keyboard("{ArrowDown}");
  expect(await screen.findByRole("option", { name: "Spruce" })).toBeDefined();
  expect(screen.queryByRole("option", { name: "Flint" })).toBeNull();
  await user.keyboard("{Escape}");
  expect(document.activeElement).toBe(redTeam);
  await choose("Red team", "Spruce");

  const gold = within(await screen.findByRole("table", { name: "Average gold difference" }));
  expect(params(fetch, "h2h")).toEqual([archiveRequest]);
  const ten = within(gold.getByRole("rowheader", { name: "10 min" }).closest("tr")!);
  const blue = ten.getByText("-200"), red = ten.getByText("+400");
  expect(blue.getAttribute("data-sign")).toBe("-1");
  expect(red.getAttribute("data-sign")).toBe("1");
  const track = (number: HTMLElement) => number.closest("td")?.querySelector("svg");
  expect(track(blue)?.getAttribute("data-side")).toBe("blue");
  expect(track(red)?.getAttribute("data-side")).toBe("red");
  expect(track(blue)?.querySelector("rect")?.getAttribute("width")).toBe("50");
  expect(track(red)?.querySelector("rect")?.getAttribute("width")).toBe("100");
  expect(ten.getByRole("button", { name: "Thin: Flint gold at 10 minutes",
    description: "7 of 24 games in this window. Source: Oracle's Elixir" })).toBeDefined();
  expect(gold.getAllByText("0").map((number) => number.getAttribute("data-sign"))).toEqual(["0", "0"]);
  expect(gold.getByText("-0.1").getAttribute("data-sign")).toBe("-1");
  expect(gold.getByText("+30")).toBeDefined();
  expect(gold.getByRole("button", { name: "Not measured: Flint gold at 20 minutes" }).closest("td")?.textContent).toContain("No snapshot");
  expect(await screen.findByText("6–4")).toBeDefined();
  expect(await screen.findByText("8–6")).toBeDefined();
  expect(params(fetch, "league")).toEqual([
    { competition: "domestic", season: "2025", teamKey: "flint" }, { competition: "domestic", season: "2025", teamKey: "spruce" },
  ]);

  defaultWindow.focus();
  await user.keyboard("{ArrowRight}");
  expect(window.getByRole("radio", { name: "Last 10 (2026)", checked: true })).toBe(document.activeElement);
  expect(await screen.findByText("+71")).toBeDefined();
  expect(params(fetch, "h2h")).toEqual([archiveRequest, recentRequest]);
  expect((await screen.findByRole("region", { name: "Comparison samples" })).textContent).toContain("No games for Spruce in this window.");
  expect(screen.getByText("No event data for 2026. Map positions and objective timing cover LCK 2025 only.")).toBeDefined();
  expect(screen.queryByText("-200")).toBeNull();
  expect(screen.queryByText("8–6")).toBeNull();
  expect(await screen.findByText("No complete series in this window.")).toBeDefined();
  expect(params(fetch, "league").slice(2)).toEqual([{ competition: "domestic", season: "2026", last10: "true", teamKey: "flint" }]);
  await choose("Shared window", "LCK 2025");
  expect(await screen.findByText("-200")).toBeDefined();
  expect(params(fetch, "h2h").at(-1)).toEqual(archiveRequest);
});

test("draft and objective evidence uses the correct direction, source, and denominators", async () => {
  const fetch = mockFetch(() => json(archive));
  mount(() => "?teamKey=flint&opponentKey=spruce&side=red&stage=injected");
  const picks = within(await screen.findByRole("table", { name: "Most-played champions" }));
  expect(params(fetch, "h2h")).toEqual([archiveRequest]);
  const mid = within(picks.getByRole("rowheader", { name: "Mid" }).closest("tr")!);
  expect(mid.getByRole("button", { name: "Thin: Flint Mid Amber picks",
    description: "6 of 19 recorded picks in this role. Source: Leaguepedia" })).toBeDefined();
  const against = screen.getByRole("heading", { name: "Bans against Flint" }).closest("section")!;
  expect(within(against).getByRole("button", { name: "Thin: Quartz bans against Flint",
    description: "7 of 12 games with recorded bans. Source: Leaguepedia" })).toBeDefined();
  expect(within(against).queryByText("Zinc")).toBeNull();
  const by = screen.getByRole("heading", { name: "Bans by Flint" }).closest("section")!;
  expect(within(by).getByRole("button", { name: "Thin: Zinc bans by Flint",
    description: "6 of 9 games with recorded bans. Source: Leaguepedia" })).toBeDefined();
  const comfort = within(screen.getByRole("table", { name: "Shared comfort picks" }));
  expect(comfort.getByRole("rowheader", { name: "Amber Mid" })).toBeDefined();
  expect(comfort.getByRole("button", { name: "Thin: Flint shared Mid Amber", description: /^6 of 19 / })).toBeDefined();
  expect(comfort.getByRole("button", { name: "Solid: Spruce shared Mid Amber", description: /^3 of 29 / })).toBeDefined();
  const firsts = within(screen.getByRole("table", { name: "First objectives" }));
  expect(firsts.getByText("0 of 16")).toBeDefined();
  expect(firsts.getByRole("button", { name: "Thin: Flint first blood" })).toBeDefined();
  expect(firsts.getByRole("button", { name: "Not measured: Spruce first blood" })).toBeDefined();
  expect(await agent.act({ steps: [{ ref: "Thin: Quartz bans against Flint", action: "press" }] })).toMatchObject({ ok: true });
  expect((await screen.findByRole("tooltip")).textContent).toBe("7 of 12 games with recorded bans. Source: Leaguepedia");
});

test("unordered draft evidence shows only the three highest counts, breaking ties by champion ID", async () => {
  const pick = (championId: number, n: number): H2HTeam["rolePicks"][number] =>
    ({ championId, role: "mid", picks: { n, N: 19 }, wins: { n: 0, N: n } });
  const ban = (championId: number, n: number): H2HTeam["bansByTeam"]["bans"][number] =>
    ({ championId, bans: { n, N: 12 } });
  mockFetch(() => json({
    ...archive,
    sharedComfort: [{ ...archive.sharedComfort[0], teamPicks: { n: 7, N: 19 } }],
    team: { ...archive.team,
      rolePicks: [pick(903, 4), pick(904, 4), pick(902, 4), pick(901, 7)],
      bansByTeam: { coverage: { measuredGames: 12, cohortGames: 24 }, bans: [ban(904, 2), ban(903, 2), ban(902, 8), ban(901, 2)] },
      bansAgainstTeam: { ...archive.team.bansAgainstTeam, bans: [ban(903, 3), ban(902, 3), ban(901, 3), ban(904, 9)] },
    },
  }));
  mount(() => "?teamKey=flint&opponentKey=spruce");
  const picks = within(await screen.findByRole("table", { name: "Most-played champions" }));
  const mid = picks.getByRole("rowheader", { name: "Mid" }).closest("tr")!;
  const by = screen.getByRole("heading", { name: "Bans by Flint" }).closest("section")!;
  const against = screen.getByRole("heading", { name: "Bans against Flint" }).closest("section")!;
  const displayed = (area: HTMLElement, label: RegExp) =>
    within(area).getAllByRole("button", { name: label }).map((button) => button.getAttribute("aria-label"));
  expect({
    picks: displayed(mid, /Flint Mid .* picks/),
    by: displayed(by, / bans by Flint$/),
    against: displayed(against, / bans against Flint$/),
  }).toEqual({
    picks: ["Thin: Flint Mid Amber picks", "Thin: Flint Mid Quartz picks", "Thin: Flint Mid Zinc picks"],
    by: ["Thin: Quartz bans by Flint", "Thin: Amber bans by Flint", "Thin: Zinc bans by Flint"],
    against: ["Thin: Champion 904 bans against Flint", "Thin: Amber bans against Flint", "Thin: Quartz bans against Flint"],
  });
});

test("invalid route choices fetch nothing; stale or wrong-window reports cannot replace a current comparison", async () => {
  let resolveArchive!: (response: Response) => void;
  const delayed = new Promise<Response>((resolve) => { resolveArchive = resolve; });
  const staleResponse = json(archive);
  const readStaleBody = vi.spyOn(staleResponse, "json");
  let recentAttempts = 0;
  const fetch = mockFetch((url) => {
    if (!url.searchParams.has("last10")) return delayed;
    if (++recentAttempts === 1) return json({}, 503);
    return json(recentAttempts === 2 ? archive : recent);
  });
  const [search, navigate] = createSignal("?teamKey=flint&opponentKey=flint");
  mount(search);
  expect(await screen.findByRole("heading", { name: "Choose two teams" })).toBeDefined();
  expect(params(fetch, "h2h")).toEqual([]);
  navigate("?teamKey=flint&opponentKey=spruce");
  await waitFor(() => expect(params(fetch, "h2h")).toEqual([archiveRequest]));
  expect(screen.getByText("Loading team comparison…").getAttribute("role")).toBe("status");
  navigate("?teamKey=flint&opponentKey=spruce&season=2026&last10=true");
  expect((await screen.findByRole("alert")).textContent).toContain("Unable to load the comparison");
  expect(requests(fetch, "h2h")[0][1].signal?.aborted).toBe(true);
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByRole("alert")).toBeDefined();
  expect(params(fetch, "league")).toEqual([]);
  expect(screen.queryByText("-200")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("+71")).toBeDefined();
  resolveArchive(staleResponse);
  await waitFor(() => expect(readStaleBody).toHaveBeenCalledOnce());
  await readStaleBody.mock.results[0].value;
  expect(screen.getByText("+71")).toBeDefined();
  expect(screen.queryByText("-200")).toBeNull();
  expect(params(fetch, "h2h")).toEqual([archiveRequest, recentRequest, recentRequest, recentRequest]);
});

test("an empty comparison never widens the sample", async () => {
  const fetch = mockFetch(() => json({ ...recent, team: blank("delta", 0, true) }));
  mount(() => "?teamKey=delta&opponentKey=spruce&season=2026&last10=true");
  expect(await screen.findByRole("heading", { name: "No games to compare in this window" })).toBeDefined();
  expect(screen.queryByRole("table", { name: "Average gold difference" })).toBeNull();
  expect(params(fetch, "h2h")).toEqual([{ ...recentRequest, teamKey: "delta" }]);
  expect(params(fetch, "league")).toEqual([]);
});
