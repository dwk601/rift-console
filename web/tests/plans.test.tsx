import { render } from "@solidjs/web";
import { screen, waitFor, within } from "@testing-library/dom";
import userEvent from "@testing-library/user-event";
import { createAgent } from "@ui-sdk/solid/agent";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "../src/App";
import type { CoachPlan, SeriesList, TierList } from "../src/features/draft/contracts";
import type { Catalog } from "../src/features/reports/contracts";

const agent = createAgent();
const seriesPath = "/api/v1/draft/series";
const plansPath = `${seriesPath}/72/plans`;
const teamPath = "/api/v1/draft/teams";
const revPath = (plan: number, game: number) => `${plansPath}/${plan}/games/${game}/revisions`;
const catalog: Catalog = {
  teams: [{ key: "cedar", name: "Cedar", hasLck: true }, { key: "sample nine", name: "Sample Nine", hasLck: false }],
  champions: [{ id: 901, name: "Test Quartz" }, { id: 902, name: "Test Amber" }, { id: 903, name: "Test Citrine" }, { id: 904, name: "Test Garnet" }],
  patches: [], stages: [],
};
const series: SeriesList = { series: [
  { seriesId: 81, teams: ["cedar", "sample nine"], format: 3, revision: 2 },
  { seriesId: 72, teams: ["cedar", "sample nine"], format: 5, revision: 0 },
] };
const legacy: CoachPlan = { planId: 94, seriesId: 72, choices: [{ kind: "pick", side: "red", championId: 901 }] };
const newPlan: CoachPlan = { planId: 95, seriesId: 72, choices: [] };
const seed = { side: "blue", priorityBans: [], flexPicks: [], status: "draft", winCondition: "Seed proposal" };
const games = [
  { number: 1, actions: [{ kind: "pick", side: "blue", championId: 901 }, { kind: "pick", side: "red", championId: 903 },
    { kind: "ban", side: "red", championId: 902 }] },
  { number: 2, actions: [{ kind: "pick", side: "blue", championId: 904 }] },
];
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
const revisions = (planId: number, gameNumber: number, ...rows: unknown[]) => json({ planId, gameNumber, revisions: rows });
const emptyTiers: TierList = { tiers: [] };

let cleanup: (() => void) | undefined;
function mount(hash = "#/plans?seriesId=72") {
  history.replaceState(null, "", `/${hash}`);
  const root = document.createElement("div");
  document.body.append(root);
  const dispose = render(() => <App />, root);
  cleanup = () => { dispose(); root.remove(); };
}

afterEach(() => {
  cleanup?.();
  vi.unstubAllGlobals();
  history.replaceState(null, "", "/");
  localStorage.clear();
});

