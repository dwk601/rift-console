import { render } from "@solidjs/web";
import { createAgent } from "@ui-sdk/solid/agent";
import { screen, waitFor, within } from "@testing-library/dom";
import userEvent from "@testing-library/user-event";
import { createSignal, flush } from "solid-js";
import { afterEach, expect, test, vi } from "vitest";
import Brief, { type BriefProps } from "../src/features/brief";
import type { DraftBoard, SeriesSummary } from "../src/features/draft/contracts";
import type { Catalog, Filters, LeagueReport, RosterReport } from "../src/features/reports/contracts";

const agent = createAgent();
const preferred: SeriesSummary = { seriesId: 71, format: 3, teams: ["birch", "cedar"], revision: 0 };
const working: SeriesSummary = { seriesId: 88, format: 3, teams: ["dune", "fen"], revision: 22 };
const labels: Record<string, string> = { birch: "Birch", cedar: "Cedar", dune: "Dune", fen: "Fen" };
const catalog: Catalog = {
  teams: Object.entries(labels).map(([key, name]) => ({ key, name, hasLck: true })),
  champions: ["Burned", "Restored", "Current Ban", "Eligible", "Unrelated", "No Sample"].map((name, index) => ({ name, id: 901 + index })),
  stages: [{ key: "championship", name: "Synthetic Championship", season: 2090, domestic: true, lastGameAt: "2090-04-01" }],
  patches: [], latestDomesticStage: "championship",
};
const past: DraftBoard["games"][number] = { number: 1, blueTeamKey: "dune", redTeamKey: "fen", winnerTeamKey: "fen",
  actions: [{ side: "blue", kind: "pick", championId: 901 }, { side: "red", kind: "ban", championId: 902 }] };
const active: DraftBoard = { ...working, score: [0, 1], games: [past, {
  number: 2, blueTeamKey: "fen", redTeamKey: "dune", actions: [{ side: "blue", kind: "ban", championId: 903 }],
}], nextTurn: { step: 2, side: "red", kind: "ban", phase: "ban1", teamKey: "dune" },
  legalChampionIds: [902, 904, 905, 906], ineligible: [], canStartGame: false, canUndo: true, canSkipBan: true, canFinishGame: false };
const between: DraftBoard = { ...active, games: [past], nextTurn: null, legalChampionIds: [], canStartGame: true, canUndo: false, canSkipBan: false };
const locked: DraftBoard = { ...active, nextTurn: null, legalChampionIds: [], canSkipBan: false, canFinishGame: true };
const finished: DraftBoard = { ...between, winnerTeamKey: "fen", canStartGame: false };

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { "Content-Type": "application/json" } });
const cohort = (filters: Filters, games: number) => ({ filters, resolvedStage: "championship", games });
const frequency = (n: number, N: number) => ({ n, N });
const roster = (teamKey?: string): RosterReport => ({ cohort: cohort({ teamKey }, teamKey === "fen" ? 24 : 0),
  roles: teamKey === "fen" ? [
    { teamKey: "fen", role: "top", handle: "fixture-reserve", games: 2 },
    { teamKey: "fen", role: "top", handle: "fixture-lead", games: 22 },
    { teamKey: "fen", role: "mid", handle: "fixture-unmeasured", games: 24 },
  ] : [],
  players: teamKey === "fen" ? [
    { teamKey: "dune", handle: "fixture-lead", games: 5, measuredGames: 5, kda: null, champions: [{ championId: 905, wins: frequency(5, 5) }] },
    { teamKey: "fen", handle: "fixture-lead", games: 24, measuredGames: 19, kda: null,
      champions: [{ championId: 904, wins: frequency(0, 1) }, { championId: 901, wins: frequency(6, 8) },
        { championId: 903, wins: frequency(2, 4) }, { championId: 906, wins: frequency(0, 0) }, { championId: 902, wins: frequency(3, 6) }] },
  ] : [],
});
const league = (teamKey?: string, opponentKey?: string): LeagueReport => ({
  cohort: cohort({ teamKey, opponentKey }, teamKey === "dune" && !opponentKey ? 12 : teamKey === "fen" && !!opponentKey ? 6 : 0),
  draft: {
    rolePicks: teamKey === "dune" && !opponentKey ? [901, 902, 903, 904].map((championId) => ({
      role: "top", championId, picks: frequency(3, 12), wins: frequency(2, 3),
    })) : [],
    bans: teamKey === "fen" && opponentKey === "dune" ? [901, 903, 905, 904, 902].map((championId, index) => ({
      championId, bans: frequency(6 - index, 6),
    })) : [],
  }, series: [], seriesRecords: [],
});

