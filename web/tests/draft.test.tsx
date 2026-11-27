import { render } from "@solidjs/web";
import { createSignal } from "solid-js";
import { createAgent } from "@ui-sdk/solid/agent";
import { fireEvent, screen, waitFor, within } from "@testing-library/dom";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import DraftRoom from "../src/features/draft/DraftRoom";
import type { DraftAction, DraftBoard, DraftTurn, LaneMatchup, Recommendation, RecommendationsResult } from "../src/features/draft/contracts";
import type { Catalog, LeagueReport, Role } from "../src/features/reports/contracts";

const agent = createAgent();
const endpoint = "/api/v1/draft/series";
const series = { seriesId: 8, teams: ["cedar", "elm"], format: 5, revision: 0 } as const;
const champions = Array.from({ length: 23 }, (_, i) => ({ id: i + 1, name: `Champion ${String(i + 1).padStart(2, "0")}` }));
const catalog: Catalog = {
  teams: [{ key: "cedar", name: "Cedar", hasLck: true }, { key: "elm", name: "Elm", hasLck: true }],
  champions, patches: [], stages: [{ key: "practice", name: "Practice Cup", season: 2026, domestic: true, lastGameAt: "2026-01-01T00:00:00Z" }],
};
const turnOrder = ["blue", "red", "blue", "red", "blue", "red", "blue", "red", "red", "blue", "blue", "red",
  "red", "blue", "red", "blue", "red", "blue", "blue", "red"] as const;
const turns: DraftTurn[] = turnOrder.map((side, index) => ({ step: index + 1, side,
  teamKey: side === "blue" ? "elm" : "cedar", kind: index < 6 || (index >= 12 && index < 16) ? "ban" : "pick",
  phase: index < 6 ? "ban1" : index < 12 ? "pick1" : index < 16 ? "ban2" : "pick2" }));
const actions: DraftAction[] = turns.map(({ side, kind }, i) => ({ side, kind, championId: i ? i + 1 : 0 }));

function board(revision: number, completed?: number, overrides: Partial<DraftBoard> = {}): DraftBoard {
  return {
    ...series, teams: [...series.teams], revision, score: [0, 0], canStartGame: completed === undefined,
    games: completed === undefined ? [] : [{ number: 1, blueTeamKey: "elm", redTeamKey: "cedar", actions: actions.slice(0, completed) }],
    nextTurn: completed === undefined ? null : turns[completed] ?? null,
    legalChampionIds: completed === undefined || completed === 20 ? [] : champions.map((c) => c.id),
    ineligible: [], canSkipBan: completed !== undefined && turns[completed]?.kind === "ban", canUndo: !!completed,
    canFinishGame: completed === 20, ...overrides,
  };
}