function stubApi(override?: (path: string, init: RequestInit) => Response | Promise<Response> | undefined) {
  const fetch = vi.fn(async (path: string, init: RequestInit) => {
    const response = override?.(path, init);
    if (response) return response;
    if (init.method === "GET") {
      if (path === "/api/v1/session") return json({}, 404);
      if (path === "/api/v1/catalog") return json(catalog);
      if (path === seriesPath) return json(series);
      if (path === `${seriesPath}/72`) return json({ seriesId: 72, format: 5, games });
      if (path === `${seriesPath}/81`) return json({ seriesId: 81, format: 3, games: [] });
      if (path === plansPath) return json({ plans: [legacy], gameRevisionsAvailable: true });
      if (path === `${seriesPath}/81/plans`) return json({ plans: [], gameRevisionsAvailable: false });
      const match = /\/plans\/(\d+)\/games\/(\d+)\/revisions$/.exec(path);
      if (match) return revisions(Number(match[1]), Number(match[2]));
      if (path.startsWith(teamPath)) return json(emptyTiers);
    }
    throw new Error(`Unexpected request: ${init.method} ${path}`);
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

async function agentSelect(ref: string, label: string) {
  const choices = await agent.query({ within: ref, text: label });
  if (!Array.isArray(choices)) throw new Error(choices.error);
  const found = choices.flatMap((entry) => entry.items ?? []).find((item) => item.label.includes(label));
  expect(found, `${ref}: ${label}`).toBeDefined();
  const result = await agent.act({ steps: [{ ref, action: "setValue", args: [found!.value] }] });
  expect(result.ok, result.error?.message).toBe(true);
}

const editGame = (game: number) => screen.findByRole("button", { name: `Edit Game ${game} plan` });
const editor = (game: number) => screen.findByRole("dialog", { name: `Edit Game ${game} plan` }).then(within);
const card = (game: number) => screen.getByRole("heading", { name: `Game ${game}` }).closest("li")!;
const writes = (fetch: ReturnType<typeof stubApi>) => fetch.mock.calls.filter(([, init]) => init.method !== "GET")
  .map(([path, init]) => [path, init.method, JSON.parse(String(init.body))]);

test.each([false, undefined])("unmigrated (%s): legacy choices and tiers are readable without a per-game editor or revision requests", async (available) => {
  const fetch = stubApi((path) => {
    if (path === plansPath) return json({ plans: [legacy], gameRevisionsAvailable: available });
    if (path === `${teamPath}/cedar/tiers/top`) return json({ tiers: [{ teamKey: "cedar", role: "top", championId: 902, tier: "A" }] });
  });
  mount();
  expect((await screen.findByRole("list", { name: "Plan 94 choices" })).textContent).toBe("Red PickTest Quartz");
  await screen.findByText("Per-game plan editing is unavailable here. You can still view saved choices.");
  await agentSelect("Pool team", "Cedar");
  expect((await screen.findByRole("list", { name: "Saved champion tiers" })).textContent).toBe("ATest Amber");
  expect(screen.queryByRole("button", { name: /Edit Game|Save plan/i })).toBeNull();
  expect(fetch.mock.calls.map(([path]) => path)).not.toContain(`${seriesPath}/72`);
  expect(fetch.mock.calls.some(([path]) => path.endsWith("/revisions"))).toBe(false);
  expect(writes(fetch)).toEqual([]);
});

test("shared series change ignores a late old response; failed reads can retry without guessing capability", async () => {
  let release!: (response: Response) => void;
  let retryCount = 0;
  const fetch = stubApi((path) => {
    if (path === plansPath) return new Promise((resolve) => { release = resolve; });
    if (path === `${seriesPath}/81/plans` && ++retryCount === 1) return json({}, 503);
  });
  mount();
  await waitFor(() => expect(release).toBeTypeOf("function"));
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Choose working series" }));
  await user.click(screen.getByRole("button", { name: /Bo3 · #81/ }));
  expect((await screen.findByRole("alert")).textContent).toContain("Unable to load series plans");
  release(json({ plans: [legacy], gameRevisionsAvailable: true }));
  expect(fetch.mock.calls.find(([path]) => path === plansPath)?.[1].signal?.aborted).toBe(true);
  await user.click(screen.getByRole("button", { name: "Retry" }));
  await screen.findByText(/Per-game plan editing is unavailable/);
  expect(screen.queryByRole("list", { name: "Plan 94 choices" })).toBeNull();
  expect(screen.queryByRole("button", { name: /Edit Game/ })).toBeNull();
});

test("edits a game's proposal in place, confirms writes before display and resolves revision conflicts explicitly", async () => {
  let release!: (response: Response) => void;
  let reads = 0;
  let posts = 0;
  const path = revPath(94, 2);
  const accepted = { ...seed, side: "red", status: "ready", priorityBans: [902], firstPickTarget: 902, flexPicks: [904], winCondition: "Edited scouting proposal" };
  const fetch = stubApi((url, init) => {
    if (url !== path) return;
    if (init.method === "GET") return reads++ === 0 ? revisions(94, 2, { ...seed, revision: 1 }) : revisions(94, 2, { ...seed, revision: 2, winCondition: "Teammate version" });
    if (++posts === 1) return new Promise((resolve) => { release = resolve; });
    if (posts === 2) return json({ ...accepted, revision: 2 }, 201);
    return json({ ...accepted, revision: 3 }, 201);
  });
  mount();
  const user = userEvent.setup();
  const trigger = await editGame(2);
  const burn = within(card(2));
  expect(burn.getByText("2 of 4 catalog champions not locked by earlier picks")).toBeDefined();
  expect(burn.getByText("Test Citrine, Test Quartz")).toBeDefined();
  expect(within(card(3)).getByText("1 of 4 catalog champions not locked by earlier picks")).toBeDefined();
  expect(within(card(5)).getByText("1 of 4 catalog champions not locked by earlier picks")).toBeDefined();

  trigger.focus();
  await user.keyboard("{Enter}");
  let pane = await editor(2);
  const proposal = () => pane.getByRole<HTMLTextAreaElement>("textbox", { name: "Win condition" });
  await user.clear(proposal());
  await user.type(proposal(), "Discard me");
  await user.click(pane.getByRole("button", { name: "Cancel" }));
  expect(writes(fetch)).toEqual([]);
  await waitFor(() => expect(document.activeElement).toBe(trigger));
  await user.keyboard("{Enter}");
  pane = await editor(2);
  expect(proposal().value).toBe("Seed proposal");

  const components = agent.snapshot().filter((entry) => !entry.offPage && entry.component !== "more");
  expect(components.every((entry) => !!entry.label)).toBe(true);
  expect(components.map((entry) => entry.label)).toEqual(expect.arrayContaining([
    "Series plan", "Planned side", "Plan status", "Add to priority bans", "First-pick target", "Add to flex picks", "Win condition", "Save",
  ]));
  const pickOptions = () => agent.query({ within: "First-pick target" });
  expect(JSON.stringify(await pickOptions())).not.toMatch(/Test Quartz|Test Citrine/);
  await agentSelect("Planned side", "Red");
  await agentSelect("Plan status", "Ready");
  await agentSelect("Priority bans champion", "Test Amber");
  expect((await agent.act({ steps: [{ ref: "Add to priority bans", action: "press" }] })).ok).toBe(true);
  await agentSelect("First-pick target", "Test Amber");
  await agentSelect("Flex picks champion", "Test Garnet");
  expect((await agent.act({ steps: [{ ref: "Add to flex picks", action: "press" }] })).ok).toBe(true);
  const change = await agent.act({ steps: [{ ref: "Win condition", action: "setValue", args: [accepted.winCondition] }] });
  expect(change.ok, change.error?.message).toBe(true);
  const save = pane.getByRole("button", { name: "Save" });
  await user.click(save);
  await user.click(save);
  expect(posts).toBe(1);
  expect(within(card(2)).getByText("Seed proposal")).toBeDefined();
  expect(screen.queryByText("Game 2 plan saved.")).toBeNull();
  release(json({ code: "stale_revision" }, 409));
  await pane.findByText(/changed elsewhere/);
  expect(save.getAttribute("aria-disabled")).toBe("true");
  expect(proposal().value).toBe(accepted.winCondition);
  await user.click(pane.getByRole("button", { name: "Load latest revision" }));
  await pane.findByText("Teammate version");
  expect(save.getAttribute("aria-disabled")).toBe("true");
  await user.click(pane.getByRole("button", { name: "Keep my edits" }));
  expect(proposal().value).toBe(accepted.winCondition);
  await user.click(save);
  await pane.findByText(/Could not confirm the save/);
  expect(screen.queryByText("Game 2 plan saved.")).toBeNull();
  await user.click(save);
  await screen.findByText("Game 2 plan saved.");
  expect(within(card(2)).getByText("Revision 3")).toBeDefined();
  expect(within(card(2)).getByText(accepted.winCondition)).toBeDefined();
  expect(within(card(1)).getByText("No plan saved for this game.")).toBeDefined();
  expect(writes(fetch)).toEqual([1, 2, 2].map((expectedRevision) => [path, "POST", { ...accepted, expectedRevision }]));
});

test("an uncertain create cannot be repeated before refresh; new plan contents come from the revision read", async () => {
  let posts = 0;
  let reloads = 0;
  let release!: (response: Response) => void;
  let confirm!: (response: Response) => void;
  const secondPlan = { ...newPlan, planId: 96 };
  const proposal = { ...seed, winCondition: "New plan for game three" };
  const fetch = stubApi((path, init) => {
    if (path === plansPath && init.method === "GET") return json({ plans: reloads++ === 0 ? [] : [newPlan], gameRevisionsAvailable: true });
    if (path === plansPath && init.method === "POST") return json(++posts === 1 ? {} : secondPlan, 201);
    if (path === revPath(95, 3)) return new Promise((resolve) => { release = resolve; });
    if (path === revPath(96, 4)) return new Promise((resolve) => { confirm = resolve; });
  });
  mount();
  const user = userEvent.setup();
  await user.click(await editGame(3));
  const pane = await editor(3);
  await user.type(pane.getByRole("textbox", { name: "Win condition" }), proposal.winCondition);
  await user.click(pane.getByRole("button", { name: "Save" }));
  await pane.findByText(/Could not confirm creation/);
  expect(pane.getByRole("button", { name: "Save" }).getAttribute("aria-disabled")).toBe("true");
  await user.click(pane.getByRole("button", { name: "Cancel" }));
  expect((await editGame(3) as HTMLButtonElement).disabled).toBe(true);
  await user.click(screen.getByRole("button", { name: "Refresh saved plans" }));
  await waitFor(() => expect(release).toBeTypeOf("function"));
  expect(screen.queryByText(proposal.winCondition)).toBeNull();
  release(revisions(95, 3, { ...proposal, revision: 1 }));
  expect((await screen.findByText(proposal.winCondition)).closest("li")).toBe(card(3));
  await agentSelect("Series plan", "New series plan");
  await user.click(await editGame(4));
  const newEditor = await editor(4);
  const second = { ...proposal, winCondition: "New plan for game four" };
  await user.type(newEditor.getByRole("textbox", { name: "Win condition" }), second.winCondition);
  await user.click(newEditor.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(confirm).toBeTypeOf("function"));
  expect(screen.queryByText(second.winCondition)).toBeNull();
  confirm(revisions(96, 4, { ...second, revision: 1 }));
  expect((await screen.findByText(second.winCondition)).closest("li")).toBe(card(4));
  expect(writes(fetch)).toEqual([[plansPath, "POST", { game: { ...proposal, gameNumber: 3 } }],
    [plansPath, "POST", { game: { ...second, gameNumber: 4 } }]]);
});

test.each(["no saved series", "no per-game revisions"])("tiers ignore former scopes and save by team and role with %s", async (scenario) => {
  const top = `${teamPath}/sample%20nine/tiers/top`;
  const mid = `${teamPath}/sample%20nine/tiers/mid`;
  let release!: (response: Response) => void;
  const noSeries = scenario === "no saved series";
  const fetch = stubApi((path, init) => {
    if (noSeries && path === seriesPath) return json({ series: [] });
    if (!noSeries && path === plansPath) return json({ plans: [legacy], gameRevisionsAvailable: false });
    if (path === top) return new Promise((resolve) => { release = resolve; });
    if (path === mid) return json(init.method === "GET" ? {
      tiers: [{ teamKey: "sample nine", role: "mid", championId: 901, tier: "B" }],
    } : { teamKey: "sample nine", role: "mid", championId: 901, tier: "Practice" });
  });
  mount(noSeries ? "#/plans" : undefined);
  await screen.findByText(noSeries ? /No working series selected/ : /Per-game plan editing is unavailable/);
  await agentSelect("Pool team", "Sample Nine");
  await screen.findByText("Loading champion tiers…");
  await agentSelect("Pool role", "Mid");
  const list = await screen.findByRole("list", { name: "Saved champion tiers" });
  expect(list.textContent).toBe("BTest Quartz");
  release(json({ tiers: [{ teamKey: "sample nine", role: "top", championId: 902, tier: "S" }] }));
  await waitFor(() => expect(fetch.mock.calls.find(([path]) => path === top)?.[1].signal?.aborted).toBe(true));
  expect(list.textContent).toBe("BTest Quartz");

  await agentSelect("Pool champion", "Test Quartz");
  expect(screen.getByText("Saved tier: B")).toBeDefined();
  await agentSelect("Tier label", "Practice");
  const save = screen.getByRole("button", { name: "Save tier" });
  save.focus();
  await userEvent.keyboard("{Enter}");
  await screen.findByText("Test Quartz saved as Practice.");
  expect(screen.getByRole("list", { name: "Saved champion tiers" }).textContent).toBe("PracticeTest Quartz");
  expect(document.activeElement).toBe(save);
  expect(writes(fetch)).toEqual([[mid, "PUT", { championId: 901, tier: "Practice" }]]);
});
