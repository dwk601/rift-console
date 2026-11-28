import { render, type JSX } from "@solidjs/web";
import { createAgent } from "@ui-sdk/solid/agent";
import { screen, waitFor, within } from "@testing-library/dom";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "../src/App";
import { reloadDocument } from "../src/api";
import { EmptyState, ErrorState, LoadingState } from "../src/components/RequestStates";
import type { H2HReport, H2HTeam } from "../src/features/compare/contracts";
import type { DraftBoard, SeriesSummary } from "../src/features/draft/contracts";
import type { Catalog, Filters, LeagueReport, MacroReport, RosterReport } from "../src/features/reports/contracts";

vi.mock(import("../src/api"), async (original) => ({ ...await original(), reloadDocument: vi.fn() }));

let allowLogout = false;
const agent = createAgent({ allow: (step) => !step.confirm || allowLogout });
let cleanup: (() => void) | undefined;

function mount(component: () => JSX.Element) {
  const root = document.createElement("div");
  document.body.append(root);
  const dispose = render(component, root);
  cleanup = () => { dispose(); root.remove(); };
}

const catalog: Catalog = {
  teams: [{ key: "cedar", name: "Cedar", hasLck: true }, { key: "sample nine", name: "Sample Nine", hasLck: false }],
  stages: [{ key: "Synthetic/Cup", name: "Practice Cup", domestic: false, season: 2026, lastGameAt: "2026-01-01T00:00:00Z" }],
  patches: ["16.4"],
  champions: [{ id: 901, name: "Placeholder One" }, { id: 902, name: "Placeholder Two" }],
};

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}