let cleanup: (() => void) | undefined;
afterEach(() => { cleanup?.(); cleanup = undefined; vi.unstubAllGlobals(); });

function mount(initial: SeriesSummary | null = working) {
  const root = document.createElement("div");
  document.body.append(root);
  const [series, setSeries] = createSignal<SeriesSummary | undefined>(initial ?? undefined);
  const [presentation, setPresentation] = createSignal(false);
  const [status, setStatus] = createSignal<ReturnType<BriefProps["selection"]["status"]>>("ready");
  const refresh = vi.fn(() => setStatus("loading"));
  const selection: BriefProps["selection"] = {
    series, status, refresh, teamName: (key) => labels[key] ?? key, briefTeams: () => ["cedar", "birch"],
  };
  const dispose = render(() => <Brief selection={selection} presentation={presentation()} setPresentation={setPresentation} />, root);
  cleanup = () => { dispose(); root.remove(); };
  return { setSeries, setStatus, refresh };
}

function stub(board = active, override?: (url: URL) => Response | Promise<Response> | undefined) {
  const fetcher = vi.fn(async (path: string, init?: RequestInit) => {
    expect(init?.method ?? "GET").toBe("GET");
    const url = new URL(path, window.location.origin);
    const custom = override?.(url);
    if (custom) return custom;
    const team = url.searchParams.get("teamKey") ?? undefined;
    const opponent = url.searchParams.get("opponentKey") ?? undefined;
    if (url.pathname === "/assets/champions/champion.json") return json({ data: { Fixture: { key: "902", image: { full: "Fixture.png" } } } });
    if (url.pathname === "/api/v1/catalog") return json(catalog);
    if (url.pathname === `/api/v1/draft/series/${board.seriesId}`) return json(board);
    if (url.pathname === `/api/v1/draft/series/${preferred.seriesId}`) return json({ ...between, ...preferred, games: [] });
    if (url.pathname === "/api/v1/rosters") return json(roster(team));
    if (url.pathname === "/api/v1/league") return json(league(team, opponent));
    throw new Error(`Unexpected path: ${path}`);
  });
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}

const top = async () => within(await screen.findByRole("article", { name: "Top brief" }));

function expectPool(card: Awaited<ReturnType<typeof top>>, names: string[]) {
  const pool = within(card.getByRole("list", { name: "Top pool left" }));
  expect(pool.getAllByRole("listitem")).toHaveLength(names.length);
  for (const name of names) expect(pool.getByText(name)).toBeDefined();
}

test("renders five roles for the selected series with only eligible results and scoped ban evidence", async () => {
  const fetcher = stub();
  mount();
  expect(screen.getByRole("heading", { name: "Dune vs Fen" })).toBeDefined();
  expect(screen.queryByRole("heading", { name: "Cedar vs Birch" })).toBeNull();
  const card = await top();
  expect(screen.getAllByRole("article").map((article) => within(article).getByRole("heading", { level: 2 }).textContent))
    .toEqual(["Top", "Jungle", "Mid", "Bot", "Support"]);
  expect(screen.getByText("Current draft · Game 2 · Hard fearless")).toBeDefined();
  expect(card.getByText("fixture-lead")).toBeDefined();
  expect(card.getByRole("button", { name: "Solid: Top appearances for fixture-lead", description: /^22 of 24 Fen games/ })).toBeDefined();
  expect(card.getByText("Most played and still available (results across all roles).")).toBeDefined();
  expect(card.getByText("0 wins in 1 game")).toBeDefined();
  expect(card.getByRole("button", { name: "Thin: Top opponent: Restored wins", description: /^3 of 6 measured games/ })).toBeDefined();
  expect(card.getByRole("button", { name: "Thin: Top ban: Eligible", description: "3 of 6 recorded head-to-head drafts. Source: Leaguepedia draft records" })).toBeDefined();
  expectPool(card, ["Restored", "Eligible"]);
  expect(card.getByText("2 of 4 champions from this team’s recorded role picks are available.")).toBeDefined();
  expect(card.queryByText(/Burned|Current Ban|Unrelated|No Sample|fixture-reserve/)).toBeNull();
  expect(within(screen.getByRole("article", { name: "Mid brief" })).getByText("No measured champion results for this handle.")).toBeDefined();
  expect(fetcher.mock.calls.map(([path]) => path)).toEqual(expect.arrayContaining([
    "/api/v1/rosters?teamKey=fen", "/api/v1/league?teamKey=dune", "/api/v1/league?teamKey=fen&opponentKey=dune",
  ]));
  expect(fetcher.mock.calls.map(([path]) => path)).not.toContain("/api/v1/draft/series/71");
  const evidence = card.getByRole("button", { name: "Thin: Top ban: Eligible" });
  await userEvent.click(evidence);
  expect((await screen.findByRole("tooltip")).textContent).toContain("3 of 6 recorded head-to-head drafts");
});

