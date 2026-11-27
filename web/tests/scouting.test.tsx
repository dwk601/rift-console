import { render } from "@solidjs/web";
import { createAgent } from "@ui-sdk/solid/agent";
import { screen, waitFor, within } from "@testing-library/dom";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { Scouting } from "../src/features/reports/Scouting";
import type { Catalog, Kill, MacroReport, Objective, RosterReport } from "../src/features/reports/contracts";

const team = "Uplink";
const teamKey = "uplink";
const opponent = "relay";
const old = { key: "archive", name: "Archive split", season: 2025, domestic: true, lastGameAt: "2025-10-01" };
const recent = { key: "current", name: "Current split", season: 2026, domestic: true, lastGameAt: "2026-05-01" };
const cup = { key: "cup", name: "Cup", season: 2025, domestic: false, lastGameAt: "2025-11-01" };
const catalog: Catalog = {
  teams: [{ key: teamKey, name: team, hasLck: true }, { key: opponent, name: "Relay", hasLck: true }],
  stages: [old, recent, cup], patches: [], champions: [{ id: 880, name: "Arclight" }], latestDomesticStage: recent.key,
};
const coverage = { cohortGames: 6, measuredGames: 4 };
const cohort: MacroReport["cohort"] = { games: 6, filters: { teamKey, competition: "domestic", season: 2025 } };
const mean = (value: number | null, n = 4) => ({ value, n });
const kill = (clockSeconds: number | null, forTeam: boolean, place = { x: 3_000, y: 9_000 }): Kill => ({
  gameId: "fictional-game", clockSeconds, killerTeamKey: forTeam ? teamKey : opponent, victimTeamKey: forTeam ? opponent : teamKey,
  killer: { x: 6_000, y: 5_000 }, victim: place,
});
const grub = (clockSeconds: number | null, teamKey: string): Objective => ({
  gameId: "fictional-game", category: "slay", type: "slayVoidGrub", clockSeconds, teamKey, position: null,
});
const macro: MacroReport = {
  cohort, oeCoverage: coverage, gridCoverage: coverage,
  snapshots: [
    { minute: 25, goldDiff: mean(34), xpDiff: mean(115), csDiff: mean(8) },
    { minute: 10, goldDiff: mean(-45.5), xpDiff: mean(8), csDiff: mean(0) },
    { minute: 15, goldDiff: mean(200.25, 3), xpDiff: mean(null, 0), csDiff: mean(-4) },
    { minute: 20, goldDiff: mean(0), xpDiff: mean(-10), csDiff: mean(5) },
  ],
  kills: [kill(299, true), kill(300, false), kill(600, true), kill(900, true), kill(null, true)],
  objectives: [grub(505, teamKey), grub(365, teamKey), grub(null, teamKey), grub(600, opponent),
    { ...grub(20, teamKey), category: "plate", type: "destroyTurretPlateTop" }],
  structures: { coverage, events: [], control: [{ type: "tower", credit: { n: 3, N: 7 }, uncredited: 1 }] },
};
const roster: RosterReport = {
  cohort,
  roles: [{ role: "jungle", teamKey, handle: "Unit-J", games: 6 }],
  players: [{ teamKey, handle: "Unit-J", games: 6, measuredGames: 4, kda: { kills: 0, deaths: 2, assists: 8, ratio: 4 },
    champions: [{ championId: 880, wins: { n: 1, N: 4 } }] }],
};
const agent = createAgent();
let dispose: (() => void) | undefined;