function stubReports(override?: (url: URL, init: RequestInit) => Response | Promise<Response> | undefined) {
  const fetch = vi.fn(async (path: string, init: RequestInit) => {
    const url = new URL(path, location.origin);
    const supplied = override?.(url, init);
    if (supplied) return supplied;
    const filters = Object.fromEntries(url.searchParams) as Filters;
    const cohort = { filters, games: 4 };
    if (url.pathname === "/api/v1/session") return json({}, 404);
    if (url.pathname === "/api/v1/catalog") return json(catalog);
    if (url.pathname === "/api/v1/draft/series") return json({ series: [] });
    if (/^\/api\/v1\/draft\/series\/\d+\/plans$/.test(url.pathname)) return json({ plans: [], gameRevisionsAvailable: true });
    if (url.pathname === "/assets/champions/champion.json") return json({ data: {} });
    if (url.pathname === "/api/v1/rosters") return json({ cohort, roles: [], players: [] } satisfies RosterReport);
    if (url.pathname === "/api/v1/macro") {
      return json({ cohort, gridCoverage: { measuredGames: 0, cohortGames: 4 }, oeCoverage: { measuredGames: 3, cohortGames: 4 },
        snapshots: [{ minute: 10, goldDiff: { value: filters.side ? null : 72, n: filters.side ? 0 : 2 },
          xpDiff: { value: null, n: 0 }, csDiff: { value: 0, n: 1 } }], kills: [], objectives: [],
        structures: { coverage: { measuredGames: 0, cohortGames: 4 }, events: [], control: [] } } satisfies MacroReport);
    }
    if (url.pathname === "/api/v1/league") {
      return json({ cohort, draft: { rolePicks: [901, 902].map((championId) => ({
        role: "top", championId, picks: { n: 2, N: 4 }, wins: { n: 0, N: 2 },
      })), bans: [] },
      series: [
        { matchId: "test-match", teamKey: "cedar", opponentKey: "sample nine", bestOf: 3, gamesWon: 2, gamesLost: 0 },
        { matchId: "test-match", teamKey: "sample nine", opponentKey: "cedar", bestOf: 3, gamesWon: 0, gamesLost: 2 },
      ], seriesRecords: [] } satisfies LeagueReport);
    }
    throw new Error(`Unexpected synthetic request: ${url.pathname}`);
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function reportQueries(fetch: ReturnType<typeof stubReports>, endpoint: string) {
  return fetch.mock.calls.map(([path]) => new URL(path, location.origin))
    .filter((url) => url.pathname === `/api/v1/${endpoint}`).map((url) => Object.fromEntries(url.searchParams));
}

async function openPalette(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("button", { name: "Search" }));
  return within(await screen.findByRole("dialog", { name: "Command palette" }));
}

async function runCommand(user: ReturnType<typeof userEvent.setup>, label: string) {
  const palette = await openPalette(user);
  await user.click(palette.getByRole("option", { name: label }));
}

async function answer(question: string) {
  const region = within(await screen.findByRole("region", { name: "Report evidence" }));
  expect(region.getByRole("heading", { name: question })).toBeDefined();
  return region.getByRole("status");
}

afterEach(() => {
  cleanup?.();
  cleanup = undefined;
  allowLogout = false;
  vi.mocked(reloadDocument).mockReset();
  localStorage.clear();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  history.replaceState(null, "", "/");
});

test("does not show logout or errors when the loopback session endpoint returns 404", async () => {
  const fetch = stubReports();
  history.replaceState(null, "", "/#/features");
  mount(() => <App demoFeatures />);
  await screen.findByRole("heading", { name: "Feature Map" });
  expect(fetch).toHaveBeenCalledExactlyOnceWith("/api/v1/session", expect.objectContaining({ method: "GET", cache: "no-store" }));
  expect(screen.queryByRole("button", { name: "Log out" })).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(reloadDocument).not.toHaveBeenCalled();
});

test("only enables logout after a valid hosted session response", async () => {
  stubReports((url) => url.pathname === "/api/v1/session" ? json({ hosted: true, csrf: 42 }) : undefined);
  history.replaceState(null, "", "/#/features");
  mount(() => <App demoFeatures />);
  expect((await screen.findByRole("alert")).textContent).toContain("Could not check your session");
  expect(screen.queryByRole("button", { name: "Log out" })).toBeNull();
  expect(reloadDocument).not.toHaveBeenCalled();
});

test("hosted logout keeps keyboard focus while pending, reports failure and only reloads after JSON 200", async () => {
  let startSession!: (response: Response) => void;
  let finishLogout!: (response: Response) => void;
  const fetch = stubReports((url) => {
    if (url.pathname === "/api/v1/session") return new Promise((resolve) => { startSession = resolve; });
    if (url.pathname === "/auth/logout") return new Promise((resolve) => { finishLogout = resolve; });
  });
  history.replaceState(null, "", "/?outer=a%2Bb#/features?value=%2f+%20");
  const url = location.href;
  mount(() => <App demoFeatures />);
  expect(screen.queryByRole("button", { name: "Log out" })).toBeNull();
  startSession(json({ hosted: true, csrf: "fixture +&=" }));
  const button = await screen.findByRole("button", { name: "Log out" });
  expect(button.closest("header")).toBe(screen.getByRole("button", { name: "Search" }).closest("header"));
  const controls = agent.snapshot().filter((entry) => !entry.offPage && entry.component !== "more");
  expect(controls.every((entry) => !!entry.label)).toBe(true);
  expect(controls.some((entry) => entry.label === "Log out")).toBe(true);
  const action = { steps: [{ ref: "Log out", action: "press" }] };
  expect((await agent.act(action)).ok).toBe(false);
  const posts = () => fetch.mock.calls.filter(([path]) => path === "/auth/logout");
  expect(posts()).toEqual([]);

  const user = userEvent.setup();
  screen.getByRole("button", { name: "Search" }).focus();
  await user.tab();
  expect(document.activeElement).toBe(button);
  await user.keyboard("{Enter}");
  expect((await screen.findByRole("status")).textContent).toBe("Logging out…");
  expect(document.activeElement).toBe(button);
  await user.keyboard(" ");
  expect(posts()).toHaveLength(1);
  expect(posts()[0][1]).toMatchObject({ method: "POST", mode: "same-origin", credentials: "same-origin",
    redirect: "error", headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" } });
  expect(String(posts()[0][1].body)).toBe("csrf=fixture+%2B%26%3D");

  finishLogout(new Response("<html>not JSON</html>", { headers: { "Content-Type": "text/html" } }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toBe("Could not log out. Try again.");
  expect(button.getAttribute("aria-describedby")).toBe(alert.id);
  expect(document.activeElement).toBe(button);
  expect(reloadDocument).not.toHaveBeenCalled();

  allowLogout = true;
  const retry = agent.act(action);
  await waitFor(() => expect(posts()).toHaveLength(2));
  finishLogout(json({ ok: true }));
  expect((await retry).ok).toBe(true);
  expect(reloadDocument).toHaveBeenCalledExactlyOnceWith();
  expect(location.href).toBe(url);
});

test("an unauthorized session probe hands even a data-free route back to the server", async () => {
  const fetch = stubReports((url) => url.pathname === "/api/v1/session" ? json({}, 401) : undefined);
  history.replaceState(null, "", "/#/features?tour=6");
  mount(() => <App demoFeatures />);
  await screen.findByRole("heading", { name: "Your session has ended" });
  expect(reloadDocument).toHaveBeenCalledExactlyOnceWith();
  expect(location.hash).toBe("#/features?tour=6");
  expect(fetch).toHaveBeenCalledOnce();
});

test("session loss reloads the exact URL only once even when unauthorized persists after remount", async () => {
  const fetch = stubReports((url) => {
    if (url.pathname === "/api/v1/session") return json({ hosted: true, csrf: "fixture" });
    if (url.pathname === "/api/v1/league" || url.pathname === "/api/v1/catalog") return json({}, 401);
  });
  history.replaceState({ unrelated: "keep" }, "", "/?outer=1&outer=%2f#/league?stage=Synthetic%2fCup&extra=+%20");
  const url = location.href;
  mount(() => <App />);
  await screen.findByRole("heading", { name: "Your session has ended" });
  expect(reloadDocument).toHaveBeenCalledExactlyOnceWith();
  expect(location.href).toBe(url);
  expect(history.state.unrelated).toBe("keep");
  expect(fetch.mock.calls.every(([, init]) => !init.method || init.method === "GET")).toBe(true);

  cleanup?.();
  mount(() => <App />);
  const recovery = await screen.findByRole("heading", { name: "Your session has ended" });
  expect(document.activeElement).toBe(recovery);
  expect(reloadDocument).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("banner")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Reload page" }));
  expect(reloadDocument).toHaveBeenCalledTimes(2);
  expect(location.href).toBe(url);
});

test("defaults to Draft Room and updates navigation, heading and focus on hash navigation", async () => {
  stubReports();
  mount(() => <App />);
  const user = userEvent.setup();
  expect(await screen.findByRole("heading", { name: "Draft Room", level: 1 })).toBeDefined();
  const [desktop, mobile] = screen.getAllByRole("navigation", { name: "Screens" });
  expect(within(desktop).getByRole("link", { name: "Draft Room", current: "page" })).toBeDefined();
  expect(within(mobile).getByRole("link", { name: "Draft", current: "page" })).toBeDefined();

  const initialHash = location.hash;
  await user.tab();
  expect(document.activeElement).toBe(screen.getByRole("link", { name: "Skip to content" }));
  await user.keyboard("{Enter}");
  expect(document.activeElement).toBe(screen.getByRole("main"));
  expect(location.hash).toBe(initialHash);

  await user.click(within(mobile).getByRole("link", { name: "Scouting" }));
  expect(await screen.findByRole("heading", { name: "Scouting", level: 1 })).toBeDefined();
  await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("main")));
  expect(location.hash).toBe("#/scouting");
  expect(document.title).toBe("Scouting · Rift Console");
  expect(await screen.findByRole("table", { name: "Mean game snapshots" })).toBeDefined();
  for (const nav of [desktop, mobile]) {
    expect(within(nav).getAllByRole("link", { current: "page" }).map((item) => item.getAttribute("href")))
      .toEqual(["#/scouting"]);
  }
  history.back();
  expect(await screen.findByRole("heading", { name: "Draft Room", level: 1 })).toBeDefined();
});

test("opens a direct route and reports unknown routes without marking a tab selected", async () => {
  stubReports();
  history.replaceState(null, "", "/#/plans?tab=pools");
  mount(() => <App />);
  expect(await screen.findByRole("heading", { name: "Plans & Pools", level: 1 })).toBeDefined();
  location.hash = "#/not-a-screen";
  expect(await screen.findByRole("heading", { name: "Page not found", level: 1 })).toBeDefined();
  expect(screen.queryByRole("link", { current: "page" })).toBeNull();
});

test("the platform shortcut opens the palette, and keyboard dismissal and navigation place focus correctly", async () => {
  stubReports();
  mount(() => <App />);
  const user = userEvent.setup();
  const trigger = screen.getByRole("button", { name: "Search" });
  const modifier = trigger.getAttribute("aria-keyshortcuts")?.startsWith("Meta") ? "Meta" : "Control";
  await user.keyboard(`{${modifier}>}k{/${modifier}}`);
  const search = await screen.findByRole("combobox", { name: "Search commands" });
  await waitFor(() => expect(document.activeElement).toBe(search));
  await user.keyboard("{Escape}");
  await waitFor(() => expect(document.activeElement).toBe(trigger));
  expect(screen.queryByRole("dialog")).toBeNull();

  await openPalette(user);
  await user.type(screen.getByRole("combobox"), "league overview");
  await user.keyboard("{ArrowDown}{Enter}");
  expect(await screen.findByRole("table", { name: "Top champion picks" })).toBeDefined();
  expect(document.title).toBe("League Overview · Rift Console");
  expect(location.hash).toBe("#/league");
  await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("main")));
});

test("catalog search retries and selects actual hash destinations, including a different team within Scouting", async () => {
  let complete!: (response: Response) => void;
  let first = true;
  const fetch = stubReports((url) => {
    if (url.pathname === "/api/v1/catalog" && first) {
      first = false;
      return new Promise((resolve) => { complete = resolve; });
    }
  });
  mount(() => <App />);
  const user = userEvent.setup();
  const palette = await openPalette(user);
  const search = palette.getByRole("combobox");
  await user.type(search, "Sample Nine");
  expect(palette.getByRole("status", { name: "" }).textContent).toContain("Loading teams");
  complete(json({}, 503));
  expect((await palette.findByRole("alert")).textContent).toContain("Screen and question commands are still available");
  await user.click(palette.getByRole("button", { name: "Retry catalog search" }));
  await user.click(await palette.findByRole("option", { name: "Scout Sample Nine" }));
  expect(location.hash).toBe("#/scouting?teamKey=sample+nine");
  expect(await screen.findByRole("table", { name: "Mean game snapshots" })).toBeDefined();
  expect(reportQueries(fetch, "macro")).toContainEqual({ competition: "international", teamKey: "sample nine", last10: "true" });

  const reopened = await openPalette(user);
  await user.type(reopened.getByRole("combobox"), "Unknown entry");
  expect(await reopened.findByText(/No matching screens/)).toBeDefined();
  await user.clear(reopened.getByRole("combobox"));
  await user.type(reopened.getByRole("combobox"), "Cedar");
  await user.click(await reopened.findByRole("option", { name: "Scout Cedar" }));
  await waitFor(() => expect(reportQueries(fetch, "macro")).toContainEqual({ competition: "domestic", teamKey: "cedar", last10: "true" }));

  const stageSearch = await openPalette(user);
  await user.type(stageSearch.getByRole("combobox"), "practice cup");
  await user.click(await stageSearch.findByRole("option", { name: "View Practice Cup (2026)" }));
  expect(location.hash).toBe("#/league?stage=Synthetic%2FCup");
  await waitFor(() => expect(reportQueries(fetch, "league")).toContainEqual({ competition: "international", stage: "Synthetic/Cup", season: "2026" }));

  const patchSearch = await openPalette(user);
  await user.type(patchSearch.getByRole("combobox"), "16.4");
  await user.click(await patchSearch.findByRole("option", { name: "View patch 16.4" }));
  expect(location.hash).toBe("#/league?patch=16.4");
  await waitFor(() => expect(reportQueries(fetch, "league").at(-1)).toEqual({ competition: "domestic", patch: "16.4" }));
});

test("the named agent palette answers from the current Scouting response and never substitutes zero for missing gold", async () => {
  const fetch = stubReports();
  history.replaceState(null, "", "/#/scouting?teamKey=cedar");
  mount(() => <App />);
  expect(await screen.findByRole("table", { name: "Mean game snapshots" })).toBeDefined();
  expect(await agent.act({ steps: [{ ref: "Search", action: "press" }] })).toMatchObject({ ok: true });
  const components = agent.snapshot().filter((entry) => !entry.offPage && entry.component !== "more");
  expect(components.every((entry) => Boolean(entry.label))).toBe(true);
  expect(components.map((entry) => entry.label)).toEqual(expect.arrayContaining(["Command palette", "Search commands"]));
  const choices = await agent.query({ within: "Search commands", text: "average gold" });
  if (!Array.isArray(choices)) throw new Error(choices.error);
  const item = choices.flatMap((entry) => entry.items ?? []).find((entry) => entry.label.includes("average gold"));
  expect(item).toBeDefined();
  expect(await agent.act({ steps: [{ ref: "Search commands", action: "run", args: [item!.value] }] })).toMatchObject({ ok: true });
  const question = "What was the average gold difference at 10 minutes?";
  expect((await answer(question)).textContent).toBe("Cedar averaged +72 gold versus its opponents at 10 minutes (n = 2).");
  expect(screen.getByText(/Oracle’s Elixir snapshots \(3 of 4 games measured\)/)).toBeDefined();
  expect(screen.getByText("Oracle’s Elixir · Gold at 10 minutes: 2 of 4 cohort games measured.")).toBeDefined();
  expect(reportQueries(fetch, "macro")).toHaveLength(1);

  const side = await agent.query({ within: "Side", text: "Blue" });
  if (!Array.isArray(side)) throw new Error(side.error);
  const blue = side.flatMap((entry) => entry.items ?? []).find((entry) => entry.label === "Blue");
  expect(await agent.act({ steps: [{ ref: "Side", action: "setValue", args: [blue?.value ?? "Blue"] }] })).toMatchObject({ ok: true });
  await screen.findByText("The 10-minute gold difference was not measured for this cohort.");
  expect(screen.getByText("Oracle’s Elixir · Gold at 10 minutes: 0 of 4 cohort games measured.")).toBeDefined();
  const user = userEvent.setup();
  await runCommand(user, "How many games have map event data?");
  expect((await answer("How many games have map event data?")).textContent).toContain("0 of 4 games have usable event coverage.");
  expect(screen.getByText("Source: Scouting · GRID event coverage")).toBeDefined();
  await user.click(screen.getByRole("button", { name: "Dismiss report question" }));
  expect(screen.queryByRole("region", { name: "Report evidence" })).toBeNull();
  expect(location.hash).toBe("#/scouting?teamKey=cedar");
  expect(reportQueries(fetch, "macro")).toHaveLength(2);
});

test("League questions count distinct complete series and expose tied pick counts and denominators", async () => {
  stubReports();
  mount(() => <App />);
  const user = userEvent.setup();
  await runCommand(user, "How many complete series are in this cohort?");
  expect((await answer("How many complete series are in this cohort?")).textContent).toContain("1 complete series in the 4-game cohort");
  expect(screen.getByText("Source: League Overview · Complete series results")).toBeDefined();
  await runCommand(user, "Which champions were picked most in top lane?");
  expect((await answer("Which champions were picked most in top lane?")).textContent).toBe(
    "Tied for most picked: Placeholder One (2 of 4 recorded top picks, 50%); Placeholder Two (2 of 4 recorded top picks, 50%).");
  expect(screen.getByText("Source: League Overview · Leaguepedia draft frequencies · Current cohort only")).toBeDefined();
});

test("a pending or failed report has no answer, and retry can show an empty evidence cohort", async () => {
  let release!: (response: Response) => void;
  let first = true;
  stubReports((url) => {
    if (url.pathname !== "/api/v1/league") return;
    if (first) {
      first = false;
      return new Promise((resolve) => { release = resolve; });
    }
    return json({ cohort: { filters: { competition: "domestic" }, games: 0 },
      draft: { rolePicks: [], bans: [] }, series: [], seriesRecords: [] } satisfies LeagueReport);
  });
  history.replaceState(null, "", "/#/league?question=complete-series");
  mount(() => <App />);
  expect(await screen.findByText("Loading league report…")).toBeDefined();
  expect(screen.queryByRole("region", { name: "Report evidence" })).toBeNull();
  release(json({}, 503));
  expect((await screen.findByRole("alert")).textContent).toContain("Unable to load league report");
  expect(screen.queryByRole("region", { name: "Report evidence" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect((await answer("How many complete series are in this cohort?")).textContent).toBe("No games match the selected filters.");
});

test("keyboard users can collapse and reopen the series rail", async () => {
  stubReports();
  mount(() => <App />);
  const user = userEvent.setup();
  const trigger = await screen.findByRole("button", { name: "Series sidebar", expanded: true });
  expect(await screen.findByText("No series selected.")).toBeDefined();
  trigger.focus();
  await user.keyboard(" ");
  expect(trigger.getAttribute("aria-expanded")).toBe("false");
  expect(document.activeElement).toBe(trigger);
  await user.keyboard("{Enter}");
  expect(trigger.getAttribute("aria-expanded")).toBe("true");
  const components = agent.snapshot().filter((entry) => !entry.offPage && entry.component !== "more");
  expect(components.every((entry) => Boolean(entry.label))).toBe(true);
  expect(components.map((entry) => entry.label)).toContain("Series sidebar");
  expect(await agent.act({ steps: [{ ref: "Series sidebar", action: "setOpen", args: [false] }] }))
    .toMatchObject({ ok: true });
  expect(trigger.getAttribute("aria-expanded")).toBe("false");
});

const recent: SeriesSummary = { seriesId: 64, format: 3, teams: ["cedar", "sample nine"], revision: 0 };
const finished: SeriesSummary = { ...recent, seriesId: 65, revision: 42 };
const preferredBrief: SeriesSummary = { ...recent, seriesId: 61, teams: ["fixture-gen", "fixture-t1"] };
const decoy: SeriesSummary = { ...recent, seriesId: 66, teams: ["fixture-gen", "fixture-other-t1"] };

function draftBoard(series: SeriesSummary, complete = false): DraftBoard {
  return { ...series, score: complete ? [2, 0] : [0, 0], games: [], nextTurn: null,
    legalChampionIds: [], ineligible: [], canSkipBan: false, canUndo: false, canStartGame: !complete,
    canFinishGame: false, ...(complete ? { winnerTeamKey: series.teams[0] } : {}) };
}

const seriesPath = "/api/v1/draft/series";
const planHeading = (id: number) => screen.findByRole("heading", { name: `Game plans for series #${id}` });
const matchupHeading = (name: string) => within(screen.getByRole("main")).findByRole("heading", { name });

async function selectedSeries(id: number, format = 3) {
  const rail = within(await screen.findByRole("complementary", { name: "Series" }));
  return rail.findByText(`Bo${format} · #${id}`);
}

function boardRequests(fetch: ReturnType<typeof stubReports>) {
  return fetch.mock.calls.map(([path]) => path).filter((path) => /^\/api\/v1\/draft\/series\/\d+$/.test(path));
}

async function choose(label: string, name: string) {
  const choices = await agent.query({ text: name, within: label });
  if (!Array.isArray(choices)) throw new Error(choices.error);
  const item = choices.flatMap((entry) => entry.items ?? []).find((entry) => entry.label === name);
  expect(item).toBeDefined();
  expect(await agent.act({ steps: [{ ref: label, action: "setValue", args: [item!.value] }] })).toMatchObject({ ok: true });
}

test("uses the latest verified unfinished series, prefers the catalog-key matchup on Brief, and keeps an explicit selection across routes and reload", async () => {
  const fetch = stubReports((url) => {
    if (url.pathname === "/api/v1/draft/series") return json({ series: [preferredBrief, recent, decoy, finished] });
    if (url.pathname === `/api/v1/draft/series/${decoy.seriesId}`) return json({}, 404);
    if (url.pathname === `/api/v1/draft/series/${finished.seriesId}`) return json(draftBoard(finished, true));
    if (url.pathname === `${seriesPath}/${recent.seriesId}`) return json(draftBoard(recent));
    if (url.pathname === `${seriesPath}/${preferredBrief.seriesId}`) return json(draftBoard(preferredBrief));
    if (url.pathname === "/api/v1/catalog") return json({ ...catalog, teams: [...catalog.teams!,
      { key: "fixture-t1", name: "T1", hasLck: true }, { key: "fixture-gen", name: "Gen.G", hasLck: true },
      { key: "fixture-other-t1", name: "T1", hasLck: false },
    ] });
  });
  history.replaceState(null, "", "/#/plans?seriesId=65");
  mount(() => <App />);
  await planHeading(65);
  await screen.findByRole("heading", { name: "Game 3" });
  expect(boardRequests(fetch)).toEqual([`${seriesPath}/65`]);
  location.hash = "#/draft?seriesId=65";
  await selectedSeries(64);
  await screen.findByRole("heading", { name: "Start Game 1" });
  expect(boardRequests(fetch)).toEqual([65, 66, 65, 64, 64].map((id) => `${seriesPath}/${id}`));

  location.hash = "#/brief";
  await matchupHeading("T1 vs Gen.G");
  await screen.findByRole("article", { name: "Top brief" });
  expect(boardRequests(fetch).at(-1)).toBe(`${seriesPath}/61`);

  expect(await agent.act({ steps: [{ ref: "Choose working series", action: "press" }] })).toMatchObject({ ok: true });
  await screen.findByRole("dialog", { name: "Series picker" });
  expect(await agent.act({ steps: [{ ref: "Use Cedar vs Sample Nine · Bo3 · #64", action: "press" }] })).toMatchObject({ ok: true });
  await matchupHeading("Cedar vs Sample Nine");
  await waitFor(() => expect(reportQueries(fetch, "rosters")).toContainEqual({ teamKey: "sample nine" }));
  location.hash = "#/plans?seriesId=65";
  await planHeading(64);
  location.hash = "#/draft";
  await selectedSeries(64);
  await screen.findByRole("heading", { name: "Start Game 1" });
  cleanup?.();
  history.replaceState(null, "", "/#/brief");
  mount(() => <App />);
  await matchupHeading("Cedar vs Sample Nine");
  await screen.findByRole("article", { name: "Top brief" });
  expect(boardRequests(fetch).at(-1)).toBe(`${seriesPath}/64`);
  expect(fetch.mock.calls.every(([, init]) => !init.method || init.method === "GET")).toBe(true);
});

test("ignores a missing saved choice and lets the picker win over a late fallback response", async () => {
  let release!: (value: Response) => void;
  const fetch = stubReports((url) => {
    if (url.pathname === "/api/v1/draft/series") return json({ series: [finished, recent] });
    if (url.pathname.endsWith(`/series/${finished.seriesId}`)) return new Promise((resolve) => { release = resolve; });
    if (url.pathname.endsWith(`/series/${recent.seriesId}`)) return json(draftBoard(recent));
  });
  localStorage.setItem("rift-console.series.v1", "87");
  mount(() => <App />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Choose working series" }));
  await waitFor(() => expect(release).toBeTypeOf("function"));
  await user.click(await screen.findByRole("button", { name: /Use Cedar vs Sample Nine.*#64/ }));
  await selectedSeries(64);
  await screen.findByRole("heading", { name: "Start Game 1" });
  const pending = fetch.mock.calls.find(([path]) => path === `${seriesPath}/65`)?.[1].signal;
  expect(pending?.aborted).toBe(true);
  release(json(draftBoard(finished, true)));
  location.hash = "#/plans?seriesId=65";
  await planHeading(64);
  expect(boardRequests(fetch)).not.toContain(`${seriesPath}/87`);
});

test("lets Draft set up a series when all saves are complete and transfers the created series to Plans", async () => {
  const created: SeriesSummary = { ...recent, seriesId: 71 };
  const newBoard = { ...draftBoard(created), revision: 1, canStartGame: false,
    games: [{ number: 1, blueTeamKey: "cedar", redTeamKey: "sample nine", actions: [] }] } satisfies DraftBoard;
  const fetch = stubReports((url, init) => {
    if (url.pathname === seriesPath) return init.method === "POST" ? json(draftBoard(created)) : json({ series: [finished] });
    if (url.pathname === `${seriesPath}/65`) return json(draftBoard(finished, true));
    if (url.pathname === `${seriesPath}/71` || url.pathname === `${seriesPath}/71/commands`) return json(newBoard);
  });
  mount(() => <App />);
  expect(await screen.findByText("No series selected.")).toBeDefined();
  expect(screen.getByRole("button", { name: "Choose working series" })).toBeDefined();
  await userEvent.click(screen.getByRole("button", { name: "Set up series" }));
  await screen.findByText("Your team");
  await choose("Your team", "Cedar");
  await choose("Opponent", "Sample Nine");
  await userEvent.click(screen.getByRole("button", { name: "Create series" }));
  await selectedSeries(71);
  await screen.findByRole("region", { name: "20-turn draft timeline" });
  location.hash = "#/plans";
  await planHeading(71);
  expect(fetch.mock.calls.filter(([, init]) => init.method === "POST").map(([path, init]) => [path, JSON.parse(String(init.body))])).toEqual([
    [seriesPath, { format: 3, teams: ["cedar", "sample nine"] }],
    [`${seriesPath}/71/commands`, { kind: "start_game", revision: 0, teamKey: "cedar" }],
  ]);
});

test("a draft mutation that returns 401 is never replayed, including after a remount", async () => {
  const fetch = stubReports((url, init) => {
    if (url.pathname === "/api/v1/session") return json({ hosted: true, csrf: "fixture" });
    if (url.pathname === seriesPath && init.method === "POST") return json({}, 401);
  });
  history.replaceState(null, "", "/?outer=keep#/draft?query=%2F+%20");
  const url = location.href;
  mount(() => <App />);
  await userEvent.click(await screen.findByRole("button", { name: "Set up series" }));
  await screen.findByText("Your team");
  await choose("Your team", "Cedar");
  await choose("Opponent", "Sample Nine");
  await userEvent.click(screen.getByRole("button", { name: "Create series" }));
  await screen.findByRole("heading", { name: "Your session has ended" });
  expect(reloadDocument).toHaveBeenCalledExactlyOnceWith();
  expect(location.href).toBe(url);

  cleanup?.();
  mount(() => <App />);
  await screen.findByRole("button", { name: "Set up series" });
  expect(fetch.mock.calls.filter(([, init]) => init.method === "POST").map(([path]) => path)).toEqual([seriesPath]);
});

test("shows the demo tour only when enabled and takes visitors to working screens without loading sample data", async () => {
  const fetch = stubReports();
  history.replaceState(null, "", "/#/features/");
  mount(() => <App demoFeatures={false} />);
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeDefined();
  expect(screen.queryByRole("link", { name: /feature/i })).toBeNull();
  expect((await openPalette(userEvent.setup())).queryByRole("option", { name: "Open Feature Map" })).toBeNull();
  cleanup?.();
  mount(() => <App demoFeatures />);
  expect(await screen.findByRole("heading", { name: "Feature Map" })).toBeDefined();
  expect(screen.getByRole("link", { name: "Feature Map", current: "page" })).toBeDefined();
  const tour = within(screen.getByRole("main"));
  expect(tour.getAllByRole("link").map((link) => link.getAttribute("href")))
    .toEqual(["#/draft", "#/brief", "#/scouting", "#/compare", "#/plans", "#/league"]);
  expect(fetch.mock.calls.map(([path]) => path)).toEqual(["/api/v1/session", "/api/v1/session"]);
  await userEvent.click(tour.getByRole("link", { name: "Head to Head" }));
  await screen.findByRole("heading", { name: "Not enough LCK teams to compare" });
  await runCommand(userEvent.setup(), "Open Feature Map");
  await screen.findByRole("heading", { name: "Feature Map" });
});

test("enables the demo tour from the build flag when the app is mounted without a prop", async () => {
  vi.stubEnv("VITE_DEMO_FEATURES", "true");
  stubReports();
  history.replaceState(null, "", "/#/features/");
  mount(() => <App />);
  expect(await screen.findByRole("heading", { name: "Feature Map" })).toBeDefined();
  expect(screen.getByRole("link", { name: "Feature Map", current: "page" })).toBeDefined();
});

test("credits Riot Games and CommunityDragon art in the app footer", async () => {
  stubReports();
  mount(() => <App />);
  const footer = within(await screen.findByRole("contentinfo"));
  expect(footer.getByText("Art and game data: Riot Games Data Dragon and lolesports images; CommunityDragon, an unofficial fan project that mirrors Riot game files. Team and league logos belong to their owners. Not endorsed by Riot Games. League of Legends and Riot Games are trademarks or registered trademarks of Riot Games, Inc.")).toBeDefined();
});

function comparison(filters: Filters): H2HReport {
  const { teamKey, opponentKey, ...window } = filters;
  const unmeasured = { n: 0, N: 0 };
  const coverage = { measuredGames: 0, cohortGames: 1 };
  const team = (key?: string): H2HTeam => ({
    cohort: { filters: { ...window, teamKey: key }, games: 1 }, rolePicks: [],
    bansByTeam: { coverage, bans: [] }, bansAgainstTeam: { coverage, bans: [] },
    scouting: { coverage, snapshots: [], firsts: { blood: unmeasured, tower: unmeasured, dragon: unmeasured, herald: unmeasured, baron: unmeasured } },
    events: { coverage, status: window.season === 2026 ? "outside_grid_coverage" : "no_clean_grid_games" },
  });
  return { team: team(teamKey), opponent: team(opponentKey), sharedComfort: [],
    sources: { picks: "Leaguepedia", bans: "Leaguepedia", scouting: "Oracle’s Elixir", events: "Event coverage" } };
}

test("uses the current Compare and Scouting deep links without touching series state", async () => {
  const fetch = stubReports((url) => {
    if (url.pathname === "/api/v1/catalog") return json({ ...catalog, teams: [...catalog.teams!, { key: "elm", name: "Elm", hasLck: true }] });
    if (url.pathname === "/api/v1/h2h") return json(comparison({ ...Object.fromEntries(url.searchParams),
      season: Number(url.searchParams.get("season")), last10: url.searchParams.has("last10") }));
  });
  const compare = "#/compare?teamKey=cedar&opponentKey=elm";
  history.replaceState(null, "", `/${compare}&season=2026&last10=true`);
  mount(() => <App />);
  const first = within(await screen.findByRole("region", { name: "Comparison samples" }));
  expect(first.getByText("Last 10 (2026) · All opponents · Both game sides")).toBeDefined();
  location.hash = `${compare}&season=2025`;
  expect(await screen.findByText("LCK 2025 · All opponents · Both game sides")).toBeDefined();
  expect(reportQueries(fetch, "h2h")).toEqual([
    { competition: "domestic", teamKey: "cedar", opponentKey: "elm", season: "2026", last10: "true" },
    { competition: "domestic", teamKey: "cedar", opponentKey: "elm", season: "2025" },
  ]);
  location.hash = "#/scouting?teamKey=elm";
  await screen.findByRole("region", { name: "Scouting identity for Elm" });
  expect(reportQueries(fetch, "macro")).toEqual([{ competition: "domestic", teamKey: "elm", last10: "true" }]);
  expect(fetch.mock.calls.some(([path]) => path.startsWith(seriesPath))).toBe(false);
});

test("Brief TV mode keeps the report visible, disables shell controls and resets when leaving", async () => {
  stubReports((url) => {
    if (url.pathname === seriesPath) return json({ series: [recent] });
    if (url.pathname === `${seriesPath}/64`) return json(draftBoard(recent));
  });
  history.replaceState(null, "", "/#/brief");
  mount(() => <App />);
  await matchupHeading("Cedar vs Sample Nine");
  await screen.findByRole("article", { name: "Top brief" });
  const user = userEvent.setup();
  const shortcut = screen.getByRole("button", { name: "Search" }).getAttribute("aria-keyshortcuts");
  const tv = screen.getByRole("button", { name: "TV mode", pressed: false });
  tv.focus();
  await user.keyboard(" ");
  expect(screen.getByRole("button", { name: "TV mode", pressed: true })).toBe(tv);
  expect(screen.queryByRole("navigation", { name: "Screens" })).toBeNull();
  expect(screen.queryByRole("complementary", { name: "Series" })).toBeNull();
  expect(screen.getByRole("article", { name: "Top brief" })).toBeDefined();
  const modifier = shortcut?.startsWith("Meta") ? "Meta" : "Control";
  await user.keyboard(`{${modifier}>}k{/${modifier}}`);
  expect(screen.queryByRole("dialog")).toBeNull();
  location.hash = "#/scouting?teamKey=cedar";
  await screen.findByRole("region", { name: "Scouting identity for Cedar" });
  expect(screen.getAllByRole("navigation", { name: "Screens" })).toHaveLength(2);
  location.hash = "#/brief";
  expect(await screen.findByRole("button", { name: "TV mode", pressed: false })).toBeDefined();
  await selectedSeries(64);
});

test("keeps an unexpected render failure on its own screen without exposing the error", async () => {
  stubReports((url) => {
    if (url.pathname === "/api/v1/catalog" && location.hash === "#/compare") return json({ ...catalog, teams: {} });
  });
  history.replaceState(null, "", "/#/compare");
  mount(() => <App />);
  const alert = within(await screen.findByRole("alert"));
  expect(alert.getByRole("heading", { name: "This screen stopped working" })).toBeDefined();
  expect(alert.queryByText(/filter|TypeError/)).toBeNull();
  await userEvent.click(screen.getByRole("link", { name: "Go to Draft Room" }));
  await screen.findByRole("heading", { name: "Start a series" });
  expect(screen.queryByRole("alert")).toBeNull();
});

test("loading announces status and empty state offers its supplied action", () => {
  mount(() => <>
    <LoadingState label="Loading report"><div>Decorative skeleton</div></LoadingState>
    <EmptyState title="No results" description="Change the filter."><a href="#/scouting">View scouting</a></EmptyState>
  </>);
  expect(screen.getByText("Loading report").getAttribute("role")).toBe("status");
  expect(screen.getByText("Decorative skeleton").closest('[aria-hidden="true"]')).not.toBeNull();
  expect(screen.getByRole("heading", { name: "No results" })).toBeDefined();
  expect(screen.getByRole("link", { name: "View scouting" }).getAttribute("href")).toBe("#/scouting");
});

test("the named retry action is available to agents and blocks duplicate presses while pending", async () => {
  let finish!: () => void;
  const onRetry = vi.fn(() => new Promise<void>((resolve) => { finish = resolve; }));
  mount(() => <ErrorState title="Request unavailable" onRetry={onRetry} />);
  expect(screen.getByRole("alert").textContent).toContain("Request unavailable");
  const action = { steps: [{ ref: "Retry", action: "press" }] };
  const components = agent.snapshot().filter((entry) => !entry.offPage && entry.component !== "more");
  expect(components.length).toBeGreaterThan(0);
  expect(components.every((entry) => Boolean(entry.label))).toBe(true);
  expect(components.map((entry) => entry.label)).toContain("Retry");
  const result = agent.act(action);
  try {
    await waitFor(() => expect(onRetry).toHaveBeenCalledOnce());
    const retry = screen.getByRole("button", { name: "Retry" });
    await userEvent.click(retry);
    expect(onRetry).toHaveBeenCalledOnce();
  } finally {
    finish?.();
  }
  expect(await result).toMatchObject({ ok: true });
  await waitFor(() => expect(screen.getByRole("button", { name: "Retry" }).getAttribute("aria-disabled")).toBeNull());
});
