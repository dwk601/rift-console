import { render, type JSX } from "@solidjs/web";
import { createAgent } from "@ui-sdk/solid/agent";
import { screen, waitFor, within } from "@testing-library/dom";
import userEvent from "@testing-library/user-event";
import { createSignal, flush } from "solid-js";
import { afterEach, expect, test } from "vitest";
import { EvidenceBadge } from "../src/components/EvidenceBadge";
import { ReportEvidence } from "../src/components/ReportEvidence";
import type { Catalog, LeagueReport, MacroReport, RolePick } from "../src/features/reports/contracts";
import type { EvidenceQuestion } from "../src/routes";

const agent = createAgent();
let cleanup: (() => void) | undefined;

afterEach(() => cleanup?.());

function mount(component: () => JSX.Element) {
  const root = document.createElement("div");
  document.body.append(root);
  const dispose = render(component, root);
  cleanup = () => { dispose(); root.remove(); };
}

test.each([
  [4, "One-off"], [5, "Thin"], [19, "Thin"], [20, "Solid"],
])("coverage of %i gets %s using the contributing games, not the cohort size", async (numerator, tier) => {
  mount(() => <EvidenceBadge label="Snapshot coverage" source="Synthetic snapshots"
    sample={{ numerator, denominator: 48, unit: "cohort games", sampleSize: "numerator" }} />);
  const trigger = screen.getByRole("button", { name: `${tier}: Snapshot coverage` });
  expect(trigger.textContent).toBe(tier);
  await waitFor(() => expect(screen.getByRole("button", {
    name: `${tier}: Snapshot coverage`, description: `${numerator} of 48 cohort games. Source: Synthetic snapshots`,
  })).toBe(trigger));
});

test("hover, keyboard focus and tap reveal the exact measured zero, with Escape and outside dismissal", async () => {
  mount(() => <>
    <EvidenceBadge label="Win frequency" source="Synthetic match history"
      sample={{ numerator: 0, denominator: 20, unit: "recorded games", sampleSize: "denominator" }} />
    <p>Outside evidence</p>
  </>);
  const user = userEvent.setup();
  const trigger = screen.getByRole("button", { name: "Solid: Win frequency" });
  const expectDetails = async () => {
    const tip = await screen.findByRole("tooltip");
    expect(tip.textContent).toBe("0 of 20 recorded games. Source: Synthetic match history");
    return tip;
  };
  const expectClosed = (action: string) => waitFor(() => expect(screen.queryByRole("tooltip"), action).toBeNull());
  const outside = screen.getByText("Outside evidence");

  expect(screen.queryByRole("tooltip")).toBeNull();
  await user.hover(trigger);
  await expectDetails();
  await user.keyboard("{Escape}");
  await expectClosed("Escape during hover");
  await user.hover(outside);

  await user.tab();
  expect(document.activeElement).toBe(trigger);
  await expectDetails();
  await user.keyboard("{Escape}");
  await expectClosed("Escape");
  expect(document.activeElement).toBe(trigger);

  await user.pointer({ keys: "[TouchA]", target: trigger });
  await expectDetails();
  await user.pointer({ keys: "[TouchA]", target: outside });
  await expectClosed("outside tap");
});

test("a report keeps its answer and dismissal contract when gold has no usable sample", async () => {
  const catalog: Catalog = { teams: [{ key: "reed", name: "Reed", hasLck: true }], stages: [], patches: [], champions: [] };
  const report: MacroReport = {
    cohort: { filters: { teamKey: "reed" }, games: 24 },
    gridCoverage: { measuredGames: 0, cohortGames: 24 }, oeCoverage: { measuredGames: 21, cohortGames: 24 },
    snapshots: [{ minute: 10, goldDiff: { value: 0, n: 19 }, xpDiff: { value: null, n: 0 }, csDiff: { value: null, n: 0 } }],
    kills: [], objectives: [], structures: { coverage: { measuredGames: 0, cohortGames: 24 }, events: [], control: [] },
  };
  const [current, setReport] = createSignal(report);
  const [question, setQuestion] = createSignal<EvidenceQuestion | undefined>("gold-at-10");
  mount(() => <ReportEvidence question={question()} catalog={catalog} report={current()} dismiss={() => setQuestion(undefined)} />);
  const region = within(screen.getByRole("region", { name: "Report evidence" }));
  const gold = "Gold difference at 10 minutes";
  expect(region.getByRole("status").textContent).toBe("Reed averaged 0 gold versus its opponents at 10 minutes (n = 19).");
  expect(region.getByRole("button", { name: `Thin: ${gold}`, description: /^19 of 24 cohort games\./ })).toBeDefined();

  const [snapshot] = report.snapshots;
  setReport({ ...report, snapshots: [{ ...snapshot, goldDiff: { value: null, n: 0 } }] });
  flush();
  expect(region.getByRole("status").textContent).toBe("The 10-minute gold difference was not measured for this cohort.");
  expect(region.getByRole("button", { name: `Not measured: ${gold}`,
    description: "Not measured. 0 of 24 cohort games. Source: Scouting · Oracle’s Elixir snapshots" })).toBeDefined();

  setReport({ ...report, snapshots: [] });
  flush();
  expect(region.getByRole("button", { name: `Not measured: ${gold}`,
    description: "Not measured. Source: Scouting · Oracle’s Elixir snapshots" })).toBeDefined();

  const labels = agent.snapshot().filter((entry) => !entry.offPage && entry.component !== "more").map((entry) => entry.label);
  expect(labels.every(Boolean)).toBe(true);
  expect(labels).toEqual(expect.arrayContaining([`Not measured: ${gold}`, "Dismiss report question"]));
  expect(await agent.act({ steps: [{ ref: `Not measured: ${gold}`, action: "press" }] })).toMatchObject({ ok: true });
  expect((await screen.findByRole("tooltip")).textContent).toContain("Not measured. Source: Scouting · Oracle’s Elixir snapshots");

  setQuestion("map-coverage");
  flush();
  expect(region.getByRole("status").textContent).toContain("Event-level data is unavailable");
  expect(region.getByRole("button", { name: "Not measured: Map event coverage",
    description: "Not measured. 0 of 24 cohort games. Source: Scouting · GRID event coverage" })).toBeDefined();
  expect(await agent.act({ steps: [{ ref: "Dismiss report question", action: "press" }] })).toMatchObject({ ok: true });
  expect(screen.queryByRole("region", { name: "Report evidence" })).toBeNull();
});