test.each([
  { board: between, game: "Next draft · Game 2 · Hard fearless", pool: ["Restored", "Current Ban", "Eligible"] },
  { board: locked, game: "Draft locked for this game · Hard fearless", pool: [] },
  { board: finished, game: "Series complete · Hard fearless", pool: [] },
])("shows the right pool for $game", async ({ board, game, pool }) => {
  stub(board);
  mount();
  const card = await top();
  expect(screen.getByText(game)).toBeDefined();
  if (pool.length) {
    expectPool(card, pool);
  } else {
    expect(card.queryByRole("list", { name: "Top pool left" })).toBeNull();
    expect(card.getAllByText("No open draft choices.")).toHaveLength(2);
    expect(card.getByText("fixture-lead")).toBeDefined();
  }
});

test("switches prep and TV through named controls and drops stale data after a shared selection changes", async () => {
  let release!: (response: Response) => void;
  const fetcher = stub(active, (url) => {
    if (url.searchParams.get("teamKey") === "dune" && url.pathname.endsWith("/rosters")) {
      return new Promise((resolve) => { release = resolve; });
    }
  });
  const state = mount();
  await top();
  const visible = () => agent.snapshot().filter((entry) => !entry.offPage && entry.component !== "more");
  expect(visible().every((entry) => entry.label)).toBe(true);
  expect(visible().map((entry) => entry.label)).toEqual(expect.arrayContaining(["TV mode", "Prep Fen instead"]));
  const tv = screen.getByRole("button", { name: "TV mode", pressed: false });
  tv.focus();
  await userEvent.keyboard(" ");
  expect(screen.getByRole("button", { name: "TV mode", pressed: true })).toBe(tv);
  expect(screen.queryByRole("button", { name: "Prep Fen instead" })).toBeNull();
  const tvEntry = visible().find(({ label }) => label === "TV mode");
  const tvResult = await agent.act({ steps: [{ ref: "TV mode", action: "setPressed", args: [false] }] });
  expect(tvResult.ok, `${tvResult.error?.message} (${tvEntry?.actions})`).toBe(true);
  expect(screen.getByRole("button", { name: "TV mode", pressed: false })).toBe(tv);

  expect(await agent.act({ steps: [{ ref: "Prep Fen instead", action: "press" }] })).toMatchObject({ ok: true });
  expect(await screen.findByRole("heading", { name: "Fen vs Dune" })).toBeDefined();
  expect(screen.queryByText("fixture-lead")).toBeNull();
  await waitFor(() => expect(release).toBeTypeOf("function"));
  const pending = fetcher.mock.calls.find(([path]) => path === "/api/v1/rosters?teamKey=dune")?.[1]?.signal;
  state.setSeries(preferred);
  flush();
  expect(await screen.findByRole("heading", { name: "Cedar vs Birch" })).toBeDefined();
  expect(await screen.findByText("No games for Birch in Synthetic Championship.")).toBeDefined();
  expect(pending?.aborted).toBe(true);
  release(json({ ...roster("fen"), cohort: cohort({ teamKey: "dune" }, 24),
    roles: [{ teamKey: "dune", role: "top", handle: "fixture-stale", games: 24 }] }));
  expect((await top()).getByText("No head-to-head games in this sample.")).toBeDefined();
  expect(screen.queryByText("fixture-stale")).toBeNull();
});

test("distinguishes an empty selection, a report failure and a successful retry with no games", async () => {
  let fail = true;
  const fetcher = stub(active, (url) => url.pathname === "/api/v1/rosters" && fail ? json({}, 503) : undefined);
  const state = mount(null);
  expect(screen.getByRole("heading", { name: "No series selected" })).toBeDefined();
  expect(screen.getByRole("link", { name: "Open Draft Room" }).getAttribute("href")).toBe("#/draft");
  expect(fetcher).not.toHaveBeenCalled();
  state.setStatus("error");
  flush();
  expect(screen.getByRole("alert").textContent).toContain("Could not load saved series");
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.refresh).toHaveBeenCalledOnce();
  state.setSeries(preferred);
  flush();
  expect(await screen.findByText("Could not load player brief")).toBeDefined();
  expect(screen.queryByRole("article")).toBeNull();
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No games for Birch in Synthetic Championship.")).toBeDefined();
  expect((await top()).getByText("No recorded picks for Cedar in this role.")).toBeDefined();
});