function recommendations(revision: number, role: RecommendationsResult["role"] = "all"): RecommendationsResult {
  return {
    revision, role, action: "pick", teamKey: "elm", opponentKey: "cedar", side: "blue",
    cohort: { filters: { competition: "domestic", side: "blue" }, resolvedStage: "practice", games: 12 },
    matchups: [], phaseSuggestions: { phase: "pick1", side: "blue", picks: [], bans: [] },
    recommendations: (role === "top" ? [10, 8, 9, 11, 12, 13] : [8, 9, 10, 11, 12, 13]).map((id) => ({
      championId: id, championName: champions[id - 1].name, primary: { n: 3, N: 5 }, cohort: { n: 4, N: 12 }, why: "team_all_role_picks",
    })),
  };
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
function mount(handler: (path: URL, init: RequestInit) => Response | Promise<Response> | undefined,
  props: Parameters<typeof DraftRoom>[0] = {}) {
  const requests = vi.fn(async (path: string, init: RequestInit) => {
    const url = new URL(path, location.origin);
    const response = handler(url, init);
    if (response) return response;
    if (url.pathname === "/api/v1/catalog") return json(catalog);
    if (url.pathname === endpoint && !init.body) return json({ series: [series] });
    if (url.pathname === "/assets/champions/champion.json") return json({ data: { Demo: { key: "18", image: { full: "Demo.png" }, tags: ["Mage", "Support"] } } });
    if (url.pathname === "/api/v1/league") return json({ cohort: { filters: {}, games: 0 }, draft: { rolePicks: [], bans: [] }, series: [], seriesRecords: [] });
    if (url.pathname.endsWith("/recommendations")) return json({}, 503);
    if (url.pathname.endsWith("/matchups")) return json({ revision: Number(url.searchParams.get("revision")), cohort: { filters: {}, games: 0 }, matchups: [] });
    throw new Error(`Unexpected test request: ${init.method ?? "GET"} ${url.pathname}`);
  });
  vi.stubGlobal("fetch", requests);
  const root = document.createElement("div");
  document.body.append(root);
  const dispose = render(() => <DraftRoom {...props} />, root);
  cleanup = () => { dispose(); root.remove(); };
  return requests;
}

let cleanup: (() => void) | undefined;
afterEach(() => { cleanup?.(); vi.unstubAllGlobals(); });
const button = (name: string) => screen.getByRole("button", { name });
const click = (name: string) => fireEvent.click(button(name));
const picker = () => within(screen.getByRole("region", { name: "Champion picker" }));
const turn = (step: number) => screen.findByText(new RegExp(`^Step ${step} of 20`));
const select = async (label: string, option: string) => {
  await userEvent.click(await screen.findByRole("combobox", { name: label }));
  await userEvent.click(await screen.findByRole("option", { name: option }));
};
async function resume() {
  await select("Saved series", "Cedar vs Elm · Bo5 · #8");
  click("Resume series");
}

test("creates on the chosen side, locks all twenty turns, records the score and retains fearless history across a side swap", async () => {
  const commands: unknown[] = [];
  const finished = { ...board(21, 20).games[0], winnerTeamKey: "cedar" };
  const upcoming = board(22, undefined, { games: [finished], score: [1, 0] });
  const second = board(23, 0, {
    games: [finished, { number: 2, blueTeamKey: "cedar", redTeamKey: "elm", actions: [] }], score: [1, 0],
    nextTurn: { ...turns[0], teamKey: "cedar" }, legalChampionIds: [2, 21, 22, 23],
    ineligible: [{ championId: 18, reason: "fearless" }],
  });
  const requests = mount((url, init) => {
    if (url.pathname === endpoint && init.body) return json(board(0), 201);
    if (url.pathname !== `${endpoint}/8/commands`) return;
    commands.push(JSON.parse(String(init.body)));
    const count = commands.length;
    return json(count === 22 ? upcoming : count === 23 ? second : board(count, count - 1));
  });
  click("Set up series");
  await select("Your team", "Cedar");
  await select("Opponent", "Elm");
  await select("Series format", "Best of 5");
  await select("Your side in Game 1", "Red side");
  click("Create series");
  await turn(1);
  expect(requests.mock.calls.find(([path, init]) => path === endpoint && init.method === "POST")?.[1].body)
    .toBe('{"format":5,"teams":["cedar","elm"]}');
  const timeline = screen.getByRole("region", { name: "20-turn draft timeline" });
  const slots = within(timeline).getAllByText(/^Step \d+,/);
  expect(slots).toHaveLength(20);
  expect(screen.getByText("Opponent turn")).toBeDefined();
  expect(screen.getByRole("heading", { name: "What should Elm ban?" })).toBeDefined();
  click("Skip ban");
  for (let step = 2; step <= 20; step++) {
    await turn(step);
    expect(slots[step - 1].parentElement?.getAttribute("aria-current")).toBe("step");
    expect(screen.getByRole("heading", { level: 2, name: new RegExp(`${turns[step - 1].side} ${turns[step - 1].kind}`) })).toBeDefined();
    fireEvent.click(picker().getByRole("button", { name: champions[step - 1].name }));
    await waitFor(() => expect(button("Lock in")).toHaveProperty("disabled", false));
    click("Lock in");
  }
  await screen.findByRole("heading", { name: "Draft complete" });
  expect(slots[0].textContent).toBe("Step 1, blue ban: skipped");
  click("Record Cedar as winner");
  await screen.findByRole("heading", { name: "Start Game 2" });
  click("Game 1");
  await screen.findByRole("heading", { name: "Game 1 · Cedar won" });
  click("Game 2");
  await select("Side for Cedar", "Blue side");
  click("Start game");
  await turn(1);
  expect(screen.getByLabelText("Series score: Cedar 1, Elm 0")).toBeDefined();
  expect(screen.getByText("Your turn")).toBeDefined();
  expect(screen.getByRole("heading", { name: "What should we ban?" })).toBeDefined();
  expect(picker().getByRole("button", { name: "Champion 18 — picked in an earlier game (Fearless)" })).toHaveProperty("disabled", true);
  expect(picker().getByRole("button", { name: "Champion 02" })).toHaveProperty("disabled", false);
  expect(within(screen.getByRole("region", { name: "Elm red slots" })).getByText("Champion 18, Game 1")).toBeDefined();
  expect(commands).toEqual([
    { kind: "start_game", teamKey: "elm", revision: 0 },
    ...actions.map((action, i) => ({ kind: "apply", action, revision: i + 1 })),
    { kind: "record_winner", teamKey: "cedar", revision: 21 },
    { kind: "start_game", teamKey: "cedar", revision: 22 },
  ]);
}, 10_000);

test("filters five ranked recommendations by role independently of phase sets and the picker", async () => {
  const picks = (["top", "jungle", "mid", "bot", "support"] as const).map((role, i) => ({
    role, championId: 19 + i, championName: champions[18 + i].name,
    primary: { n: 0, N: 2 }, cohort: { n: 1, N: 12 }, why: "cohort_role_picks" as const,
  }));
  const requests = mount((url) => {
    if (url.pathname === `${endpoint}/8`) return json(board(7, 6, { teams: ["elm", "cedar"] }));
    if (url.pathname.endsWith("/recommendations")) {
      const result = { ...recommendations(7, url.searchParams.get("role") === "top" ? "top" : "all"), opponentKey: "cedar" };
      return json({ ...result, phaseSuggestions: { ...result.phaseSuggestions, picks } });
    }
  });
  await resume();
  const recs = within(await screen.findByRole("region", { name: "Recommendations" }));
  const first = await recs.findByRole("button", { name: "Why Champion 08", expanded: false });
  expect(recs.getByRole("heading", { name: "What should we pick?" })).toBeDefined();
  const ownSlots = within(screen.getByRole("region", { name: "Elm blue slots" }));
  expect(ownSlots.getByText("Top suggestion: Champion 08")).toBeDefined();
  expect(recs.getAllByRole("button", { name: /^Why Champion/ })).toHaveLength(5);
  expect(recs.getByRole("button", { name: "Why Champion 12" })).toBeDefined();
  expect(recs.queryByRole("button", { name: "Why Champion 13" })).toBeNull();
  expect(recs.getByText("Domestic · Practice Cup · 12 games · Blue draft side")).toBeDefined();
  const firstCard = within(first.closest("li")!);
  expect(firstCard.getByText("Elm picked Champion 08 in 3 of 5 games.")).toBeDefined();
  const badge = firstCard.getByRole("button", { name: "Thin: Champion 08 recommendation · Comfort" });
  await userEvent.click(badge);
  expect((await firstCard.findByRole("tooltip")).textContent).toContain("3 of 5 games. Source: Leaguepedia");
  first.focus();
  await userEvent.keyboard("{Enter}");
  expect(first.getAttribute("aria-expanded")).toBe("true");
  expect(firstCard.getByText("4 of 12 games")).toBeDefined();
  await select("Recommendation role", "Top");
  await waitFor(() => expect(recs.getAllByRole("button", { name: /^Why Champion/ })[0].getAttribute("aria-label")).toBe("Why Champion 10"));
  expect(ownSlots.getByText("Top suggestion: Champion 10")).toBeDefined();
  const phase = within(screen.getByRole("region", { name: "Phase suggestions" }));
  expect(phase.getByText("Blue · Picks phase 1 · Suggestions across open roles, not a pick order")).toBeDefined();
  expect(phase.getAllByRole("listitem")).toHaveLength(5);
  const support = phase.getByRole("button", { name: "Select Champion 23 phase pick for Support" });
  expect(within(support).getByText("Support")).toBeDefined();
  support.focus();
  await userEvent.keyboard("{Enter}");
  expect(picker().getByRole("button", { name: "Champion 23" }).getAttribute("aria-pressed")).toBe("true");
  expect(requests.mock.calls.some(([path]) => path.endsWith("/commands"))).toBe(false);
  fireEvent.click(recs.getByRole("button", { name: "Select Champion 10 recommendation" }));
  await waitFor(() => expect(button("Lock in")).toHaveProperty("disabled", false));
  expect(picker().getByRole("button", { name: "Champion 10" }).getAttribute("aria-pressed")).toBe("true");
  expect(requests.mock.calls.map(([path]) => path).filter((path) => path.includes("recommendations?"))).toEqual([
    `${endpoint}/8/recommendations?revision=7&role=all`, `${endpoint}/8/recommendations?revision=7&role=top`,
  ]);
  expect(picker().getAllByRole("button", { name: /^Champion \d+$/ })).toHaveLength(23);
  expect(await agent.act({ steps: [{ ref: "Search champions", action: "setValue", args: ["18"] }] })).toMatchObject({ ok: true });
  const champion = picker().getByRole("button", { name: "Champion 18" });
  const img = await waitFor(() => {
    const image = champion.querySelector("img");
    expect(image?.getAttribute("src")).toBe("/assets/champions/icons/Demo.png");
    return image!;
  });
  fireEvent.error(img);
  await waitFor(() => expect(champion.querySelector("img")).toBeNull());
  expect(champion.textContent).toContain("Ch");
  expect(picker().queryByRole("button", { name: "Champion 08" })).toBeNull();
  expect(await agent.act({ steps: [{ ref: "Champion 18", action: "press" }] })).toMatchObject({ ok: true });
  await waitFor(() => expect(button("Lock in")).toHaveProperty("disabled", false));
  expect(champion.getAttribute("aria-pressed")).toBe("true");
});

test("offers only phase suggestions that the live board still allows", async () => {
  const pick = (role: string, id: number) => ({
    role, championId: id, championName: champions[id - 1].name, primary: { n: 0, N: 2 }, cohort: { n: 1, N: 12 }, why: "cohort_role_picks",
  });
  mount((url) => {
    if (url.pathname === `${endpoint}/8`) return json(board(7, 6, { legalChampionIds: [8, 9] }));
    if (url.pathname.endsWith("/recommendations")) {
      const result = recommendations(7);
      return json({ ...result, phaseSuggestions: { ...result.phaseSuggestions, picks: [pick("top", 8), pick("mid", 10)] } });
    }
  });
  await resume();
  const phase = within(await screen.findByRole("region", { name: "Phase suggestions" }));
  expect(phase.getByRole("button", { name: "Select Champion 08 phase pick for Top" })).toBeDefined();
  expect(phase.getAllByRole("listitem")).toHaveLength(1);
  expect(phase.queryByRole("button", { name: "Select Champion 10 phase pick for Mid" })).toBeNull();
});

test("assigns per-lock roles independently of the ranking filter and shows scoped synergy without changing legal picks", async () => {
  let live = board(12, 11);
  const seen: { revision: string | null; role: string | null; boardId: string | null; assign: string | null }[] = [];
  const commands: unknown[] = [];
  const counter: Recommendation = {
    championId: 15, championName: "Champion 15", primary: { n: 1, N: 5 }, cohort: { n: 0, N: 12 }, why: "counter_matchup",
    counter: { anchorChampionId: 8, role: "mid", side: "blue", wins: { n: 1, N: 1 } },
  };
  mount((url, init) => {
    if (url.pathname === `${endpoint}/8`) return json(live);
    if (url.pathname.endsWith("/commands")) {
      const cmd = JSON.parse(String(init.body));
      commands.push(cmd);
      live = cmd.kind === "apply" ? board(13, 12) : board(14, 11);
      return json(live);
    }
    if (url.pathname.endsWith("/recommendations")) {
      const q = url.searchParams;
      seen.push({ revision: q.get("revision"), role: q.get("role"), boardId: q.get("boardId"), assign: q.get("assign") });
      if (live.revision !== 13) return json(recommendations(live.revision));
      const synergy: Recommendation = {
        championId: 14, championName: "Champion 14", primary: { n: 3, N: 5 }, cohort: { n: 4, N: 12 }, why: "opponent_picks",
        openRoleFlex: [{ role: "jungle", games: 4 }],
        synergy: { anchorChampionId: 11, anchorRole: "mid", partnerRole: "jungle", coPicks: { n: 2, N: 6 }, basis: "cohort" },
      };
      return json({
        ...recommendations(13), action: "ban", teamKey: "cedar", opponentKey: "elm",
        phaseSuggestions: {
          phase: "ban2", side: "red", picks: [], remainingBans: 2,
          bans: [counter, { championId: 16, championName: "Champion 16", primary: { n: 0, N: 5 }, cohort: { n: 1, N: 12 }, why: "cohort_bans" }],
        },
        roleFit: { definitelyFilled: ["mid", "bot", "support"], basis: "coach_and_observed" },
        recommendations: [counter, synergy],
      } satisfies RecommendationsResult);
    }
  });
  await resume();
  await turn(12);
  const assignADC = "Assign role for Champion 07";
  const assignSupport = "Assign role for Champion 10";
  await screen.findByRole("combobox", { name: assignADC });
  expect(await agent.act({ steps: [{ ref: assignADC, action: "setValue", args: ["ADC"] }] })).toMatchObject({ ok: true });
  await userEvent.click(screen.getByRole("combobox", { name: assignSupport }));
  expect((await screen.findByRole("option", { name: "ADC" })).getAttribute("aria-disabled")).toBe("true");
  await userEvent.click(screen.getByRole("option", { name: "Support" }));
  await select("Recommendation role", "Top");
  await waitFor(() => expect(seen.at(-1)).toEqual({ revision: "12", role: "top", boardId: "8", assign: "7:bot,10:support" }));
  expect(screen.getByRole("combobox", { name: assignADC }).textContent).toContain("ADC");

  fireEvent.click(picker().getByRole("button", { name: "Champion 12" }));
  await waitFor(() => expect(button("Lock in")).toHaveProperty("disabled", false));
  click("Lock in");
  await turn(13);
  expect(await screen.findByText("Synergy")).toBeDefined();
  const rankedCounter = within(button("Select Champion 15 recommendation").closest("li")!);
  const banSet = within(screen.getByRole("region", { name: "Phase suggestions" }));
  expect(banSet.getByText("Red · Bans phase 2 · 2 own bans left in this phase")).toBeDefined();
  expect(banSet.getAllByRole("listitem")).toHaveLength(2);
  for (const item of [rankedCounter, banSet]) {
    expect(item.getByText("Counter")).toBeDefined();
    expect(item.getByText("Champion 15 won 1 of 1 Blue-side games against Champion 08 in Mid.")).toBeDefined();
    expect(item.getByRole("button", { name: /^One-off: Champion 15.*Counter$/ })).toBeDefined();
  }
  expect(banSet.getByRole("button", { name: "Why Champion 15 phase ban", expanded: false })).toBeDefined();
  expect(await agent.act({ steps: [{ ref: "Select Champion 16 phase ban", action: "press" }] })).toMatchObject({ ok: true });
  expect(picker().getByRole("button", { name: "Champion 16" }).getAttribute("aria-pressed")).toBe("true");
  expect(button("Lock in")).toHaveProperty("disabled", false);
  expect(screen.getByText("The league picked Champion 14 with Champion 11 in 2 of 6 games with that anchor in Mid.")).toBeDefined();
  expect(screen.getByText("Roles covered: Mid, ADC, Support · Your assignments and observed roles")).toBeDefined();
  expect(screen.getByText("Domestic · Practice Cup · 12 games · Blue opponent history")).toBeDefined();
  expect(seen.at(-1)).toEqual({ revision: "13", role: "all", boardId: "8", assign: "7:bot,10:support" });
  expect(picker().getByRole("button", { name: "Champion 15" })).toHaveProperty("disabled", false);

  click("Undo");
  await turn(12);
  await waitFor(() => expect(seen.at(-1)).toEqual({ revision: "14", role: "top", boardId: null, assign: null }));
  expect(screen.getByRole("combobox", { name: assignADC }).textContent).toContain("Role open");
  await select(assignADC, "ADC");
  await waitFor(() => expect(seen.at(-1)?.assign).toBe("7:bot"));
  click("Switch series");
  await resume();
  await turn(12);
  await waitFor(() => expect(seen.at(-1)).toEqual({ revision: "14", role: "all", boardId: null, assign: null }));
  expect(commands).toEqual([{ revision: 12, kind: "apply", action: actions[11] }, { revision: 13, kind: "undo" }]);
}, 10_000);

test("shows only current locked lane records across assignments, what-if completion, and the final board", async () => {
  const mid: LaneMatchup = {
    role: "mid", blueChampionId: 7, redChampionId: 8, blueWins: { n: 0, N: 1 }, redWins: { n: 1, N: 1 },
  };
  const result: RecommendationsResult = {
    ...recommendations(20), teamKey: "cedar", opponentKey: "elm", side: "red", recommendations: [], matchups: [mid],
    phaseSuggestions: { phase: "pick2", side: "red", picks: [], bans: [] },
  };
  let live = board(20, 19, { legalChampionIds: [20, 21, 22, 23] });
  let assignedQueries = 0;
  const finalQueries: string[] = [];
  let releaseAssignment!: (response: Response) => void;
  const pendingAssignment = new Promise<Response>((resolve) => { releaseAssignment = resolve; });
  const requests = mount((url) => {
    if (url.pathname === `${endpoint}/8`) return json(live);
    if (url.pathname.endsWith("/recommendations")) {
      if (!url.searchParams.has("assign")) return json(result);
      if (++assignedQueries === 1) return pendingAssignment;
      return json({ ...result, recommendations: [], matchups: [] });
    }
    if (url.pathname.endsWith("/simulate")) return json({ baseRevision: 20, board: board(21, 20) });
    if (url.pathname.endsWith("/commands")) {
      live = board(21, 20);
      return json(live);
    }
    if (url.pathname.endsWith("/matchups")) {
      finalQueries.push(url.search);
      return json({ revision: 21, cohort: { filters: { competition: "international", patch: "99.1", last10: true }, games: 3 },
        matchups: [{ ...mid, role: "jungle", blueWins: { n: 2, N: 3 }, redWins: { n: 1, N: 3 } }] });
    }
  });
  await resume();
  const regionName = "Locked lane matchups";
  const initial = within(await screen.findByRole("region", { name: regionName }));
  expect(initial.getByText("Domestic · Practice Cup · 12 games in cohort")).toBeDefined();
  expect(initial.getByRole("heading", { name: "Mid" })).toBeDefined();
  expect(initial.getByText("Blue").parentElement?.textContent).toMatch(/Blue\s+Champion 07\s*0\/1/);
  expect(initial.getByText("Red").parentElement?.textContent).toMatch(/Red\s+Champion 08\s*1\/1/);

  await select("Assign role for Champion 07", "Jungle");
  await waitFor(() => expect(assignedQueries).toBe(1));
  expect(screen.queryByRole("region", { name: regionName })).toBeNull();
  click("What-if");
  fireEvent.click(picker().getByRole("button", { name: "Champion 20" }));
  await waitFor(() => expect(button("Preview")).toHaveProperty("disabled", false));
  click("Preview");
  await screen.findByRole("heading", { name: "What-if draft complete" });
  expect(screen.queryByRole("region", { name: regionName })).toBeNull();
  expect(finalQueries).toEqual([]);
  click("Undo");
  await turn(20);
  await waitFor(() => expect(assignedQueries).toBe(2));
  fireEvent.click(picker().getByRole("button", { name: "Champion 20" }));
  await waitFor(() => expect(button("Preview").getAttribute("aria-disabled")).toBeNull());
  click("Preview");
  await screen.findByRole("heading", { name: "What-if draft complete" });
  click("Exit what-if");
  await screen.findByText("No ranked champions in this sample. You can still select any legal champion.");
  expect(assignedQueries).toBe(3);
  const late = json({
    ...result, matchups: [{ ...mid, role: "jungle" }],
    phaseSuggestions: { ...result.phaseSuggestions, picks: [{
      role: "jungle", championId: 23, championName: "Champion 23", primary: { n: 0, N: 5 }, cohort: { n: 0, N: 12 }, why: "counter_matchup",
      counter: { anchorChampionId: 7, role: "jungle", side: "red", wins: { n: 1, N: 1 } },
    }] },
  } satisfies RecommendationsResult);
  const readLate = vi.spyOn(late, "json");
  releaseAssignment(late);
  await waitFor(() => expect(readLate).toHaveBeenCalled());
  expect(screen.queryByRole("region", { name: regionName })).toBeNull();
  expect(screen.queryByText("Counter")).toBeNull();

  fireEvent.click(picker().getByRole("button", { name: "Champion 20" }));
  await waitFor(() => expect(button("Lock in")).toHaveProperty("disabled", false));
  click("Lock in");
  await screen.findByRole("heading", { name: "Draft complete" });
  const final = within(await screen.findByRole("region", { name: regionName }));
  expect(final.getByText("International · All stages · Patch 99.1 · Last 10 · 3 games in cohort")).toBeDefined();
  expect(final.getByRole("heading", { name: "Jungle" })).toBeDefined();
  expect(final.getByText("2/3")).toBeDefined();
  expect(screen.queryByRole("region", { name: "Phase suggestions" })).toBeNull();
  expect(finalQueries).toEqual(["?revision=21&boardId=8&assign=7%3Ajungle"]);

  live = board(22, 20);
  click("Refresh board");
  await screen.findByText("Lane matchups unavailable.");
  expect(screen.queryByRole("region", { name: regionName })).toBeNull();
  expect(finalQueries).toEqual(["?revision=21&boardId=8&assign=7%3Ajungle", "?revision=22"]);
  expect(requests.mock.calls.filter(([path]) => path.includes("/commands"))).toHaveLength(1);
}, 10_000);

test("uses observed role counts, excludes bans and fearless picks, and labels fallback and catalog-only composition", async () => {
  const earlier = { number: 1, blueTeamKey: "cedar", redTeamKey: "elm", winnerTeamKey: "elm",
    actions: [{ side: "blue", kind: "pick", championId: 18 }, { side: "red", kind: "ban", championId: 9 }] } satisfies DraftBoard["games"][number];
  const current = { ...board(24, 8).games[0], number: 2, actions: [...actions.slice(0, 8), { side: "red" as const, kind: "pick" as const, championId: 17 }] };
  const state = board(24, 9, {
    games: [earlier, current], score: [0, 1],
    legalChampionIds: [9, 13, 15, 16, 19, 20, 21, 22, 23],
    ineligible: [{ championId: 18, reason: "fearless" }, { championId: 2, reason: "champion_used" }],
  });
  const pick = (role: Role, championId: number, n: number, N: number) => ({ role, championId, picks: { n, N }, wins: { n: 0, N: n } });
  const requests = mount((url) => {
    if (url.pathname === `${endpoint}/8`) return json(state);
    if (url.pathname === "/assets/champions/champion.json") return json({
      data: {
        Azir: { key: "7", image: { full: "Azir.png" }, tags: ["Mage", "Support"] },
        Demo: { key: "8", image: { full: "Demo.png" } },
      },
    });
    if (url.pathname.endsWith("/recommendations")) return json(recommendations(24));
    if (url.pathname !== "/api/v1/league") return;
    const team = url.searchParams.get("teamKey");
    const rolePicks = team === "elm" ? [pick("top", 7, 4, 8), pick("top", 15, 3, 8),
      pick("mid", 18, 4, 8), pick("mid", 2, 2, 8), pick("mid", 16, 1, 8), pick("mid", 13, 1, 8)]
      : team === "cedar" ? [pick("mid", 18, 3, 4), pick("mid", 9, 1, 4)]
      : [pick("top", 7, 10, 22), pick("top", 15, 3, 22), pick("jungle", 18, 9, 22), pick("jungle", 19, 6, 22)];
    return json({ cohort: { filters: {}, resolvedStage: "practice", games: 12 }, draft: { rolePicks, bans: [] },
      series: [], seriesRecords: [] } satisfies LeagueReport);
  });
  await resume();
  await turn(10);
  expect(screen.getByText("Opponent turn")).toBeDefined();
  const recs = within(screen.getByRole("region", { name: "Recommendations" }));
  expect(recs.getByRole("heading", { name: "What should Elm pick?" })).toBeDefined();
  const rec = await recs.findByRole("button", { name: "Select Champion 13 recommendation" });
  expect(await within(rec).findByText("Mid (observed)")).toBeDefined();
  expect(rec.getAttribute("aria-description")).toBe("Mid (observed)");
  const opponentSlots = screen.getByRole("region", { name: "Elm blue slots" });
  expect(within(opponentSlots).queryByText(/Top suggestion:/)).toBeNull();
  await waitFor(() => {
    expect(opponentSlots.querySelector('img[src="/assets/champions/splash/Azir.jpg"]')).not.toBeNull();
    const ownSlots = screen.getByRole("region", { name: "Cedar red slots" });
    expect(ownSlots.querySelectorAll('img[src="/assets/champions/icons/Demo.png"]')).toHaveLength(2);
  });
  const next = within(screen.getByRole("region", { name: "What will they pick next?" }));
  expect(await next.findByText("Elm · Blue")).toBeDefined();
  expect(await next.findByText("Elm picked it in 1 of 8 team role slots.")).toBeDefined();
  expect(next.getByText("Champion 13")).toBeDefined();
  expect(next.getByText("League fallback: picked in 6 of 22 league role slots.")).toBeDefined();
  expect(next.getByRole("button", { name: /^Solid: Champion 19/ })).toBeDefined();
  for (const blocked of [2, 15, 18]) expect(next.queryByText(champions[blocked - 1].name)).toBeNull();
  const role = screen.getByRole("combobox", { name: "Assign role for Champion 07" });
  expect(role.textContent).toContain("Top (observed)");
  expect(role.getAttribute("aria-description")).toBe("Top (observed)");
  await select("Assign role for Champion 07", "Jungle");
  expect(role.textContent).toContain("Jungle");
  expect(role.textContent).not.toContain("observed");
  expect(role.getAttribute("aria-description")).toBe("Jungle");
  expect(await next.findByText("Champion 15")).toBeDefined();
  expect(next.queryByText("Champion 19")).toBeNull();

  const pool = within(screen.getByRole("region", { name: "Fearless pool left" }));
  expect(pool.getByText("2 of 4 Mid champions left")).toBeDefined();
  expect(pool.getByText("1 of 2 Mid champions left")).toBeDefined();
  expect(pool.getAllByText("Champion 18 · Fearless")).toHaveLength(2);
  expect(pool.getByText("Champion 02 · Banned")).toBeDefined();
  expect(pool.getByText("Champion 09 · Available")).toBeDefined();
  const comp = within(screen.getByRole("region", { name: "Comp shape" }));
  expect(await comp.findByText("1 of 1 locked picks have class tags.")).toBeDefined();
  expect(comp.getByText("0 of 2 locked picks have class tags.")).toBeDefined();
  expect(comp.getByText(/AD\/AP unavailable/)).toBeDefined();
  for (const tag of ["Mage", "Support"]) expect(comp.getByText(tag).parentElement?.textContent).toBe(`${tag}1`);

  const controls = ["Champion picker role", "Recommended", "Their comfort", "Available", "Lock in", "Undo", "What-if"];
  const labels = agent.snapshot().filter(({ offPage }) => !offPage).map(({ label }) => label);
  expect(labels).toEqual(expect.arrayContaining(controls));
  const lock = button("Lock in");
  expect(lock.getAttribute("aria-disabled")).toBe("true");
  button("Undo").focus();
  await userEvent.tab();
  expect(document.activeElement).toBe(lock);
  expect((await screen.findByRole("tooltip")).textContent).toBe("Select a champion first");
  await userEvent.keyboard("{Enter}");
  expect(requests.mock.calls.some(([path]) => path.endsWith("/commands"))).toBe(false);

  expect(await agent.act({ steps: [{ ref: "Their comfort", action: "press" }] })).toMatchObject({ ok: true });
  expect(picker().getByRole("button", { name: "Champion 02 — Banned" })).toHaveProperty("disabled", true);
  expect(picker().queryByRole("button", { name: "Champion 19" })).toBeNull();
  await select("Champion picker role", "Mid");
  expect(picker().queryByRole("button", { name: "Champion 15" })).toBeNull();
  await userEvent.click(button("Available"));
  expect(picker().queryByRole("button", { name: /Champion 18/ })).toBeNull();
  expect(picker().getByRole("button", { name: "Champion 13" })).toBeDefined();
  await select("Champion picker role", "All roles");
  await userEvent.click(button("Recommended"));
  expect(picker().getByRole("button", { name: "Champion 13" })).toBeDefined();
  expect(picker().queryByRole("button", { name: "Champion 16" })).toBeNull();
});

test("follows shared selection changes and does not show a late board for the previous series", async () => {
  const [seriesId, setSeriesId] = createSignal<number | undefined>(8);
  const other = { ...series, teams: ["elm", "cedar"] as [string, string], seriesId: 9 };
  let release!: (response: Response) => void;
  const pending = new Promise<Response>((resolve) => { release = resolve; });
  const requests = mount((url) => {
    if (url.pathname === `${endpoint}/8`) return pending;
    if (url.pathname === `${endpoint}/9`) return json({ ...board(4, 3), ...other, revision: 4 });
  }, { selection: {
    seriesId, saved: () => [{ ...series, teams: [...series.teams] }, other], status: () => "ready",
    chooseSeries: (id) => { setSeriesId(id); return true; }, refresh: () => undefined,
  } });
  await screen.findByText("Loading selected series…");
  await waitFor(() => expect(requests.mock.calls.some(([path]) => path === `${endpoint}/8`)).toBe(true));
  setSeriesId(9);
  await turn(4);
  const late = json(board(4, 3, { score: [2, 0] }));
  const read = vi.spyOn(late, "json");
  release(late);
  await waitFor(() => expect(read).toHaveBeenCalled());
  expect(screen.getByLabelText("Series score: Elm 0, Cedar 0")).toBeDefined();
  expect(screen.queryByLabelText(/Cedar 2/)).toBeNull();
  expect(requests.mock.calls.some(([path]) => path === endpoint)).toBe(false);
});

test("previews a branch without saves, undoes its actions separately, and refreshes rather than replaying a stale write", async () => {
  const live = board(7, 6);
  const preview = board(8, 7);
  const liveAfterUndo = board(10, 6);
  const calls: { path: string; body: unknown }[] = [];
  let gets = 0;
  let writes = 0;
  mount((url, init) => {
    const path = url.pathname;
    if (path === `${endpoint}/8`) return json(gets++ ? board(9, 8) : live);
    if (!init.body) return;
    const body = JSON.parse(String(init.body));
    calls.push({ path, body });
    if (path.endsWith("/simulate")) return body.actions.length === 1 ? json({ baseRevision: 7, board: preview }) : json({ baseRevision: 7, board: board(9, 8) });
    if (path.endsWith("/commands")) return writes++ ? json(liveAfterUndo) : json({}, 409);
  });
  await resume();
  await turn(7);
  await screen.findByText(/Rankings unavailable/);
  click("What-if");
  fireEvent.click(picker().getByRole("button", { name: "Champion 07" }));
  await waitFor(() => expect(button("Preview")).toHaveProperty("disabled", false));
  click("Preview");
  await turn(8);
  fireEvent.click(picker().getByRole("button", { name: "Champion 08" }));
  await waitFor(() => expect(button("Preview")).toHaveProperty("disabled", false));
  click("Preview");
  await turn(9);
  click("Undo");
  await turn(8);
  click("What-if");
  await turn(7);
  fireEvent.click(picker().getByRole("button", { name: "Champion 07" }));
  await waitFor(() => expect(button("Lock in")).toHaveProperty("disabled", false));
  click("Lock in");
  await turn(9);
  expect((await screen.findByRole("alert")).textContent).toContain("changed elsewhere");
  expect(button("Lock in").getAttribute("aria-disabled")).toBe("true");
  click("Undo");
  await turn(7);
  expect(calls).toEqual([
    { path: `${endpoint}/8/simulate`, body: { revision: 7, actions: [actions[6]] } },
    { path: `${endpoint}/8/simulate`, body: { revision: 7, actions: [actions[6], actions[7]] } },
    { path: `${endpoint}/8/commands`, body: { revision: 7, kind: "apply", action: actions[6] } },
    { path: `${endpoint}/8/commands`, body: { revision: 9, kind: "undo" } },
  ]);
});