test("a complete-series badge counts games once when both team perspectives are present", () => {
  const catalog: Catalog = { teams: [], stages: [], patches: [], champions: [] };
  const report: LeagueReport = {
    cohort: { filters: {}, games: 24 }, draft: { rolePicks: [], bans: [] }, seriesRecords: [],
    series: [
      { matchId: "sample-series", teamKey: "reed", opponentKey: "lake", bestOf: 5, gamesWon: 3, gamesLost: 1 },
      { matchId: "sample-series", teamKey: "lake", opponentKey: "reed", bestOf: 5, gamesWon: 1, gamesLost: 3 },
    ],
  };
  mount(() => <ReportEvidence question="complete-series" catalog={catalog} report={report} dismiss={() => {}} />);
  const region = within(screen.getByRole("region", { name: "Report evidence" }));
  expect(region.getByRole("status").textContent).toContain("1 complete series in the 24-game cohort");
  expect(region.getByRole("button", { name: "One-off: Games in complete series",
    description: "4 of 24 cohort games. Source: League Overview · Complete series results" })).toBeDefined();
});

const pick = (championId: number, n: number, N: number, role: RolePick["role"] = "top"): RolePick =>
  ({ championId, role, picks: { n, N }, wins: { n: 0, N: n } });

const topPickSource = "Source: League Overview · Leaguepedia draft frequencies · Current cohort only";

test.each([
  { scenario: "one leader", picks: [pick(901, 3, 20), pick(902, 2, 20), pick(903, 8, 20, "mid")],
    answer: "Most picked: Example Alpha (3 of 20 recorded top picks, 15%).",
    badges: [{ name: "Solid: Example Alpha", detail: "3 of 20 recorded top picks." }] },
  { scenario: "tied leaders with different denominators", picks: [pick(903, 3, 4), pick(902, 2, 20), pick(901, 3, 20)],
    answer: "Tied for most picked: Example Alpha (3 of 20 recorded top picks, 15%); Champion 903 (3 of 4 recorded top picks, 75%).",
    badges: [{ name: "Solid: Example Alpha", detail: "3 of 20 recorded top picks." },
      { name: "One-off: Champion 903", detail: "3 of 4 recorded top picks." }] },
  { scenario: "no recorded top picks", picks: [pick(902, 0, 0), pick(901, 3, 20, "mid")],
    answer: "No top-lane picks were recorded in this cohort.",
    badges: [{ name: "Not measured: Top pick frequency", detail: "Not measured." }] },
])("top-pick evidence shows exact counts and source for $scenario", ({ picks, answer, badges }) => {
  const catalog: Catalog = { teams: [], stages: [], patches: [], champions: [{ id: 901, name: "Example Alpha" }] };
  const report: LeagueReport = { cohort: { filters: {}, games: 24 }, draft: { rolePicks: picks, bans: [] }, series: [], seriesRecords: [] };
  mount(() => <ReportEvidence question="top-picks" catalog={catalog} report={report} dismiss={() => {}} />);
  const region = within(screen.getByRole("region", { name: "Report evidence" }));
  expect(region.getByRole("status").textContent).toBe(answer);
  const triggers = badges.map(({ name, detail }) => region.getByRole("button", { name, description: `${detail} ${topPickSource}` }));
  expect(region.getAllByRole("button")).toEqual([region.getByRole("button", { name: "Dismiss report question" }), ...triggers]);
});