function open(stage: string, report: MacroReport = macro) {
  const fetch = vi.fn(async (path: string, init?: RequestInit) => {
    const url = new URL(path, "https://rift-console.invalid");
    let data: unknown;
    if (url.pathname === "/api/v1/catalog") data = catalog;
    else if (url.pathname === "/assets/champions/champion.json") data = { data: { Arclight: { key: "880", image: { full: "Arclight.png" } } } };
    else if (url.pathname === "/api/v1/rosters") data = roster;
    else if (url.pathname === "/api/v1/macro" && init?.method === "GET") {
      const stage = catalog.stages?.find(({ key }) => key === url.searchParams.get("stage"));
      data = { ...report, cohort: { ...report.cohort, resolvedStage: stage?.key, filters: {
        ...cohort.filters, competition: url.searchParams.get("competition"), season: Number(url.searchParams.get("season")), last10: url.searchParams.has("last10"),
      } } };
    } else throw new Error(`Unexpected request: ${path}`);
    return new Response(JSON.stringify(data), { headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const target = document.body.appendChild(document.createElement("main"));
  const unmount = render(() => <Scouting search={new URLSearchParams({ stage, teamKey }).toString()} />, target);
  dispose = () => { unmount(); target.remove(); };
  return fetch;
}

afterEach(() => { dispose?.(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

test("the scouting report connects means, objective counts and measured median times to the selected identity", async () => {
  open(old.key);
  const identity = within(await screen.findByRole("region", { name: `Scouting identity for ${team}` }));
  expect(identity.getByText("Uplink were ahead by 200.25 gold at 15 minutes on average.")).toBeDefined();
  expect(identity.getByText("Uplink took 3 of 4 recorded Void Grub objectives.")).toBeDefined();
  expect(identity.getByText("Uplink were credited with 3 of 7 tower destructions credited to either team.")).toBeDefined();
  const snapshots = within(screen.getByRole("table", { name: "Mean game snapshots" }));
  expect(snapshots.getAllByRole("rowheader").map(({ textContent }) => textContent)).toEqual(["10:00", "15:00", "20:00", "25:00"]);
  expect(snapshots.getByText("Not measured").closest("td")?.textContent).toContain("n = 0");
  const gold = within(screen.getByRole("img", { name: /Gold difference curve/ }));
  for (const value of ["-45.5", "+200.25", "0", "+34"]) expect(gold.getByText(value)).toBeDefined();
  const xp = screen.getByRole("img", { name: /XP difference curve/ });
  expect(xp.querySelectorAll("circle")).toHaveLength(3);
  expect(xp.querySelector(".scout-curve-line")?.getAttribute("d")?.match(/M/g)).toHaveLength(2);
  expect(within(screen.getByRole("img", { name: /CS difference curve/ })).getByText("-4")).toBeDefined();
  const objectiveRow = screen.getByRole("heading", { name: "Void Grub takes" }).closest("li")!;
  const objective = within(objectiveRow);
  expect(objectiveRow.querySelector<HTMLElement>(".scout-split")?.style.getPropertyValue("--scout-share")).toBe("75%");
  expect(objective.getByText("7:15")).toBeDefined();
  expect(objective.getByText("10:00")).toBeDefined();
  const timeBadge = objective.getByLabelText("One-off: Void Grub median time for Uplink");
  await userEvent.click(timeBadge);
  expect((await screen.findByRole("tooltip")).textContent).toContain("2 of 3 takes with a measured clock. Source: Clean GRID");
  const appearances = within(await screen.findByRole("table", { name: team }));
  const role = within(appearances.getByRole("row", { name: "Jungle Unit-J 6" })).getByRole("cell", { name: "Jungle" });
  expect(role.querySelector("img")?.getAttribute("src")).toBe("/assets/roles/jungle.svg");
  const player = within(screen.getByRole("table", { name: `Player results for ${team}` }));
  const champion = player.getByRole("listitem");
  expect(champion.textContent).toBe("Arclight — 4 games, 25% win rate (1 of 4)");
  await waitFor(() => expect(champion.querySelector("img")?.getAttribute("src")).toBe("/assets/champions/icons/Arclight.png"));
  expect(player.getByText("Ratio: 4")).toBeDefined();
});

test("a signed gold delta that rounds to zero stays neutral and is worded as even", async () => {
  open(old.key, { ...macro, snapshots: [
    { minute: 10, goldDiff: mean(-0.004), xpDiff: mean(115), csDiff: mean(8) },
    { minute: 15, goldDiff: mean(0.004, 3), xpDiff: mean(null, 0), csDiff: mean(-4) },
    { minute: 20, goldDiff: mean(-0.005), xpDiff: mean(-10), csDiff: mean(5) },
    { minute: 25, goldDiff: mean(0.005), xpDiff: mean(115), csDiff: mean(8) },
  ] });
  const identity = within(await screen.findByRole("region", { name: `Scouting identity for ${team}` }));
  expect(identity.getByText("Uplink were even in gold at 15 minutes on average.")).toBeDefined();
  const snapshots = within(screen.getByRole("table", { name: "Mean game snapshots" }));
  const gold = (time: string) => snapshots.getByRole("rowheader", { name: time }).closest("tr")!.querySelector("strong");
  const shown = (time: string) => [gold(time)?.textContent, gold(time)?.getAttribute("data-sign")];
  expect([shown("10:00"), shown("15:00")]).toEqual([["0", "0"], ["0", "0"]]);
  expect([shown("20:00"), shown("25:00")]).toEqual([["-0.01", "-1"], ["+0.01", "1"]]);
});

test("fight bins switch at the in-game minute boundary and invert map Y without re-scaling", async () => {
  open(old.key);
  const first = await screen.findByRole("img", { name: "Early fight map, 0–5 min" });
  expect(first.querySelector("image")?.getAttribute("href")).toBe("/assets/map/summoners-rift.png");
  expect(first.querySelectorAll("circle")).toHaveLength(1);
  expect(first.querySelector("circle")?.getAttribute("cx")).toBe("60");
  expect(first.querySelector("circle")?.getAttribute("cy")).toBe("120");
  expect(first.querySelector("circle")?.getAttribute("data-result")).toBe("kill");
  const window = agent.snapshot().find(({ label, offPage }) => !offPage && label === "Early fight time window");
  const middle = window?.items?.find(({ label }) => label === "5–10 min");
  expect(middle).toBeDefined();
  const change = await agent.act({ steps: [{ ref: "Early fight time window", action: "setValue", args: [middle!.value] }] });
  expect(change.ok, change.error?.message).toBe(true);
  const second = await screen.findByRole("img", { name: "Early fight map, 5–10 min" });
  expect(second.querySelectorAll("circle")).toHaveLength(1);
  expect(second.querySelector("circle")?.getAttribute("data-result")).toBe("death");
  screen.getByRole("radio", { name: "5–10 min", checked: true }).focus();
  await userEvent.keyboard("{ArrowRight}");
  const third = await screen.findByRole("img", { name: "Early fight map, 10–15 min" });
  expect(third.querySelectorAll("circle")).toHaveLength(1);
  expect(third.querySelector("circle")?.getAttribute("data-result")).toBe("kill");
});

test.each([[recent.key, "2026 games"], [cup.key, "international games"]])("%s explains why no map or objective timing is shown and can switch to LCK 2025", async (stage, reason) => {
  const fetch = open(stage);
  expect(await screen.findByText(`No event data for ${reason}. Map and objective timing cover LCK 2025 only.`)).toBeDefined();
  expect(screen.getByRole("img", { name: /Gold difference curve/ })).toBeDefined();
  expect(screen.queryByRole("img", { name: /Early fight map/ })).toBeNull();
  expect(screen.queryByRole("heading", { name: /Who takes each objective/ })).toBeNull();
  expect(screen.queryByRole("table", { name: "Structure control rates" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Switch to LCK 2025" }));
  expect(await screen.findByRole("img", { name: /Early fight map/ })).toBeDefined();
  const macro = fetch.mock.calls.map(([path]) => new URL(path, location.origin)).filter(({ pathname }) => pathname.endsWith("/macro"));
  expect(Object.fromEntries(macro.at(-1)!.searchParams)).toEqual({ competition: "domestic", season: "2025", teamKey });
});

test("Send to plan opens a sourced proposal that can be edited and copied without a write request", async () => {
  const keyboard = userEvent.setup();
  const copy = vi.spyOn(navigator.clipboard, "writeText");
  const fetch = open(old.key);
  const send = await screen.findByRole("button", { name: "Send to plan" });
  expect(agent.snapshot().find(({ label, offPage }) => !offPage && label === "Send to plan")).toBeDefined();
  send.focus();
  await keyboard.keyboard("{Enter}");
  const editor = await screen.findByRole<HTMLTextAreaElement>("textbox", { name: "Plan proposal" });
  expect(document.activeElement).toBe(editor);
  expect(editor.value).toContain("Uplink were ahead by 200.25 gold at 15 minutes on average. (Oracle’s Elixir: 3 of 6 cohort games measured.)");
  const labels = agent.snapshot().filter(({ offPage, component }) => !offPage && component !== "more").map(({ label }) => label);
  expect(labels).toEqual(expect.arrayContaining(["Plan proposal", "Copy proposal"]));
  expect(labels.every(Boolean)).toBe(true);
  const result = await agent.act({ steps: [{ ref: "Plan proposal", action: "setValue", args: ["Review river vision before first recall."] }] });
  expect(result.ok, result.error?.message).toBe(true);
  expect(editor.value).toBe("Review river vision before first recall.");
  await keyboard.click(screen.getByRole("button", { name: "Copy proposal" }));
  expect(await screen.findByText(/Proposal copied/)).toBeDefined();
  expect(copy).toHaveBeenCalledExactlyOnceWith("Review river vision before first recall.");
  expect(screen.getByRole("link", { name: "Open Plans & Pools" }).getAttribute("href")).toBe("#/plans");
  expect(fetch.mock.calls.some(([, init]) => init?.method && init.method !== "GET")).toBe(false);
});
